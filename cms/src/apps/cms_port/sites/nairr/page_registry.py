"""
NAIRR page tree for ``create_pages`` / ``scrape_pages --site nairr``.

scrape_path: path on nairrpilot.org (no leading slash).
pattern: import layout — see NAIRR CMS Clone plan.
"""

import hashlib
from dataclasses import dataclass
from typing import Optional

PLACEHOLDER_SENTINEL = '<!-- placeholder -->'

# django CMS ``Page.reverse_id`` is ``varchar(40)``.
REVERSE_ID_MAX_LENGTH = 40


@dataclass(frozen=True)
class PageSpec:
    slug: str
    title: str
    template: str
    scrape_path: str
    pattern: str
    parent_slug: Optional[str] = None
    in_navigation: bool = True
    tested: bool = False
    menu_title: Optional[str] = None


TOP_LEVEL_PAGES = {
    'about': 'About',
    'opportunities': 'Opportunities',
    'projects': 'Projects',
    'apps': 'Apps',
    'news': 'News/Events',
    'help': 'Learn/Get Help',
}


def reverse_id_for_slug(slug: str) -> str:
    key = slug.strip('/') or 'home'
    reverse_id = 'nairr-' + key.replace('/', '-')
    if len(reverse_id) > REVERSE_ID_MAX_LENGTH:
        digest = hashlib.sha1(reverse_id.encode()).hexdigest()[:8]
        reverse_id = f'{reverse_id[:REVERSE_ID_MAX_LENGTH - 9]}-{digest}'
    return reverse_id


# Order: parents before children where parent_slug is set.
# Among siblings in the CMS menu, order matches first occurrence in this list
# (applied after ``create_pages`` import).
PAGE_SPECS = [
    PageSpec(
        '',
        'NAIRR Pilot',
        'fullwidth.html',
        '',
        'home',
        in_navigation=True,
        tested=True,
        menu_title='Home',
    ),
    PageSpec('getting-started', 'Get Started', 'standard.html', 'getting-started', 'getting_started'),
    PageSpec('about', 'About', 'standard.html', '', 'top_level_page'),
    PageSpec(
        'about/overview',
        'Overview',
        'standard.html',
        'about/overview',
        'article',
        parent_slug='about',
        tested=True,
    ),
    PageSpec('about/secure', 'NAIRR Secure', 'standard.html', 'about/secure', 'article', parent_slug='about'),
    PageSpec('opportunities', 'Opportunities', 'standard.html', '', 'top_level_page'),
    PageSpec(
        'opportunities/startup-project',
        'Start-Up Project',
        'standard.html',
        'opportunities/startup-project',
        'article',
        parent_slug='opportunities',
    ),
    PageSpec(
        'opportunities/allocations',
        'Research Resources',
        'standard.html',
        'opportunities/allocations',
        'article',
        parent_slug='opportunities',
    ),
    PageSpec(
        'opportunities/education-call',
        'Educational Resources',
        'standard.html',
        'opportunities/education-call',
        'article',
        parent_slug='opportunities',
    ),
    PageSpec(
        'opportunities/deep-partnerships',
        'Deep Partnerships',
        'standard.html',
        'opportunities/deep-partnerships',
        'article',
        parent_slug='opportunities',
    ),
    PageSpec(
        'opportunities/pilotresources-legacy',
        'Open Data, Models, and More',
        'standard.html',
        'pilotresources',
        'article',
        parent_slug='opportunities',
    ),
    PageSpec(
        'opportunities/how-review-matching-works',
        'How Request Review & Matching Works',
        'standard.html',
        'opportunities/how-review-matching-works',
        'article',
        parent_slug='opportunities',
    ),
    PageSpec(
        'opportunities/speaker-request',
        'Request a NAIRR Pilot Speaker',
        'standard.html',
        'opportunities/speaker-request',
        'article',
        parent_slug='opportunities',
    ),
    PageSpec('projects', 'Projects', 'standard.html', '', 'top_level_page'),
    PageSpec('apps', 'Apps', 'standard.html', '', 'top_level_page'),
    PageSpec(
        'projects/awarded',
        'Resource Allocations',
        'standard.html',
        'projects/awarded',
        'article',
        parent_slug='projects',
    ),
    PageSpec(
        'projects/demo',
        'Demonstration Projects',
        'standard.html',
        'projects/demo',
        'article',
        parent_slug='projects',
    ),
    PageSpec(
        'projects/expansion',
        'Expansion Projects',
        'standard.html',
        'projects/expansion',
        'article',
        parent_slug='projects',
    ),
    PageSpec(
        'map',
        'Projects Map',
        'fullwidth.html',
        'map',
        'empty',
        parent_slug='projects',
    ),
    PageSpec(
        'projects/sandbox',
        'Sandbox Projects',
        'standard.html',
        'projects/sandbox',
        'article',
        parent_slug='projects',
    ),
    PageSpec(
        'projects/highlights',
        'Project Highlights',
        'standard.html',
        'projects/highlights',
        'blog',
        parent_slug='projects',
    ),
    PageSpec('news', 'News/Events', 'standard.html', '', 'top_level_page'),
    PageSpec(
        'news/news',
        'News',
        'standard.html',
        'news/news',
        'blog',
        parent_slug='news',
    ),
    PageSpec(
        'news/newsletters',
        'Newsletters',
        'standard.html',
        'news/newsletters',
        'blog',
        parent_slug='news',
    ),
    PageSpec(
        'news/events',
        'Events and Training',
        'standard.html',
        'news/events',
        'article',
        parent_slug='news',
    ),
    PageSpec(
        'news/community-workshops',
        'Community Workshops',
        'standard.html',
        'news/community-workshops',
        'article',
        parent_slug='news',
    ),
    PageSpec(
        'news/video',
        'Videos Archive',
        'standard.html',
        'news/video',
        'article',
        parent_slug='news',
    ),
    PageSpec('help', 'Learn/Get Help', 'standard.html', '', 'top_level_page'),
    PageSpec(
        'help/faq',
        'Frequently Asked Questions',
        'standard.html',
        'help/faq',
        'faq',
        parent_slug='help',
        tested=True,
    ),
    PageSpec(
        'help/videos',
        'Videos Archive',
        'standard.html',
        'help/videos',
        'article',
        parent_slug='help',
    ),
    PageSpec(
        'help/presentations',
        'Getting Started Presentations',
        'standard.html',
        'help/presentations',
        'article',
        parent_slug='help',
    ),
    PageSpec(
        'help/office-hours',
        'Office Hours',
        'standard.html',
        'help/office-hours',
        'article',
        parent_slug='help',
    ),
]


