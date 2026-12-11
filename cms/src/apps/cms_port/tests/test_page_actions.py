from io import StringIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase

from cms.api import create_page
from cms.models import Page, Title

from apps.cms_port.common.page_actions import GENERATED_CONTAINER_SLUG, port_page, refresh
from apps.cms_port.common.registry_pages import BLOG_APPHOOK
from apps.cms_port.management.commands.create_blog import Command as CreateBlogCommand
from apps.cms_port.management.commands.create_pages import Command as CreatePagesCommand
from apps.cms_port.management.commands.scrape_blog import Command as ScrapeBlogCommand
from apps.cms_port.management.commands.scrape_pages import Command as ScrapePagesCommand
from apps.cms_port.sites.nairr.page_registry import reverse_id_for_slug, spec_by_slug

TEST_LANGUAGE = 'en'


class PortPageEligibilityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        publisher = get_user_model().objects.filter(is_superuser=True).first()
        if publisher is None:
            publisher = get_user_model().objects.create_superuser(
                'cms_port_page_actions_test',
                'page-actions-test@example.com',
                'unused',
            )
        cls.publisher = publisher
        cls.generated = create_page(
            title='Generated',
            template='standard.html',
            language=TEST_LANGUAGE,
            slug='generated',
            parent=None,
            reverse_id=reverse_id_for_slug(GENERATED_CONTAINER_SLUG),
            created_by=publisher,
            published=False,
        )
        about_spec = spec_by_slug('about/overview')
        cls.about_under_generated = create_page(
            title=about_spec.title,
            template=about_spec.template,
            language=TEST_LANGUAGE,
            slug='overview',
            parent=cls.generated,
            reverse_id=reverse_id_for_slug(about_spec.slug),
            created_by=publisher,
            published=False,
        )
        news_spec = spec_by_slug('news/news')
        cls.news_at_root = create_page(
            title=news_spec.title,
            template=news_spec.template,
            language=TEST_LANGUAGE,
            slug='news',
            parent=None,
            reverse_id=reverse_id_for_slug(news_spec.slug),
            created_by=publisher,
            published=False,
        )
        draft = cls.news_at_root.get_draft_object()
        draft.application_urls = BLOG_APPHOOK
        draft.save(update_fields=['application_urls'])

    def test_registry_page_under_generated_has_port_actions(self):
        self.assertIsNotNone(port_page(self.about_under_generated))

    def test_blog_page_at_root_has_no_port_actions(self):
        self.assertIsNone(port_page(self.news_at_root))

    def test_generated_root_has_port_actions(self):
        port = port_page(self.generated)
        self.assertIsNotNone(port)
        self.assertTrue(port.is_root)


class RefreshTests(TestCase):
    def test_refresh_deletes_and_recreates_page_with_registry_title(self):
        get_user_model().objects.create_superuser(
            'cms_port_refresh_test', 'refresh-test@example.com', 'unused'
        )
        spec = spec_by_slug('opportunities/pilotresources-legacy')
        with mock.patch('apps.cms_port.sites.nairr.scrape_lib.scrape_one'), \
                mock.patch('apps.cms_port.sites.nairr.import_pages.populate_page_content'):
            call_command('create_pages', slug=spec.slug, stdout=StringIO())
            page = Page.objects.drafts().get(reverse_id=reverse_id_for_slug(spec.slug))
            Title.objects.filter(page=page).update(title='Stale title')
            old_pk = page.pk
            result = refresh(port_page(page), include_children=False)
        self.assertEqual(result.refreshed, ['opportunities/pilotresources-legacy'])
        new = Page.objects.drafts().get(reverse_id=reverse_id_for_slug(spec.slug))
        self.assertNotEqual(new.pk, old_pk)
        self.assertEqual(new.get_title(TEST_LANGUAGE), spec.title)
        self.assertTrue(new.is_published(TEST_LANGUAGE))


class ReplaceForceAliasTests(TestCase):
    def test_create_pages_accepts_replace_and_force(self):
        parser = CreatePagesCommand().create_parser('manage.py', 'create_pages')
        self.assertTrue(parser.parse_args(['--replace']).replace)
        self.assertTrue(parser.parse_args(['--force']).replace)
        self.assertFalse(parser.parse_args([]).replace)

    def test_scrape_pages_accepts_replace_and_force(self):
        parser = ScrapePagesCommand().create_parser('manage.py', 'scrape_pages')
        self.assertTrue(parser.parse_args(['--replace']).force)
        self.assertTrue(parser.parse_args(['--force']).force)
        self.assertFalse(parser.parse_args([]).force)

    def test_scrape_blog_accepts_replace_and_force(self):
        parser = ScrapeBlogCommand().create_parser('manage.py', 'scrape_blog')
        self.assertTrue(parser.parse_args(['--replace']).force)
        self.assertTrue(parser.parse_args(['--force']).force)
        self.assertFalse(parser.parse_args([]).force)

    def test_create_blog_accepts_replace_and_force(self):
        parser = CreateBlogCommand().create_parser('manage.py', 'create_blog')
        self.assertTrue(parser.parse_args(['--replace']).force)
        self.assertTrue(parser.parse_args(['--force']).force)
        self.assertFalse(parser.parse_args([]).force)
