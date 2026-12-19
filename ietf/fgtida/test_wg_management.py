from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from ietf.doc.models import Document, State
from ietf.group.models import Group, Role
from . import core
from . import tests as native_tests
from .models import GitHubAccount, GitHubJob, GitHubRepository, WorkingGroupConfiguration
from .work_items import state_of


@override_settings(FGTIDA_REQUIRE_ADMIN_MFA=False, FGTIDA_MAIL_ENABLED=False)
class WorkingGroupManagementTests(TestCase):
    setUp_native = native_tests.NativeDatatrackerTests.setUp

    def setUp(self):
        self.setUp_native()
        self.wg1 = Group.objects.get(acronym='tidawg1')
        self.wg2 = Group.objects.get(acronym='tidawg2')
        self.org = GitHubAccount.objects.create(organization='fg-tida-wg1')
        WorkingGroupConfiguration.objects.update_or_create(group=self.wg1, defaults={'number': 1, 'topic_acronym': 'cdra', 'github_account': self.org})
        self.chair = self.make_user('wg1-chair')
        person = core.actor_for(self.chair)
        Role.objects.create(group=self.wg1, person=person, email=person.email(), name_id='chair')
        self.client.logout()
        self.client.force_login(self.chair)
        self.url = reverse('fgtida:group-manage', args=['tidawg1'])

    def make_user(self, username):
        from ietf.person.models import Email
        user = get_user_model().objects.create_user(username=username, email=f'{username}@example.test', password='unused-test-password')
        Email.objects.get_or_create(address=user.email, defaults={'person': core.actor_for(user), 'primary': True, 'origin': username})
        return user

    def document(self, name, group, slug='review'):
        doc = Document(name=name, title=name.replace('-', ' '), type_id='tida', group=group)
        core.save_document(doc, core.actor_for(), 'Created.', data=b'text', filename='file.md',
                           state=State.objects.get(type_id='tida', slug=slug))
        return doc

    def test_only_chairs_editors_and_admins_of_this_group(self):
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertContains(self.client.get(reverse('fgtida:group', args=['tidawg1'])), 'Manage')
        self.assertEqual(self.client.get(reverse('fgtida:group-manage', args=['tidawg2'])).status_code, 404)
        self.assertNotContains(self.client.get(reverse('fgtida:group', args=['tidawg2'])), '/manage/')
        member = self.make_user('wg1-member')
        Role.objects.create(group=self.wg1, person=core.actor_for(member), email=core.actor_for(member).email(), name_id='member')
        self.client.force_login(member)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_status_changes_follow_the_workflow_and_stay_in_the_group(self):
        own = self.document('wg1-item', self.wg1, 'submitted')
        other = self.document('wg2-item', self.wg2, 'submitted')
        # Incubated is the plenary's decision, recorded by administrators.
        self.client.post(self.url, {'action': 'state', 'document': own.pk, 'state': 'incubated'})
        self.assertEqual(state_of(own), 'submitted')
        self.client.post(self.url, {'action': 'state', 'document': own.pk, 'state': 'review'})
        self.assertEqual(state_of(own), 'review')
        self.client.post(self.url, {'action': 'state', 'document': own.pk, 'state': 'submitted'})
        self.assertEqual(state_of(own), 'review')
        self.assertEqual(self.client.post(self.url, {'action': 'state', 'document': other.pk, 'state': 'review'}).status_code, 404)
        self.assertEqual(state_of(other), 'submitted')

    def test_participants_are_chosen_among_registered_users(self):
        user = self.make_user('participant')
        person = core.actor_for(user)
        page = self.client.get(self.url, {'people': 'participant'})
        self.assertContains(page, person.name)
        self.client.post(self.url, {'action': 'add_member', 'person': person.pk})
        role = Role.objects.get(group=self.wg1, person=person, name_id='member')
        self.client.post(self.url, {'action': 'remove_member', 'role': role.pk})
        self.assertFalse(Role.objects.filter(pk=role.pk).exists())
        chair_role = Role.objects.get(group=self.wg1, name_id='chair')
        self.assertEqual(self.client.post(self.url, {'action': 'remove_member', 'role': chair_role.pk}).status_code, 404)

    def test_deliverables_link_github_files_of_allowed_organizations(self):
        url = 'https://github.com/fg-tida-wg1/wg1-deliverable/blob/main/src/doc/index.rst'
        self.client.post(self.url, {'action': 'deliverable', 'url': url})
        repository = GitHubRepository.objects.get(account=self.org, name='wg1-deliverable')
        self.assertEqual((repository.group, repository.mode, repository.category, repository.paths),
                         (self.wg1, 'files', 'deliverables', ['src/doc/index.rst']))
        self.assertTrue(GitHubJob.objects.filter(kind='catalog', repository=repository).exists())
        GitHubAccount.objects.create(organization='someone-else')
        self.client.post(self.url, {'action': 'deliverable', 'url': 'https://github.com/someone-else/repo/blob/main/a.md'})
        self.assertFalse(GitHubRepository.objects.filter(name='repo').exists())


