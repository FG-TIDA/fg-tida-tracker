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
        self.assertIn('do not follow the template (paste into an e-mail):\nlegacy.author@corp.org\n', text)
        self.assertIn('contain e-mail addresses (paste into an e-mail):\nemail.author@corp.org; jane.contact@corp.org\n', text)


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

    def test_co_chairs_are_the_authors_and_versions_follow_the_files(self):
        from ietf.doc.models import Document
        from .versioning import public_version
        self.run_command(apply=True)
        for name, version in [('fg-tida-paris-2026-meeting-report-draft', '0.15'),
                              ('fg-tida-paris-2026-executive-summary-draft', '0.7')]:
            document = Document.objects.get(name=name)
            self.assertEqual(public_version(document), version)
            self.assertEqual(document.tida_attribution.authors, 'Debora Comparin\nAmir Banifatemi')
            self.assertEqual(document.tida_attribution.affiliations, 'Thales\nCognizant')
        # Documents published before this rule get their authors corrected on the next run.
        attribution = Document.objects.get(name='fg-tida-o-001').tida_attribution
        attribution.authors = 'FG-TIDA'
        attribution.save()
        self.assertIn('authors set to the Co-Chairs', self.run_command(apply=True))
        attribution.refresh_from_db()
        self.assertEqual(attribution.authors, 'Debora Comparin\nAmir Banifatemi')

    def test_github_synced_copies_are_hidden_and_no_longer_synchronized(self):
        from ietf.doc.models import Document
        from ietf.meeting.models import SessionPresentation
        from .models import GitHubAccount, GitHubRepository, GitHubSource
        repository = GitHubRepository.objects.create(account=GitHubAccount.objects.create(organization='FG-TIDA'),
                                                     name='meetings', group=self.root, mode='files')
        copy = Document.objects.create(name='fg-tida-fg-tidameetings-report-pdf', title='FG-TIDA-Paris-1st-meeting-report-draft-v0.15',
                                       type_id='slides', group=self.root)
        SessionPresentation.objects.create(session=self.session, document=copy)
        report = GitHubSource.objects.create(repository=repository, document=copy,
            source_key='file:2026-11-30-first-focus-group-meeting/FG-TIDA-Paris-1st-meeting-report-draft-v0.15.pdf')
        other = GitHubSource.objects.create(repository=repository, source_key='file:2026-11-30-first-focus-group-meeting/agenda.html')
        self.assertIn('1 GitHub-synced copy hidden', self.run_command(apply=True))
        report.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual((report.sync_mode, other.sync_mode), ('excluded', 'automatic'))
        self.assertTrue(copy.tags.filter(slug='tida-uncatalogued').exists())
        self.assertNotIn('fg-tida-fg-tidameetings-report-pdf', self.client.get(f'/meeting/{self.meeting.number}/materials/').content.decode())
        self.assertNotIn('copy hidden', self.run_command(apply=True))

    def test_a_failing_pdf_check_still_publishes_the_markdown_and_retries_the_pdf(self):
        from unittest.mock import patch
        from django.core.management.base import CommandError
        from ietf.doc.models import Document
        from .models import DocumentFormat
        with patch('ietf.fgtida.management.commands.publish_paris_outputs.check_pdf',
                   side_effect=ValidationError('The file exceeds processing/archive limits.')):
            with self.assertRaises(CommandError) as caught:
                self.run_command(apply=True)
        self.assertIn('FG-TIDA-Paris-1st-meeting-report-draft-v0.15.pdf', str(caught.exception))
        names = ['fg-tida-o-001', 'fg-tida-o-002', 'fg-tida-paris-2026-meeting-report-draft',
                 'fg-tida-paris-2026-executive-summary-draft']
        self.assertEqual(Document.objects.filter(name__in=names).count(), 4)
        report = Document.objects.get(name='fg-tida-paris-2026-meeting-report-draft')
        self.assertFalse(DocumentFormat.objects.filter(document=report).exists())
        self.assertEqual(report.tida_attribution.authors, 'Debora Comparin\nAmir Banifatemi')
        self.assertIn('PDF added', self.run_command(apply=True))
        self.assertTrue(DocumentFormat.objects.filter(document=report, kind='pdf').exists())


    def test_bundled_files_match_their_checksums(self):
        # Fails in a fresh checkout if Git changes the bytes (for example the
        # line endings of the Markdown files): see .gitattributes.
        from .management.commands.publish_paris_outputs import OUTPUTS, read
        for item in OUTPUTS:
            read(item['file'], item['sha256'])
            if item.get('pdf'):
                read(item['pdf'], item['pdf_sha256'])

    def test_a_file_with_a_wrong_checksum_does_not_block_the_others(self):
        from unittest.mock import patch
        from django.core.management.base import CommandError
        from ietf.doc.models import Document
        from .management.commands import publish_paris_outputs as command
        outputs = [dict(item) for item in command.OUTPUTS]
        outputs[2]['sha256'] = '0' * 64  # the report
        with patch.object(command, 'OUTPUTS', outputs), self.assertRaises(CommandError):
            self.run_command(apply=True)
        published = set(Document.objects.filter(name__in=[item['name'] for item in outputs]).values_list('name', flat=True))
        self.assertEqual(published, {'fg-tida-o-001', 'fg-tida-o-002', 'fg-tida-paris-2026-executive-summary-draft'})

    def test_materials_page_lists_the_outputs(self):
        self.run_command(apply=True)
        page = self.client.get(f'/meeting/{self.meeting.number}/materials/')
        self.assertContains(page, 'DRAFT report of the first meeting of FG-TIDA')
        self.assertContains(page, 'FG-TIDA-O-002')
        self.assertContains(page, 'Executive summary')


