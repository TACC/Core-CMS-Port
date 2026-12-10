"""Import scraped blog manifests into djangocms_blog."""

from __future__ import annotations

import json
import re
import warnings
from dataclasses import dataclass
from datetime import datetime, timedelta
from html import escape
from pathlib import Path
from urllib.parse import urlparse

from bs4 import BeautifulSoup, NavigableString
from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from taggit.models import Tag

from cms.api import create_page, publish_page
from cms.models import Page
from djangocms_blog.models import BlogConfig, Post

from apps.cms_port.common.blog_app_config import (
    PortBlogThumbnailOptions,
    apply_import_post_author,
    apply_port_blog_config,
    ensure_port_blog_thumbnail_options,
)
from apps.cms_port.common.blog_body import populate_blog_post_body_from_html
from apps.cms_port.common.filer_assets import delete_filer_image_if_unreferenced, import_filer_image
from apps.cms_port.common.registry_pages import (
    BLOG_APPHOOK,
    adopt_registry_reverse_id,
    blog_root_stub_reverse_id,
    is_under_generated,
)
from apps.cms_port.sites.nairr import blog_scrape
from apps.cms_port.sites.nairr.blog_site_config import (
    NAIRR_BLOG_IMAGE_BORDER_TAG,
    apply_nairr_blog_app_config,
    ensure_nairr_image_border_tag,
    ensure_nairr_no_drop_cap_tag,
    nairr_image_border_image_index,
    is_nairr_image_border_required,
)
from apps.cms_port.sites.nairr.internal_pages import internal_page_for_url
from apps.cms_port.sites.nairr import page_registry
from apps.cms_port.sites.nairr.page_registry import spec_by_slug
from apps.cms_port.sites.nairr.support_links import rewrite_support_url

# Joomla news id 2 — NAIRR Pilot Office Hours (SCIPE inline; Register here as body CTA).
_PILOT_OFFICE_HOURS_NEWS_ID = 2
_PILOT_OFFICE_HOURS_REGISTER_HREF = (
    'https://access-ci.atlassian.net/servicedesk/customer/portal/5/group/7/create/44'
)
# Joomla news id 9 — Join the NAIRR Slack Workspace ("Sign up today!" as body CTA).
_NAIRR_SLACK_WORKSPACE_NEWS_ID = 9

LEGACY_BLOG_NAMESPACES = {
    'news': ('nairr-news', 'news'),
    'newsletters': ('nairr-newsletters', 'newsletters'),
    'projects': ('nairr-project-highlights', 'project-highlights'),
}
EXTERNAL_TAG = blog_scrape.EXTERNAL_TAG_NAME
LEGACY_PROJECT_HIGHLIGHTS_REVERSE_ID = 'nairr-projects-highlights'


def redirect_blog_tag_name() -> str:
    return getattr(settings, 'PORTAL_BLOG_TAG_FOR_EXTERNAL_ARTICLES', EXTERNAL_TAG)


@dataclass(frozen=True)
class BlogTarget:
    key: str
    page_slug: str
    namespace: str
    app_title: str


BLOG_TARGETS = {
    'news': BlogTarget('news', 'news/news', 'News', 'News'),
    'newsletters': BlogTarget(
        'newsletters', 'news/newsletters', 'Newsletters', 'Newsletters'
    ),
    'projects': BlogTarget(
        'projects', 'projects/highlights', 'Project Highlights', 'Project Highlights'
    ),
}