@override_settings(FGTIDA_REQUIRE_ADMIN_MFA=False)
class WorkingGroupPageTests(TestCase):
    setUp = native_tests.NativeDatatrackerTests.setUp

    def test_about_page_has_no_status_line_or_generated_description(self):
        group = Group.objects.get(acronym='tidawg1')
        Group.objects.filter(pk=group.pk).update(description='FG-TIDA WG1: Example. Charter decisions remain with FG-TIDA editors.')
        page = self.client.get(reverse('fgtida:group', args=['tidawg1']))
        self.assertNotContains(page, 'WG · Active')
        self.assertNotContains(page, 'Charter decisions remain')
        for section in ['members', 'history', 'charter']:
            self.assertNotContains(self.client.get(f'/group/tidawg1/{section}/'), ' · Active')


@override_settings(FGTIDA_REQUIRE_ADMIN_MFA=False, FGTIDA_MAIL_ENABLED=False)
class IncubationAndSourcesTests(WorkingGroupManagementTests):
    def contribution(self, group, document=None):
        from .models import Contribution
        return Contribution.objects.create(group=group, title='Incubated idea', filename='idea.md', content=b'Idea', document=document)

    def test_chairs_move_incubated_contributions_into_their_group(self):
        incubation = Group.objects.get(acronym='incubation')
        doc = self.document('incubated-idea', incubation, 'submitted')
        item = self.contribution(incubation, doc)
        self.assertContains(self.client.get(self.url), 'Incubated idea')
        self.client.post(self.url, {'action': 'move', 'contribution': item.pk})
        item.refresh_from_db()
        doc.refresh_from_db()
        self.assertEqual((item.group, doc.group), (self.wg1, self.wg1))
        self.assertEqual(item.status, 'pending')
        self.assertEqual(self.client.post(self.url, {'action': 'move', 'contribution': item.pk}).status_code, 404)

    def test_admin_follows_a_github_repository_for_a_contribution(self):
        from .tracked_sources import track_document
        from .models import GitHubSource
        doc = self.document('adopted-item', self.wg1, 'review')
        source = track_document(doc, 'https://github.com/fg-tida-wg1/wg1-new-item', self.user)
        self.assertEqual((source.document, source.sync_mode, source.source_key), (doc, 'automatic', 'file:src/doc/index.rst'))
        self.assertEqual((source.repository.group, source.repository.mode), (self.wg1, 'files'))
        doc.refresh_from_db()
        self.assertEqual(doc.external_url, 'https://github.com/fg-tida-wg1/wg1-new-item/blob/main/src/doc/index.rst')
        other = self.document('another-item', self.wg2, 'review')
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            track_document(other, 'https://github.com/fg-tida-wg1/wg1-new-item', self.user)
        replacement = track_document(doc, 'https://github.com/fg-tida-wg1/wg1-moved/blob/main/item.md', self.user)
        self.assertEqual(GitHubSource.objects.get(pk=source.pk).sync_mode, 'manual')
        self.assertEqual(replacement.sync_mode, 'automatic')


@override_settings(FGTIDA_REQUIRE_ADMIN_MFA=False)
class CharterTests(TestCase):
    setUp = native_tests.NativeDatatrackerTests.setUp

    def test_charter_tab_has_no_title_link_and_migration_fixes_title_and_authors(self):
        from importlib import import_module
        from django.apps import apps
        from django.db import connection
        from .models import DocumentAttribution
        group = Group.objects.get(acronym='tidawg0')
        WorkingGroupConfiguration.objects.update_or_create(group=group, defaults={'number': 0, 'topic_acronym': 'ucto'})
        charter = Document(name='wg0-charter', title='FG-TIDA WG0: Use Cases and Terminology (UCT)', type_id='charter', group=group)
        core.save_document(charter, core.actor_for(), 'Created.', data=b'# Charter', filename='charter.md',
                           state=State.objects.get(type_id='charter', slug='draft'))
        Group.objects.filter(pk=group.pk).update(charter=charter)
        page = self.client.get(reverse('fgtida:charter', args=['tidawg0']))
        self.assertNotContains(page, f'href="{reverse("fgtida:document", args=[charter.name])}">')
        self.assertNotContains(page, 'Use Cases and Terminology (UCT)</a>')
        import_module('ietf.fgtida.migrations.0063_charter_titles_and_authors').fix_charters(apps, connection.schema_editor())
        charter.refresh_from_db()
        self.assertEqual(charter.title, f'FG-TIDA WG0: {group.name} (UCTO)')
        self.assertEqual(DocumentAttribution.objects.get(document=charter).authors, 'Trisha Chakraborty\nLisa Bechtold')


