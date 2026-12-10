from django.contrib.auth import get_user_model
from django.test import TestCase

from cms.api import create_page
from cms.models import Page

from apps.cms_port.common.registry_pages import (
    GENERATED_CONTAINER_SLUG,
    find_page_for_registry_slug,
    is_under_generated,
)
from apps.cms_port.sites.nairr import blog_import, page_registry
from apps.cms_port.sites.nairr.page_registry import reverse_id_for_slug

TEST_LANGUAGE = 'en'


class BlogRegistryTreeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        publisher = get_user_model().objects.filter(is_superuser=True).first()
        if publisher is None:
            publisher = get_user_model().objects.create_superuser(
                'cms_port_blog_tree_test',
                'blog-tree-test@example.com',
                'unused',
            )
        cls.publisher = publisher
        cls.generated = create_page(
            title='Generated',
            template='standard.html',
            language=TEST_LANGUAGE,
            slug=GENERATED_CONTAINER_SLUG,
            parent=None,
            reverse_id=reverse_id_for_slug(GENERATED_CONTAINER_SLUG),
            created_by=publisher,
            published=False,
        )
        news_spec = page_registry.spec_by_slug('news')
        cls.news_under_generated = create_page(
            title=news_spec.title,
            template=news_spec.template,
            language=TEST_LANGUAGE,
            slug='news',
            parent=cls.generated,
            reverse_id=reverse_id_for_slug(news_spec.slug),
            created_by=publisher,
            published=False,
        )
        events_spec = page_registry.spec_by_slug('news/events')
        cls.events_under_generated = create_page(
            title=events_spec.title,
            template=events_spec.template,
            language=TEST_LANGUAGE,
            slug='events',
            parent=cls.news_under_generated,
            reverse_id=reverse_id_for_slug(events_spec.slug),
            created_by=publisher,
            published=False,
        )

    def test_ensure_blog_page_places_blog_under_generated(self):
        create_page(
            title='News/Events',
            template='standard.html',
            language=TEST_LANGUAGE,
            slug='news',
            parent=None,
            reverse_id='nairr-news-root-copy',
            created_by=self.publisher,
            published=False,
        )
        target = blog_import.BLOG_TARGETS['news']
        page = blog_import.ensure_blog_page(
            target, TEST_LANGUAGE, self.publisher, no_publish=True
        )
        draft = page.get_draft_object() if hasattr(page, 'get_draft_object') else page
        self.assertTrue(is_under_generated(draft, page_registry))
        title = draft.get_title_obj(TEST_LANGUAGE)
        self.assertEqual(title.path, 'generated/news/news')

    def test_blog_ancestor_is_created_under_generated(self):
        blog_import.ensure_blog_page(
            blog_import.BLOG_TARGETS['news'], TEST_LANGUAGE, self.publisher, no_publish=True
        )
        generated_news = Page.objects.drafts().filter(
            reverse_id=reverse_id_for_slug('news')
        ).first()
        self.assertIsNotNone(generated_news)
        self.assertTrue(is_under_generated(generated_news, page_registry))
        self.assertTrue(
            Page.objects.drafts().filter(reverse_id=reverse_id_for_slug('news/events')).exists()
        )

        self.assertFalse(
            Page.objects.drafts().filter(
                node__parent__isnull=True, reverse_id=reverse_id_for_slug('news')
            ).exists()
        )

    def test_find_page_for_registry_slug_ignores_root_page(self):
        """Registry lookup remains scoped to Generated even when a root page has the same path."""
        create_page(
            title='News/Events',
            template='standard.html',
            language=TEST_LANGUAGE,
            slug='news',
            parent=None,
            reverse_id='nairr-news-root-copy',
            created_by=self.publisher,
            published=False,
        )
        blog_import.ensure_blog_page(
            blog_import.BLOG_TARGETS['news'], TEST_LANGUAGE, self.publisher, no_publish=True
        )
        found = find_page_for_registry_slug('news', TEST_LANGUAGE, page_registry)
        self.assertEqual(found.pk, self.news_under_generated.pk)
        self.assertTrue(is_under_generated(found, page_registry))

    def test_ensure_registry_page_is_idempotent(self):
        first = blog_import._ensure_registry_page('news', TEST_LANGUAGE, self.publisher, True)
        second = blog_import._ensure_registry_page('news', TEST_LANGUAGE, self.publisher, True)
        self.assertEqual(first.pk, second.pk)