CONTRIBUTION_150 = '''Multi-Hop Delegation
====================

Abstract
--------

Multi-hop cases.

History
-------

Version: 0.0

Authors
-------

Xinghua Zhao

Keywords
--------

delegation conformance

Foreword
--------

Contributor input not adopted.

Proposal
--------

Adopt cases.
'''


def template_layout(affiliation='Example Corp', focus_group='TIDA'):
    """Front matter in the template's own layout: list-tables for History and Authors."""
    return f'''Agent delegation evidence
=========================

Abstract
--------

This contribution proposes requirements for verifying multi-hop delegation chains between AI agents, defining the
evidence that each hop narrows authority, how revocation propagates, and test cases covering cycles and unknown parents.

History
-------

.. list-table::
    :header-rows: 1
    :widths: 10 26 18 14 32

    * - Version
      - Document
      - Approval
      - Focus Group
      - Working Group
    * - 0.0
      - Agent delegation evidence
      -
      - {focus_group}
      - Incubation

Authors
-------

.. list-table::
    :header-rows: 1
    :widths: 30 40 30

    * - Name
      - Affiliation
      - Contact
    * - Jane Roe
      - {affiliation}
      -

Keywords
--------

delegation, agents

Foreword
--------

The Focus Group on Trust and Identity for humans and agentic AI (FG-TIDA) addresses trust management and
interoperable digital identity infrastructure for humans and for agentic AI.

Requirements
------------

Each hop must narrow the delegated authority.
'''


class StrictTemplateTests(SimpleTestCase):
    def test_contribution_150_passed_the_lenient_rules_and_fails_the_strict_ones(self):
        from .submission_template import problems, strict_problems
        self.assertEqual(problems(CONTRIBUTION_150), [])
        issues = '\n'.join(strict_problems(CONTRIBUTION_150))
        self.assertIn('Abstract of at least 30 words', issues)
        self.assertIn('Document, Focus Group, Working Group missing', issues)
        self.assertIn('affiliation', issues)
        self.assertIn('standard Foreword', issues)

    def test_the_template_layout_passes_directly_and_after_word_conversion(self):
        from .source_packages import convert_word
        from .submission_template import check_archive, strict_problems
        self.assertEqual(strict_problems(template_layout()), [])
        word = subprocess.run(['pandoc', '-f', 'rst', '-t', 'docx'], input=template_layout().encode(),
                              capture_output=True, check=True).stdout
        archive, manifest = convert_word(word)
        check_archive(archive, manifest, word=True, strict=True)
        self.assertTrue(manifest['template_validation']['profile'].endswith('-strict'))

    def test_missing_affiliation_and_wrong_focus_group_are_reported(self):
        from .submission_template import strict_problems
        self.assertTrue(any('affiliation of every author' in issue for issue in strict_problems(template_layout(affiliation=''))))
        self.assertTrue(any('Focus Group is TIDA' in issue for issue in strict_problems(template_layout(focus_group='Other'))))

    def test_contribution_report_uses_the_strict_rules(self):
        from .management.commands.report_fgtida_contributions import template_issue
        from .models import Contribution
        archive = pack({'index.rst': CONTRIBUTION_150.encode()})
        item = Contribution(title='Multi-Hop Delegation', filename='c.zip', content=archive, source_archive=archive,
                            source_manifest={'entry_document': 'index.rst', 'method': 'rst'})
        self.assertIn('Abstract of at least 30 words', template_issue(item))


class FieldReadingTests(SimpleTestCase):
    def test_fields_on_one_wrapped_line_as_after_word_conversion(self):
        from .submission_template import author_problem, fields
        body = 'Author: Example Expert Affiliation: Example\nInstitute Contact: expert@example.test'
        self.assertEqual(fields(body)['affiliation'], ['Example Institute'])
        self.assertIsNone(author_problem(body))
        self.assertIsNotNone(author_problem('Author: Example Expert Contact: GitHub @expert'))