@override_settings(FGTIDA_REQUIRE_ADMIN_MFA=False, FGTIDA_MAIL_ENABLED=False)
class IncubationRoundTripTests(IncubationAndSourcesTests):
    def test_wg_to_incubation_to_another_wg_each_by_its_own_leadership(self):
        incubation = Group.objects.get(acronym='incubation')
        doc = self.document('wg1-proposal', self.wg1, 'submitted')
        item = self.contribution(self.wg1, doc)
        wg2_url = reverse('fgtida:group-manage', args=['tidawg2'])
        # A WG1 chair cannot act in WG2, and only on items still in WG1.
        self.assertEqual(self.client.post(wg2_url, {'action': 'to_incubation', 'contribution': item.pk}).status_code, 404)
        self.client.post(self.url, {'action': 'to_incubation', 'contribution': item.pk})
        item.refresh_from_db()
        doc.refresh_from_db()
        self.assertEqual((item.group, doc.group, item.status), (incubation, incubation, 'pending'))
        # NWI for Incubation is a stream, not a managed working group.
        self.assertEqual(self.client.get(reverse('fgtida:group-manage', args=['incubation'])).status_code, 404)
        wg2_editor = self.make_user('wg2-editor')
        person = core.actor_for(wg2_editor)
        Role.objects.create(group=self.wg2, person=person, email=person.email(), name_id='editor')
        self.client.force_login(wg2_editor)
        self.assertEqual(self.client.post(self.url, {'action': 'move', 'contribution': item.pk}).status_code, 404)
        self.client.post(wg2_url, {'action': 'move', 'contribution': item.pk})
        item.refresh_from_db()
        doc.refresh_from_db()
        self.assertEqual((item.group, doc.group), (self.wg2, self.wg2))

    def test_adopted_contributions_stay_in_their_group(self):
        doc = self.document('adopted-wg1', self.wg1, 'review')
        item = self.contribution(self.wg1, doc)
        self.client.post(self.url, {'action': 'to_incubation', 'contribution': item.pk})
        item.refresh_from_db()
        self.assertEqual(item.group, self.wg1)


@override_settings(FGTIDA_REQUIRE_ADMIN_MFA=False, FGTIDA_MAIL_ENABLED=False)
class PublishedWorkflowTests(IncubationAndSourcesTests):
    def test_labels_and_incubated_items_allocated_to_a_group(self):
        names = dict(State.objects.filter(type_id='tida', used=True).values_list('slug', 'name'))
        self.assertEqual(names, {'submitted': 'Submitted', 'incubated': 'Incubated', 'review': 'Under review',
                                 'published': 'Published', 'rejected': 'Rejected', 'withdrawn': 'Withdrawn'})
        incubation = Group.objects.get(acronym='incubation')
        doc = self.document('queued-idea', incubation, 'incubated')
        item = self.contribution(incubation, doc)
        self.client.post(self.url, {'action': 'move', 'contribution': item.pk})
        doc.refresh_from_db()
        self.assertEqual((doc.group, state_of(doc)), (self.wg1, 'submitted'))

    def test_adoption_puts_the_work_item_under_review(self):
        from .models import Contribution
        doc = self.document('to-adopt', self.wg1, 'submitted')
        item = self.contribution(self.wg1, doc)
        self.client.post(self.url, {'action': 'adopt', 'contribution': item.pk})
        doc.refresh_from_db()
        self.assertEqual(state_of(doc), 'review')
        self.assertEqual(Contribution.objects.get(pk=item.pk).get_status_display(), 'Adopted (Under review)')


@override_settings(FGTIDA_REQUIRE_ADMIN_MFA=False, FGTIDA_MAIL_ENABLED=False)
class IncubatedByChairsTests(IncubationAndSourcesTests):
    def test_only_chairs_and_admins_mark_incubated(self):
        incubation = Group.objects.get(acronym='incubation')
        doc = self.document('nwi-idea', incubation, 'submitted')
        item = self.contribution(incubation, doc)
        editor = self.make_user('wg2-only-editor')
        person = core.actor_for(editor)
        Role.objects.create(group=self.wg2, person=person, email=person.email(), name_id='editor')
        self.client.force_login(editor)
        wg2_url = reverse('fgtida:group-manage', args=['tidawg2'])
        self.assertNotContains(self.client.get(wg2_url), 'Mark Incubated')
        self.assertEqual(self.client.post(wg2_url, {'action': 'incubate', 'contribution': item.pk}).status_code, 404)
        self.assertEqual(state_of(doc), 'submitted')
        chair = self.make_user('wg2-chair')
        person = core.actor_for(chair)
        Role.objects.create(group=self.wg2, person=person, email=person.email(), name_id='chair')
        self.client.force_login(chair)
        self.assertContains(self.client.get(wg2_url), 'Mark Incubated')
        self.client.post(wg2_url, {'action': 'incubate', 'contribution': item.pk})
        self.assertEqual(state_of(doc), 'incubated')
        self.assertEqual(Group.objects.get(pk=doc.group_id), incubation)
