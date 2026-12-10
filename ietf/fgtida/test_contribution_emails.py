"""E-mail addresses in contributions, the contribution report and the Paris meeting outputs."""
import subprocess
import tempfile
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from . import tests as native_tests
from .source_packages import pack
from .submission_sources import prepare_source
from .submission_template import email_problem, personal_addresses

PRIVATE = 'jane.doe@company.com'


def source_with(contact):
    return native_tests.template_source().replace(b'Contact: expert@example.test', b'Contact: ' + contact.encode())


def rst_upload(contact):
    return SimpleUploadedFile('contribution.zip', pack({'index.rst': source_with(contact)}))


class EmailDetectionTests(SimpleTestCase):
    def test_personal_address_is_reported_as_private_data(self):
        message = email_problem((f'Contact: {PRIVATE}'.encode(), 'index.rst'))
        self.assertIn('e-mail addresses (private data)', message)
        self.assertIn('cannot be accepted', message)
        self.assertIn(PRIVATE, message)

    def test_documentation_secretariat_and_image_names_are_not_personal(self):
        text = (b'expert@example.test bob@example.com tsbfgtida@itu.int fgtida@lists.itu.int '
                b'.. image:: images/logo@2x.png')
        self.assertEqual(personal_addresses((text, 'index.rst')), [])
        self.assertIsNone(email_problem((text, 'index.rst')))

    def test_addresses_inside_zip_and_word_files_are_found(self):
        archive = pack({'index.rst': source_with(PRIVATE), 'chapters/a.rst': b'Write to a.b@corp.org.\n'})
        self.assertEqual(personal_addresses((archive, 'source.zip')), ['a.b@corp.org', PRIVATE])
        word = subprocess.run(['pandoc', '-f', 'rst', '-t', 'docx'], input=source_with(PRIVATE),
                              capture_output=True, check=True).stdout
        self.assertEqual(personal_addresses((word, 'contribution.docx')), [PRIVATE])


@override_settings(FGTIDA_UPLOAD_SCAN_REQUIRED=False)
class SubmissionRejectionTests(TestCase):
    def test_rst_upload_with_an_address_is_rejected(self):
        with self.assertRaises(ValidationError) as caught:
            prepare_source('rst', upload=rst_upload(PRIVATE), entry='index.rst')
        self.assertTrue(any('private data' in message and PRIVATE in message for message in caught.exception.messages))

    def test_word_upload_with_an_address_is_rejected(self):
        word = subprocess.run(['pandoc', '-f', 'rst', '-t', 'docx'], input=source_with(PRIVATE),
                              capture_output=True, check=True).stdout
        with self.assertRaises(ValidationError) as caught:
            prepare_source('word', upload=SimpleUploadedFile('contribution.docx', word))
        self.assertTrue(any('private data' in message for message in caught.exception.messages))

    def test_email_and_template_problems_are_reported_together(self):
        source = source_with(PRIVATE).replace(b'Keywords\n--------\n\nIdentity, trust\n\n', b'')
        upload = SimpleUploadedFile('contribution.zip', pack({'index.rst': source}))
        with self.assertRaises(ValidationError) as caught:
            prepare_source('rst', upload=upload, entry='index.rst')
        messages = caught.exception.messages
        self.assertTrue(any('private data' in message for message in messages))
        self.assertTrue(any('Keywords' in message for message in messages))
        self.assertIn('https://fg-tida.github.io/spec-template/', messages)

    def test_upload_without_personal_addresses_is_accepted(self):
        prepared = prepare_source('rst', upload=rst_upload('GitHub: @expert'), entry='index.rst')
        self.assertIn('template_validation', prepared['manifest'])