def load_manifest(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return json.loads(path.read_text(encoding='utf-8'))


def _parse_date(value: str):
    if not value:
        return timezone.now()
    parsed = parse_datetime(value.strip())
    if parsed:
        return timezone.make_aware(parsed) if timezone.is_naive(parsed) else parsed
    for fmt in ('%B %d, %Y', '%b %d, %Y'):
        try:
            parsed = datetime.strptime(value.strip(), fmt)
            return timezone.make_aware(parsed)
        except ValueError:
            continue
    return timezone.now()


# Spacing between same-day posts' synthetic publish times: 8 slots/day (0am, 3am, ...,
# 9pm), comfortably more than the News feed ever has sharing one display date.
SAME_DAY_ORDER_HOURS = 3
PROJECTS_FEED_PUBLISH_BASE = datetime(2024, 6, 1, 12, 0, 0)


def _blog_post_filer_folder_path(
    target: BlogTarget,
    *,
    post_title: str,
    row: dict,
) -> list[str]:
    """Filer path: CMS page ancestors → blog page → publish year → post title."""
    segments: list[str] = []
    slug = target.page_slug
    while slug:
        spec = spec_by_slug(slug)
        if not spec:
            break
        segments.insert(0, spec.title)
        slug = spec.parent_slug or ''
    published = _resolve_post_datetime(row)
    segments.append(str(published.year))
    segments.append((post_title or row.get('slug') or 'Untitled').strip())
    return segments


def _resolve_post_datetime(row: dict):
    """``date_published`` from display ``date`` (News) or highlights ``feed_rank`` (Projects)."""
    date_value = str(row.get('date', '')).strip()
    if date_value:
        base = _parse_date(date_value)
        same_day_order = row.get('same_day_order')
        if same_day_order is not None:
            return base + timedelta(hours=int(same_day_order) * SAME_DAY_ORDER_HOURS)
        return base
    feed_rank = row.get('feed_rank')
    if feed_rank is not None:
        total = int(row.get('feed_total', 1))
        base = timezone.make_aware(PROJECTS_FEED_PUBLISH_BASE)
        offset = (total - 1 - int(feed_rank)) * SAME_DAY_ORDER_HOURS
        return base + timedelta(hours=offset)
    return timezone.now()


def _with_projects_feed_ranks(rows: list[dict]) -> list[dict]:
    """Backfill ``feed_rank`` for manifests scraped before rank metadata existed."""
    total = len(rows)
    out: list[dict] = []
    for index, row in enumerate(rows):
        updated = dict(row)
        updated.setdefault('feed_rank', index)
        updated.setdefault('feed_total', total)
        out.append(updated)
    return out


def _rewrite_internal_hrefs(html: str, language: str, site_base: str) -> str:
    soup = BeautifulSoup(f'<div data-nairr-blog>{html}</div>', 'lxml')
    root = soup.select_one('div[data-nairr-blog]')
    if not root:
        return html
    site_host = urlparse(site_base).netloc
    for anchor in root.select('a[href]'):
        href = anchor.get('href', '')
        if href.startswith('http'):
            if urlparse(href).netloc == site_host:
                path = urlparse(href).path or '/'
                page = internal_page_for_url(path, language, create=True)
                if page:
                    anchor['href'] = page.get_absolute_url(language)
            continue
        if href.startswith('/') and not href.startswith('//'):
            page = internal_page_for_url(href, language, create=True)
            if page:
                anchor['href'] = page.get_absolute_url(language)
            else:
                anchor['href'] = rewrite_support_url(href)
    return root.decode_contents().strip()


def _split_title_body(html: str) -> tuple[str, str]:
    soup = BeautifulSoup(f'<div data-wrap>{html}</div>', 'lxml')
    root = soup.select_one('div[data-wrap]')
    if not root:
        return '', html.strip()
    h1 = root.find('h1')
    title = h1.get_text(strip=True) if h1 else ''
    if h1:
        h1.decompose()
    return title, root.decode_contents().strip()


def _first_sentence_lead(body_html: str) -> str:
    """Return the first sentence of scraped project-highlight content as a lead."""
    soup = BeautifulSoup(body_html or '', 'lxml')
    for paragraph in soup.find_all(('p', 'li')):
        text = re.sub(r'\s+', ' ', paragraph.get_text(' ', strip=True)).strip()
        text = re.sub(r'\s+([.!?,;:])', r'\1', text)
        if not text:
            continue
        sentence = re.split(r'(?<=[.!?])(?:\s+|$)', text, maxsplit=1)[0].strip()
        return f'<p>{escape(sentence or text)}</p>'
    return ''


def _merge_blog_config(
    primary: BlogConfig | None,
    other: BlogConfig,
    target: BlogTarget,
    language: str,
) -> BlogConfig:
    if primary is None:
        other.namespace = target.namespace
        other.save(update_fields=['namespace'])
        primary = other
    else:
        Post.objects.filter(app_config=other).update(app_config=primary)
        other.delete()
    primary.set_current_language(language)
    primary.app_title = target.app_title
    primary.save()
    return primary


def ensure_blog_config(target: BlogTarget, language: str) -> BlogConfig:
    config = BlogConfig.objects.filter(namespace=target.namespace).first()
    for legacy_ns in LEGACY_BLOG_NAMESPACES.get(target.key, ()):
        legacy = BlogConfig.objects.filter(namespace=legacy_ns).first()
        if legacy:
            config = _merge_blog_config(config, legacy, target, language)
    if not config:
        config = BlogConfig.objects.create(namespace=target.namespace)
    config.set_current_language(language)
    config.app_title = target.app_title
    config.save()
    apply_port_blog_config(config)
    apply_nairr_blog_app_config(config)
    config.save()
    return config


def _retire_stray_root_news_blog(canonical_page: Page, target: BlogTarget, language: str) -> None:
    """Remove a mistaken root ``/news/`` blog page when ``news/news`` is canonical."""
    if target.page_slug != 'news/news':
        return
    canonical = canonical_page.get_draft_object() if hasattr(canonical_page, 'get_draft_object') else canonical_page
    for page in Page.objects.filter(node__parent__isnull=True):
        draft = page.get_draft_object() if hasattr(page, 'get_draft_object') else page
        if draft.pk == canonical.pk:
            continue
        title = draft.get_title_obj(language)
        if not title or title.path != 'news':
            continue
        if draft.application_urls != BLOG_APPHOOK:
            continue
        legacy_ns = draft.application_namespace
        if legacy_ns:
            legacy = BlogConfig.objects.filter(namespace=legacy_ns).first()
            if legacy:
                ensure_blog_config(target, language)
                canonical_config = BlogConfig.objects.filter(namespace=target.namespace).first()
                if canonical_config:
                    Post.objects.filter(app_config=legacy).update(app_config=canonical_config)
                    legacy.delete()
        draft.delete()


def _delete_drafts_under_generated(reverse_id: str, registry) -> None:
    while True:
        draft = Page.objects.drafts().filter(reverse_id=reverse_id).first()
        if not draft or not is_under_generated(draft, registry):
            break
        draft.delete()


def _ensure_registry_page(
    slug: str,
    language: str,
    publisher,
    no_publish: bool,
) -> Page:
    """Ensure a registry page exists on the site-root tree (not under Generated).

    Blog pages (``pattern == 'blog'``) use their registry ``reverse_id`` directly, so re-running
    this finds the same page. Ancestor pages (e.g. the ``News/Events`` section) get a distinct
    ``blog_root_stub_reverse_id`` instead of the registry's own id, so this root-tree stub never
    collides with — or gets deleted/recreated alongside — the same slug's page under Generated
    while that page is still pending editor review.
    """
    spec = spec_by_slug(slug)
    if not spec:
        raise ValueError(f'Unknown page slug {slug!r}')

    if spec.pattern == 'blog':
        reverse_id = page_registry.reverse_id_for_slug(spec.slug)
        _delete_drafts_under_generated(reverse_id, page_registry)
    else:
        reverse_id = blog_root_stub_reverse_id(spec.slug, page_registry)

    existing = Page.objects.drafts().filter(reverse_id=reverse_id).first()
    if existing:
        return existing.get_draft_object() if hasattr(existing, 'get_draft_object') else existing

    if spec.slug == BLOG_TARGETS['projects'].page_slug:
        legacy_page = Page.objects.drafts().filter(
            reverse_id=LEGACY_PROJECT_HIGHLIGHTS_REVERSE_ID,
            application_urls=BLOG_APPHOOK,
        ).first()
        if legacy_page and not is_under_generated(legacy_page, page_registry):
            return adopt_registry_reverse_id(legacy_page, spec.slug, page_registry, publisher)

    parent = None
    if spec.parent_slug:
        parent = _ensure_registry_page(spec.parent_slug, language, publisher, no_publish)

    page = create_page(
        title=spec.title,
        template=spec.template,
        language=language,
        slug=spec.slug.split('/')[-1] or 'home',
        parent=parent,
        reverse_id=reverse_id,
        created_by=publisher,
        in_navigation=spec.in_navigation,
        published=False,
    )
    if not no_publish:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', UserWarning)
            page = publish_page(page, publisher, language)
    return page


def ensure_blog_page(target: BlogTarget, language: str, publisher, no_publish: bool) -> Page:
    page = _ensure_registry_page(target.page_slug, language, publisher, no_publish)
    _retire_stray_root_news_blog(page, target, language)
    draft = page.get_draft_object() if hasattr(page, 'get_draft_object') else page
    if draft.application_urls != BLOG_APPHOOK or draft.application_namespace != target.namespace:
        draft.application_urls = BLOG_APPHOOK
        draft.application_namespace = target.namespace
        draft.save(update_fields=['application_urls', 'application_namespace'])
    if not no_publish:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', UserWarning)
            page = publish_page(draft, publisher, language)
    return page


def _attach_main_image(
    post: Post,
    row: dict,
    *,
    root: Path,
    publisher,
    thumbnail_options: PortBlogThumbnailOptions,
    filer_folder_path: list[str] | None = None,
) -> None:
    rel = (row.get('image_file') or '').strip()
    if not rel:
        return
    previous_main_image_id = post.main_image_id
    path = blog_scrape.blog_dir(root) / rel
    image = import_filer_image(
        path,
        publisher,
        label=row.get('title') or row.get('slug', ''),
        folder_path=filer_folder_path,
    )
    if not image:
        return
    post.main_image = image
    if previous_main_image_id and previous_main_image_id != image.pk:
        delete_filer_image_if_unreferenced(previous_main_image_id)
    post.main_image_thumbnail = thumbnail_options.list_option
    post.main_image_full = thumbnail_options.detail_option


def _upsert_post(
    config: BlogConfig,
    row: dict,
    *,
    language: str,
    publisher,
    no_publish: bool,
    abstract_html: str,
    post_text: str,
    redirect_tag: bool,
    image_border_tag: bool = False,
    source_slug: str | None = None,
    redirect_tag_name: str | None = None,
    title: str | None = None,
    root: Path | None = None,
    thumbnail_options: PortBlogThumbnailOptions | None = None,
    filer_folder_path: list[str] | None = None,
) -> Post:
    resolved_title = title or row.get('title') or row['slug']
    post = (
        Post.objects.filter(
            app_config=config, translations__title=resolved_title, translations__language_code=language
        )
        .first()
    )
    if not post:
        post = Post(app_config=config)
    apply_import_post_author(post, publisher)
    post.set_current_language(language)
    post.title = resolved_title
    # Project Highlights use the source site's URL slug; other blogs retain the
    # editor-style title-derived slug behavior.
    post.slug = source_slug if source_slug is not None else ''
    post.abstract = abstract_html
    post.post_text = post_text
    post.publish = not no_publish
    post.date_published = _resolve_post_datetime(row)
    if root is not None and thumbnail_options is not None:
        _attach_main_image(
            post,
            row,
            root=root,
            publisher=publisher,
            thumbnail_options=thumbnail_options,
            filer_folder_path=filer_folder_path,
        )
    post.save()
    tag_name = redirect_tag_name or redirect_blog_tag_name()
    ext_tag = Tag.objects.filter(name=tag_name).first()
    if redirect_tag:
        tag, _ = Tag.objects.get_or_create(name=tag_name)
        post.tags.add(tag)
    elif ext_tag:
        post.tags.remove(ext_tag)
    post.tags.add(ensure_nairr_no_drop_cap_tag())
    image_border = Tag.objects.filter(name=NAIRR_BLOG_IMAGE_BORDER_TAG).first()
    if image_border_tag:
        post.tags.add(ensure_nairr_image_border_tag())
    elif image_border:
        post.tags.remove(image_border)
    if not no_publish:
        post.publish = True
        post.save()
    return post


def _nairr_slack_workspace_teaser_and_signup(
    raw_description: str,
) -> tuple[str, str, str] | None:
    soup = BeautifulSoup(f'<div>{raw_description}</div>', 'lxml')
    root = soup.select_one('div')
    if not root:
        return None
    anchors = root.find_all('a', href=True)
    if len(anchors) != 1:
        return None
    anchor = anchors[0]
    href = (anchor.get('href') or '').strip()
    if not href:
        return None
    for node in root.descendants:
        if isinstance(node, NavigableString):
            trimmed = re.sub(r'\s*Sign up today!?\s*$', '', str(node), flags=re.IGNORECASE)
            if trimmed != str(node):
                node.replace_with(trimmed)
    teaser = root.decode_contents().strip()
    if not teaser:
        return None
    return teaser, href, 'Sign up today!'


def _pilot_office_hours_teaser_and_register(
    raw_description: str,
) -> tuple[str, str, str] | None:
    soup = BeautifulSoup(f'<div>{raw_description}</div>', 'lxml')
    root = soup.select_one('div')
    if not root:
        return None
    register = root.find('a', href=_PILOT_OFFICE_HOURS_REGISTER_HREF)
    if not register:
        return None
    href = (register.get('href') or '').strip()
    label = register.get_text(strip=True) or 'Register here'
    parent = register.parent
    register.decompose()
    if parent and parent.name == 'p':
        for node in reversed(list(parent.children)):
            if isinstance(node, NavigableString) and node.strip() == '.':
                node.extract()
                break
            if isinstance(node, NavigableString) and node.strip():
                break
    teaser = root.decode_contents().strip()
    if not teaser or not href:
        return None
    return teaser, href, label


def _news_post_body_html(
    body_html: str,
    abstract_html: str,
    *,
    redirect_tag: bool,
    body_from_html: str | None = None,
) -> str:
    """Detail body for non-redirect posts defaults to the list abstract.

    ``body_from_html`` is pre-``_rewrite_internal_hrefs`` markup so placeholder import
    sees Joomla paths (``/opportunities/...``) rather than ``get_absolute_url()`` paths
    (``/generated/...``).
    """
    if redirect_tag:
        return body_html or ''
    if (body_html or '').strip():
        return body_html
    source = body_from_html if body_from_html is not None else abstract_html
    return blog_scrape.build_news_detail_body_from_abstract(source or '')


def _apply_imported_post_body(
    post: Post,
    body_html: str,
    *,
    language: str,
    publisher,
    site_base: str,
    scrape_root: Path,
    filer_folder_path: list[str] | None = None,
    first_image_class: str = '',
    image_class_index: int = 0,
) -> None:
    """Write article body per apphook ``use_placeholder`` (plugins vs ``post_text``)."""
    body_html = (body_html or '').strip()
    if post.app_config.use_placeholder:
        post.set_current_language(language)
        if post.post_text:
            post.post_text = ''
            post.save()
        if not body_html:
            return
        populate_blog_post_body_from_html(
            post,
            body_html,
            language,
            publisher,
            internal_page_for_url=lambda path, create=False: internal_page_for_url(
                path, language, create=create
            ),
            rewrite_url=rewrite_support_url,
            site_base=site_base,
            image_fetcher=lambda src, label: _import_scraped_body_image(
                src, label, root=scrape_root, publisher=publisher, folder_path=filer_folder_path
            ),
            filer_folder_path=filer_folder_path,
            first_image_class=first_image_class,
            image_class_index=image_class_index,
        )
        return
    post.set_current_language(language)
    post.post_text = body_html
    post.save()


def _import_scraped_body_image(
    src: str,
    label: str,
    *,
    root: Path,
    publisher,
    folder_path: list[str] | None,
):
    prefix = blog_scrape.SCRAPED_IMAGE_PREFIX
    if not src.startswith(prefix):
        return None
    relative = Path(src[len(prefix):])
    if relative.is_absolute():
        return None
    root = root.resolve()
    path = (root / relative).resolve()
    if root not in path.parents or not path.is_file():
        return None
    return import_filer_image(path, publisher, label=label, folder_path=folder_path)


def import_news_row(
    config: BlogConfig,
    row: dict,
    *,
    target: BlogTarget,
    root: Path,
    language: str,
    publisher,
    no_publish: bool,
    site_base: str,
    thumbnail_options: PortBlogThumbnailOptions,
) -> Post:
    newsletter_redirect = target.key == 'newsletters'
    kind = (
        'external_with_redirect'
        if newsletter_redirect
        else blog_scrape.normalize_news_kind(row.get('kind', 'external_sans_redirect'))
    )
    raw_description = row.get('abstract_html', '')
    description = blog_scrape.prepare_news_abstract_html(raw_description)
    title = blog_scrape.plain_news_title(row.get('title') or '')
    site_host = urlparse(site_base).netloc
    redirect_tag = kind in blog_scrape.REDIRECT_KINDS
    body_html = ''

    if kind == 'external_with_redirect':
        redirect = row.get('source_url') if newsletter_redirect else None
        if not redirect:
            redirect = blog_scrape.first_offsite_href(description, site_host)
        if not redirect:
            redirect = blog_scrape.first_offsite_href(description, '')
        abstract = (
            blog_scrape.build_external_hidden_abstract(
                raw_description,
                redirect,
                link_label=redirect_blog_tag_name(),
            )
            if redirect
            else _rewrite_internal_hrefs(description, language, site_base)
        )
    elif kind == 'internal_with_redirect':
        abstract = _rewrite_internal_hrefs(description, language, site_base)
        if not blog_scrape.first_internal_href(abstract, site_host):
            internal = blog_scrape.first_internal_href(description, site_host)
            if internal:
                abstract = _rewrite_internal_hrefs(
                    f'<p><a href="{internal}">{title or row.get("slug", "")}</a></p>',
                    language,
                    site_base,
                )
    elif kind == 'external_sans_redirect':
        if row.get('id') == _PILOT_OFFICE_HOURS_NEWS_ID:
            office_hours = _pilot_office_hours_teaser_and_register(raw_description)
            if office_hours:
                teaser, href, label = office_hours
                abstract = _rewrite_internal_hrefs(
                    blog_scrape.prepare_news_abstract_html(teaser), language, site_base
                )
                body_html = blog_scrape.build_action_post_text(teaser, href, label)
            else:
                abstract = _rewrite_internal_hrefs(description, language, site_base)
        elif row.get('id') == _NAIRR_SLACK_WORKSPACE_NEWS_ID:
            slack_signup = _nairr_slack_workspace_teaser_and_signup(raw_description)
            if slack_signup:
                teaser, href, label = slack_signup
                abstract = _rewrite_internal_hrefs(
                    blog_scrape.prepare_news_abstract_html(teaser), language, site_base
                )
                body_html = blog_scrape.build_action_post_text(teaser, href, label)
            else:
                abstract = _rewrite_internal_hrefs(description, language, site_base)
        elif lone_action := blog_scrape.lone_top_level_action_link(raw_description):
            teaser, href, label = lone_action
            abstract = _rewrite_internal_hrefs(
                blog_scrape.prepare_news_abstract_html(teaser), language, site_base
            )
            body_html = blog_scrape.build_action_post_text(teaser, href, label)
        else:
            abstract = _rewrite_internal_hrefs(description, language, site_base)
    else:
        abstract = _rewrite_internal_hrefs(description, language, site_base)

    body_html = _news_post_body_html(
        body_html,
        abstract,
        redirect_tag=redirect_tag,
        body_from_html=description,
    )

    resolved_title = title or row.get('title') or row['slug']
    filer_folder_path = _blog_post_filer_folder_path(
        target, post_title=resolved_title, row=row
    )
    post = _upsert_post(
        config,
        row,
        language=language,
        publisher=publisher,
        no_publish=no_publish,
        abstract_html=abstract,
        post_text='',
        redirect_tag=redirect_tag,
        title=title or None,
        root=root,
        thumbnail_options=thumbnail_options,
        filer_folder_path=filer_folder_path,
    )
    _apply_imported_post_body(
        post,
        body_html,
        language=language,
        publisher=publisher,
        site_base=site_base,
        scrape_root=root,
        filer_folder_path=filer_folder_path,
    )
    return post


def import_projects_row(
    config: BlogConfig,
    row: dict,
    *,
    target: BlogTarget,
    root: Path,
    language: str,
    publisher,
    no_publish: bool,
    site_base: str,
    thumbnail_options: PortBlogThumbnailOptions,
) -> Post:
    html_path = blog_scrape.project_html_path(root, row['slug'])
    html = html_path.read_text(encoding='utf-8') if html_path.is_file() else ''
    title, body = _split_title_body(html) if html else ('', '')
    if body:
        body = _rewrite_internal_hrefs(body, language, site_base)
    resolved_title = title or row.get('title') or row['slug']
    filer_folder_path = _blog_post_filer_folder_path(
        target, post_title=resolved_title, row=row
    )
    post = _upsert_post(
        config,
        row,
        language=language,
        publisher=publisher,
        no_publish=no_publish,
        abstract_html=_first_sentence_lead(body),
        post_text='',
        redirect_tag=False,
        image_border_tag=is_nairr_image_border_required(row.get('slug', '')),
        source_slug=row['slug'],
        title=title or row.get('title'),
        root=root,
        thumbnail_options=thumbnail_options,
        filer_folder_path=filer_folder_path,
    )
    _apply_imported_post_body(
        post,
        body,
        language=language,
        publisher=publisher,
        site_base=site_base,
        scrape_root=root,
        filer_folder_path=filer_folder_path,
        first_image_class=(
            'img-border'
            if is_nairr_image_border_required(row.get('slug', ''))
            else ''
        ),
        image_class_index=nairr_image_border_image_index(row.get('slug', '')),
    )
    return post


def import_blog(
    blog_key: str,
    *,
    root: Path,
    language: str,
    publisher,
    no_publish: bool,
    site_base: str,
    slug_filter: str | None,
) -> int:
    target = BLOG_TARGETS[blog_key]
    ensure_blog_page(target, language, publisher, no_publish)
    config = ensure_blog_config(target, language)
    thumbnail_options = ensure_port_blog_thumbnail_options()
    if blog_key in ('news', 'newsletters'):
        manifest_path = (
            blog_scrape.news_manifest_path(root)
            if blog_key == 'news'
            else blog_scrape.newsletters_manifest_path(root)
        )
        rows = load_manifest(manifest_path)
        importer = lambda row: import_news_row(
            config,
            row,
            target=target,
            root=root,
            language=language,
            publisher=publisher,
            no_publish=no_publish,
            site_base=site_base,
            thumbnail_options=thumbnail_options,
        )
    else:
        rows = _with_projects_feed_ranks(load_manifest(blog_scrape.projects_manifest_path(root)))
        importer = lambda row: import_projects_row(
            config,
            row,
            target=target,
            root=root,
            language=language,
            publisher=publisher,
            no_publish=no_publish,
            site_base=site_base,
            thumbnail_options=thumbnail_options,
        )
    if slug_filter is not None:
        rows = [row for row in rows if row['slug'] == slug_filter]
    count = 0
    for row in rows:
        importer(row)
        count += 1
    return count


def publisher_user():
    return get_user_model().objects.filter(is_superuser=True).first()