TESTED_PAGE_SLUGS = tuple(spec.slug for spec in PAGE_SPECS if spec.tested)


def first_child_spec(parent_slug: str) -> Optional[PageSpec]:
    """First ``PAGE_SPECS`` entry with ``parent_slug`` (stable menu/redirect target)."""
    for spec in PAGE_SPECS:
        if spec.parent_slug == parent_slug:
            return spec
    return None


def specs_for_tested() -> list[PageSpec]:
    """Pages to import/remove for ``--tested`` (parents before children, de-duplicated)."""
    ordered: list[PageSpec] = []
    seen: set[str] = set()
    for slug in TESTED_PAGE_SLUGS:
        spec = spec_by_slug(slug if slug else 'home')
        if not spec:
            continue
        for item in expand_specs_with_ancestors([spec]):
            if item.slug not in seen:
                seen.add(item.slug)
                ordered.append(item)
    return ordered


def scrape_targets():
    """Unique scrape paths for ``scrape_pages --site nairr --all``."""
    seen = set()
    for spec in PAGE_SPECS:
        if spec.pattern in ('top_level_page', 'home', 'blog'):
            continue
        path = spec.scrape_path
        if path not in seen:
            seen.add(path)
            yield path


def spec_by_slug(slug: str) -> Optional[PageSpec]:
    normalized = slug.strip('/')
    if normalized == 'home':
        normalized = ''
    for spec in PAGE_SPECS:
        if spec.slug == normalized:
            return spec
    return None


def expand_specs_with_ancestors(specs: list[PageSpec]) -> list[PageSpec]:
    """Ensure top-level pages exist when importing a single child (e.g. about/overview)."""
    by_slug = {s.slug: s for s in PAGE_SPECS}
    ordered: list[PageSpec] = []
    seen: set[str] = set()

    def visit(slug: str) -> None:
        if slug in seen:
            return
        spec = by_slug.get(slug)
        if not spec:
            return
        if spec.parent_slug:
            visit(spec.parent_slug)
        ordered.append(spec)
        seen.add(slug)

    for spec in specs:
        visit(spec.slug)
    return ordered
