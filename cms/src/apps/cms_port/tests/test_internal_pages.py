from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

from cms.api import create_page

from apps.cms_port.sites.nairr import internal_pages
from apps.cms_port.sites.nairr.page_registry import PageSpec, reverse_id_for_slug


class RegistrySlugFromSitePathTests(SimpleTestCase):
    def test_strips_generated_container_prefix(self):
        self.assertEqual(
            internal_pages.registry_slug_from_site_path('/generated/opportunities/startup-project/'),
            'opportunities/startup-project',
        )

    def test_leaves_registry_slug_unchanged(self):
        self.assertEqual(
            internal_pages.registry_slug_from_site_path('/opportunities/startup-project'),
            'opportunities/startup-project',
        )

    def test_legacy_resources_alias_targets_opportunities_child(self):
        self.assertEqual(
            internal_pages.SLUG_ALIASES['pilotresources'],
            'opportunities/pilotresources-legacy',
        )

    def test_generated_container_alone_is_home_slug(self):
        self.assertEqual(internal_pages.registry_slug_from_site_path('/generated/'), '')

    def test_normalize_strips_language_prefix_before_generated(self):
        self.assertEqual(
            internal_pages.normalize_site_path_for_lookup('/en/generated/opportunities/startup-project/'),
            '/generated/opportunities/startup-project',
        )

    def test_normalize_absolute_url_to_path(self):
        self.assertEqual(
            internal_pages.normalize_site_path_for_lookup(
                'http://127.0.0.1:8003/en/generated/opportunities/startup-project/'
            ),
            '/generated/opportunities/startup-project',
        )


class BlankSpecForChildTests(SimpleTestCase):
    def test_nested_child_of_registered_parent_keeps_existing_behavior(self):
        spec = internal_pages._blank_spec_for_child('opportunities/reporting-guidance')
        self.assertIsNotNone(spec)
        self.assertEqual(spec.parent_slug, 'opportunities')
        self.assertEqual(spec.title, 'Reporting Guidance')

    def test_bare_top_level_slug_gets_spec_under_generated(self):
        spec = internal_pages._blank_spec_for_child('reporting-guidance')
        self.assertIsNotNone(spec)
        self.assertIsNone(spec.parent_slug)
        self.assertEqual(spec.slug, 'reporting-guidance')
        self.assertEqual(spec.title, 'Reporting Guidance')

    def test_nested_child_of_unregistered_parent_is_unresolvable(self):
        spec = internal_pages._blank_spec_for_child('not-a-real-section/child-page')
        self.assertIsNone(spec)


class InternalPageCreationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.publisher = get_user_model().objects.create_superuser(
            'cms_port_internal_pages', 'internal-pages@example.com', 'unused'
        )

    def test_auto_creation_requires_generated_container(self):
        create_page(
            title='Projects',
            template='standard.html',
            language='en',
            slug='projects',
            reverse_id='nairr-projects-root',
            created_by=self.publisher,
            published=False,
        )
        spec = PageSpec('projects', 'Projects', 'standard.html', '', 'empty')
        with self.assertRaisesMessage(RuntimeError, 'without a Generated container'):
            internal_pages._get_or_create_page(spec, 'en', create=True)
        self.assertTrue(
            internal_pages.Page.objects.filter(reverse_id='nairr-projects-root').exists()
        )

    def test_auto_creation_uses_generated_container(self):
        generated = create_page(
            title='Generated',
            template='standard.html',
            language='en',
            slug='generated',
            reverse_id=reverse_id_for_slug('generated'),
            created_by=self.publisher,
            published=False,
        )
        spec = PageSpec('projects', 'Projects', 'standard.html', '', 'empty')
        page = internal_pages._get_or_create_page(spec, 'en', create=True)
        self.assertEqual(page.node.parent_id, generated.node.pk)

    def test_unregistered_page_creation_is_idempotent(self):
        create_page(
            title='Generated',
            template='standard.html',
            language='en',
            slug='generated',
            reverse_id=reverse_id_for_slug('generated'),
            created_by=self.publisher,
            published=False,
        )
        spec = internal_pages._blank_spec_for_child('projects/demo/hydrogen')
        first = internal_pages._get_or_create_page(
            spec, 'en', registered=False, create=True
        )
        second = internal_pages._get_or_create_page(
            spec, 'en', registered=False, create=True
        )
        self.assertEqual(second.pk, first.pk)
        self.assertEqual(
            internal_pages._get_or_create_page(
                spec, 'en', registered=False, create=False
            ).pk,
            first.pk,
        )
