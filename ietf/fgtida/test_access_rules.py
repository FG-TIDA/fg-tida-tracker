"""Access rules checked with separate synthetic accounts, by direct address."""
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from ietf.doc.models import Document, State
from ietf.group.models import Group, Role
from . import core
from . import tests as native_tests
from .models import Contribution, DocumentFormat, SubmissionJob
from .source_packages import pack


@override_settings(FGTIDA_REQUIRE_ADMIN_MFA=False, FGTIDA_MAIL_ENABLED=False)
class AccessRuleTests(TestCase):
    setUp_native = native_tests.NativeDatatrackerTests.setUp

    def setUp(self):
        self.setUp_native()
        self.client.logout()
        self.wg1 = Group.objects.get(acronym='tidawg1')
        self.wg2 = Group.objects.get(acronym='tidawg2')
        self.author, self.stranger = self.account('author'), self.account('stranger')
        self.chair1, self.chair2 = self.account('chair-one'), self.account('chair-two')
        self.role1 = self.lead(self.chair1, self.wg1)
        self.lead(self.chair2, self.wg2)
        self.item = Contribution.objects.create(title='Private proposal', group=self.wg1, submitter=self.author,
            contact_email=self.author.email, filename='proposal.zip', content=pack({'index.rst': b'Private text'}),
            source_archive=pack({'index.rst': b'Private text'}))

    def account(self, name):
        from ietf.person.models import Email
        user = get_user_model().objects.create_user(username=name, email=f'{name}@example.test', password='unused-test-password')
        Email.objects.get_or_create(address=user.email, defaults={'person': core.actor_for(user), 'primary': True, 'origin': name})
        return user

    def lead(self, user, group):
        person = core.actor_for(user)
        return Role.objects.create(group=group, person=person, email=person.email(), name_id='chair')

    def status(self, user, url, data=None):
        self.client.logout()
        if user:
            self.client.force_login(user)
        return (self.client.get(url) if data is None else self.client.post(url, data)).status_code

    def test_private_submissions_are_limited_to_their_author(self):
        urls = [reverse('fgtida:contribution', args=[self.item.pk]),
                reverse('fgtida:contribution-download', args=[self.item.pk]),
                reverse('fgtida:contribution-source', args=[self.item.pk]),
                reverse('fgtida:contribution-asset', args=[self.item.pk, 'index.rst'])]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.status(None, url), 302)
                for other in (self.stranger, self.chair2):
                    self.assertEqual(self.status(other, url), 404)
                self.assertEqual(self.status(self.author, url), 200)

    def test_submission_status_is_limited_to_the_account_that_submitted(self):
        job = SubmissionJob.objects.create(user=self.author, form_data={})
        url = reverse('fgtida:submission-job', args=[job.pk])
        self.assertEqual(self.status(None, url), 302)
        self.assertEqual(self.status(self.stranger, url), 404)
        self.assertEqual(self.status(self.author, url), 200)

    def test_private_document_formats_are_not_downloadable_by_others(self):
        doc = Document(name='format-item', title='Format item', type_id='tida', group=self.wg1)
        core.save_document(doc, core.actor_for(), 'Created.', data=b'text', filename='file.md',
                           state=State.objects.get(type_id='tida', slug='submitted'))
        record = DocumentFormat.objects.create(document=doc, revision=doc.rev, kind='zip', filename='source.zip',
                                               content=pack({'index.rst': b'Private text'}), is_public=False)
        url = reverse('fgtida:document-format', args=[record.pk])
        for user in (None, self.stranger, self.chair2):
            self.assertEqual(self.status(user, url), 404)

    def test_group_management_ends_with_the_role_and_stays_in_the_group(self):
        own, other = (reverse('fgtida:group-manage', args=[name]) for name in ('tidawg1', 'tidawg2'))
        self.assertEqual(self.status(self.chair1, own), 200)
        self.assertEqual(self.status(self.chair1, other), 404)
        self.assertEqual(self.status(self.chair2, own, {'action': 'reject', 'contribution': self.item.pk}), 404)
        self.assertEqual(self.status(self.chair2, other, {'action': 'reject', 'contribution': self.item.pk}), 404)
        self.role1.delete()
        self.assertEqual(self.status(self.chair1, own), 404)
        self.assertEqual(self.status(self.chair1, own, {'action': 'reject', 'contribution': self.item.pk}), 404)
        self.item.refresh_from_db()
        self.assertEqual(self.item.status, 'pending')

    def test_malformed_record_ids_are_unknown_records(self):
        url = reverse('fgtida:group-manage', args=['tidawg1'])
        for action, field in (('adopt', 'contribution'), ('move', 'contribution'), ('to_incubation', 'contribution'),
                              ('state', 'document'), ('add_member', 'person'), ('remove_member', 'role')):
            for value in ('', 'abc', '-1', '1 OR 1=1', '9' * 40):
                with self.subTest(action=action, value=value):
                    self.assertEqual(self.status(self.chair1, url, {'action': action, field: value}), 404)

    def test_administration_is_closed_to_ordinary_accounts(self):
        for url in ('/admin/', '/admin/auth/user/', '/admin/fgtida/contribution/', f'/admin/fgtida/contribution/{self.item.pk}/change/'):
            for user in (None, self.stranger, self.chair1):
                self.assertEqual(self.status(user, url), 302)

    def test_account_events_are_logged_without_personal_data(self):
        with self.assertLogs('django.security.accounts', 'WARNING') as logs:
            self.client.login(username='typed-by-mistake', password='wrong')
            self.stranger.is_staff = True
            self.stranger.save()
        text = '\n'.join(logs.output)
        self.assertIn('event=sign_in_failed', text)
        self.assertIn(f'event=privileges_changed user={self.stranger.pk}', text)
        self.assertNotIn('typed-by-mistake', text)
        self.assertNotIn('@', text)

    def test_security_contact_is_published(self):
        response = self.client.get('/.well-known/security.txt')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response['Content-Type'].startswith('text/plain'))
        self.assertContains(response, 'Contact: mailto:')
        self.assertContains(response, 'Expires: ')


class PipeTests(SimpleTestCase):
    def test_commands_run_without_a_shell(self):
        from ietf.utils.pipe import pipe
        self.assertEqual(pipe('echo "one two" ; echo $HOME')[:2], (0, b'one two ; echo $HOME\n'))
        self.assertEqual(pipe(['cat'], b'input')[:2], (0, b'input'))
        self.assertEqual(pipe('no-such-program-here')[0], 127)