@override_settings(FGTIDA_REQUIRE_ADMIN_MFA=False, FGTIDA_UPLOAD_SCAN_REQUIRED=False)
class ContributionReportTests(TestCase):
    def setUp(self):
        native_tests.NativeDatatrackerTests.setUp(self)

    def test_lists_legacy_and_address_problems_with_contributor_emails(self):
        from .models import Contribution
        from .source_packages import prepare_zip
        legacy_user = get_user_model().objects.create_user('legacy', 'legacy.author@corp.org', 'x')
        clean_user = get_user_model().objects.create_user('clean', 'clean.author@corp.org', 'x')
        email_user = get_user_model().objects.create_user('emails', 'email.author@corp.org', 'x')
        Contribution.objects.create(submitter=legacy_user, group=self.root, title='Legacy PDF', filename='old.pdf', content=b'%PDF')
        good, manifest = prepare_zip(pack({'index.rst': native_tests.template_source()}), 'index.rst', '', complete=True)
        Contribution.objects.create(submitter=clean_user, group=self.root, title='Clean', filename='c.zip', content=good,
                                    source_archive=good, source_manifest={**manifest, 'method': 'rst'})
        bad = pack({'index.rst': source_with(PRIVATE)})
        Contribution.objects.create(submitter=email_user, group=self.root, title='With address', filename='e.zip', content=bad,
                                    source_archive=bad, source_manifest={'entry_document': 'index.rst', 'method': 'rst'},
                                    contact_name='Jane', contact_email='jane.contact@corp.org')
        out = StringIO()
        with tempfile.NamedTemporaryFile(suffix='.csv', delete=False) as handle:
            call_command('report_fgtida_contributions', csv=handle.name, stdout=out)
        text = out.getvalue()
        self.assertIn('2 contribution(s) need an update (1 template, 1 with e-mail addresses)', text)
        self.assertIn('Legacy PDF', text)
        self.assertIn('legacy.author@corp.org', text)
        self.assertIn(f'E-mails in the contribution: {PRIVATE}', text)
        self.assertIn('jane.contact@corp.org', text)
        self.assertNotIn('Clean\n', text)
        self.assertNotIn('clean.author@corp.org', text)
        self.assertIn('email.author@corp.org; jane.contact@corp.org; legacy.author@corp.org', text)


@override_settings(FGTIDA_REQUIRE_ADMIN_MFA=False, FGTIDA_UPLOAD_SCAN_REQUIRED=False)
class ParisOutputsTests(TestCase):
    def setUp(self):
        native_tests.NativeDatatrackerTests.setUp(self)
        from ietf.meeting.models import Meeting, Session
        from .management.commands.publish_paris_outputs import MEETING
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        override = override_settings(DOCUMENT_PATH_PATTERN=temporary.name + '/{doc.type_id}/')
        override.enable()
        self.addCleanup(override.disable)
        self.meeting = Meeting.objects.create(number=MEETING, type_id='tida', date=timezone.localdate(), days=2, time_zone='Europe/Paris')
        self.session = Session.objects.create(meeting=self.meeting, group=self.root, name='Session 1 – High-level session',
                                              type_id='session', purpose_id='regular')

    def run_command(self, apply=False):
        out = StringIO()
        call_command('publish_paris_outputs', apply=apply, stdout=out)
        return out.getvalue()

    def test_plan_then_publish_once(self):
        from ietf.doc.models import Document
        from .models import DocumentFormat, DocumentListing
        names = ['fg-tida-o-001', 'fg-tida-o-002', 'fg-tida-paris-2026-meeting-report-draft',
                 'fg-tida-paris-2026-executive-summary-draft']
        self.assertEqual(self.run_command().count('would publish'), 4)
        self.assertFalse(Document.objects.filter(name__in=names).exists())
        self.run_command(apply=True)
        documents = {doc.name: doc for doc in Document.objects.filter(name__in=names)}
        self.assertEqual(set(documents), set(names))
        for document in documents.values():
            self.assertTrue(document.presentations.filter(session=self.session).exists())
        self.assertEqual(documents['fg-tida-o-001'].uploaded_filename[-5:], '.docx')
        report = documents['fg-tida-paris-2026-meeting-report-draft']
        self.assertTrue(report.uploaded_filename.endswith('.md'))
        self.assertEqual(DocumentFormat.objects.get(document=report).kind, 'pdf')
        self.assertEqual(report.tida_attribution.public_type.name, 'Meeting report')
        listings = DocumentListing.objects.filter(document__name__in=names).order_by('reference')
        self.assertEqual([(item.reference, item.direction, item.meeting_id, item.purpose) for item in listings],
                         [('FG-TIDA-O-001', 'output', self.meeting.pk, 'For information'),
                          ('FG-TIDA-O-002', 'output', self.meeting.pk, 'For information')])
        self.assertFalse(DocumentListing.objects.filter(document=report).exists())
        self.assertEqual(self.run_command(apply=True).count('already published'), 4)
        self.assertEqual(Document.objects.filter(name__in=names).count(), 4)

    def test_materials_page_lists_the_outputs(self):
        self.run_command(apply=True)
        page = self.client.get(f'/meeting/{self.meeting.number}/materials/')
        self.assertContains(page, 'DRAFT report of the first meeting of FG-TIDA')
        self.assertContains(page, 'FG-TIDA-O-002')
        self.assertContains(page, 'Executive summary')
