"""Personal e-mail addresses: hidden in metadata and downloads; mailing lists stay visible."""
import io
import zipfile

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings

from ietf.doc.models import Document
from ietf.group.models import Group

from . import core
from . import tests as native_tests
from .email_masking import PublicAddresses, mask, without_addresses
from .email_redaction import redact_file, redact_text
from .models import DocumentAttribution, DocumentListing

ALLOWED = PublicAddresses({'tsbfgtida@itu.int', 'tida-wg1@example.org'}, {'lists.itu.int'})


def office(document_xml, rels=''):
    data = io.BytesIO()
    with zipfile.ZipFile(data, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('[Content_Types].xml', '<Types/>')
        archive.writestr('word/document.xml', document_xml)
        archive.writestr('word/_rels/document.xml.rels', rels or '<Relationships/>')
        archive.writestr('word/media/image1.png', b'\x89PNG binary @ not text')
    return data.getvalue()


class RedactionTests(SimpleTestCase):
    def test_text_hides_people_and_keeps_secretariat_and_mailing_lists(self):
        text, count = redact_text('Write to jane.doe@operator.example, fgtida@lists.itu.int, tida-wg1@example.org '
                                  'or tsbfgtida@itu.int.', ALLOWED)
        self.assertEqual(count, 1)
        self.assertEqual(text, 'Write to (e-mail hidden), fgtida@lists.itu.int, tida-wg1@example.org or tsbfgtida@itu.int.')

    def test_word_text_and_mailto_links_are_hidden(self):
        data = office('<w:document><w:t>Contact: jane.doe@operator.example</w:t></w:document>',
                      '<Relationships><Relationship Id="rId1" TargetMode="External" Target="mailto:jane.doe@operator.example?subject=LS"/>'
                      '<Relationship Id="rId2" TargetMode="External" Target="mailto:tsbfgtida@itu.int"/></Relationships>')
        cleaned, count = redact_file(data, 'statement.docx', ALLOWED)
        self.assertEqual(count, 2)
        with zipfile.ZipFile(io.BytesIO(cleaned)) as archive:
            self.assertIn('(e-mail hidden)', archive.read('word/document.xml').decode())
            rels = archive.read('word/_rels/document.xml.rels').decode()
            self.assertEqual(archive.read('word/media/image1.png'), b'\x89PNG binary @ not text')
            self.assertEqual(archive.getinfo('word/document.xml').compress_type, zipfile.ZIP_DEFLATED)
        self.assertNotIn('operator.example', rels)
        self.assertIn('Target="about:blank"', rels)
        self.assertIn('mailto:tsbfgtida@itu.int', rels)

    def test_packages_include_word_files_inside_zip(self):
        package = io.BytesIO()
        with zipfile.ZipFile(package, 'w') as archive:
            archive.writestr('index.rst', 'Author: Jane <jane.doe@operator.example>\n')
            archive.writestr('annex/letter.docx', office('<w:t>jane.doe@operator.example</w:t>'))
        cleaned, count = redact_file(package.getvalue(), 'source.zip', ALLOWED)
        self.assertEqual(count, 2)
        with zipfile.ZipFile(io.BytesIO(cleaned)) as archive:
            self.assertEqual(archive.read('index.rst').decode(), 'Author: Jane <(e-mail hidden)>\n')
            with zipfile.ZipFile(io.BytesIO(archive.read('annex/letter.docx'))) as inner:
                self.assertNotIn(b'operator.example', inner.read('word/document.xml'))

    def test_files_without_personal_addresses_are_unchanged(self):
        data = office('<w:t>Secretariat: tsbfgtida@itu.int</w:t>')
        self.assertEqual(redact_file(data, 'letter.docx', ALLOWED), (data, 0))
        pdf = b'%PDF-1.4 jane.doe@operator.example'
        self.assertEqual(redact_file(pdf, 'letter.pdf', ALLOWED), (pdf, 0))

    def test_names_are_kept_without_addresses(self):
        with override_settings(FGTIDA_PUBLIC_EMAIL_DOMAINS=['lists.itu.int']):
            self.assertEqual(without_addresses('Jane Doe <jane.doe@operator.example>'), 'Jane Doe')
            self.assertEqual(without_addresses('Jane Doe, E-mail: jane.doe@operator.example'), 'Jane Doe')
            self.assertEqual(without_addresses('jane.doe@operator.example'), '')


@override_settings(FGTIDA_REQUIRE_ADMIN_MFA=False)
class EmailPrivacyTests(TestCase):
    def setUp(self):
        native_tests.NativeDatatrackerTests.setUp(self)

    def test_mailing_lists_are_shown_to_the_public(self):
        group = Group.objects.get(acronym='tidawg1')
        group.list_email = 'tida-wg1@groups.example.org'
        group.save()
        self.client.logout()
        page = self.client.get(f'/group/{group.acronym}/about/')
        self.assertContains(page, 'tida-wg1@groups.example.org')
        self.assertEqual(mask('fgtida@lists.itu.int and jane.doe@operator.example'),
                         'fgtida@lists.itu.int and (e-mail hidden)')

    def test_document_metadata_shows_names_without_addresses(self):
        document = Document(name='contact-metadata', title='Contact metadata', group=self.root, type_id='tida')
        core.save_document(document, core.actor_for(self.user), 'Initial content',
                           data=b'Author: Jane Doe <jane.doe@operator.example>\n\nContent.', filename='note.md')
        DocumentAttribution.objects.update_or_create(document=document, defaults={
            'authors': 'Jane Doe <jane.doe@operator.example>', 'contacts': 'Jane Doe',
            'contact_emails': 'jane.doe@operator.example', 'affiliations': 'Operator (jane.doe@operator.example)'})
        self.client.logout()
        page = self.client.get(f'/doc/{document.name}/')
        self.assertNotContains(page, 'Submission contact')
        self.assertNotContains(page, 'operator.example')
        self.assertContains(page, '<th scope="row">Author(s)</th><td>Jane Doe</td>')
        self.assertContains(page, '<th scope="row">Affiliation(s)</th><td>Operator</td>')

    def test_liaison_contacts_show_names_only(self):
        document = Document.objects.create(name='ls-contacts', title='LS with contacts', type_id='tida', group=self.root)
        listing = DocumentListing.objects.create(document=document, direction='input', source='Example body')
        DocumentAttribution.objects.create(document=document, contacts='Jane Doe, E-mail: jane.doe@operator.example\nfgtida@lists.itu.int')
        self.client.logout()
        page = self.client.get(f'/liaison/{listing.pk}/')
        self.assertContains(page, 'Jane Doe, fgtida@lists.itu.int')
        self.assertNotContains(page, 'operator.example')
        self.assertNotContains(page, '(e-mail hidden)')

    def test_downloads_hide_addresses_except_for_staff(self):
        document = Document(name='download-addresses', title='Download addresses', group=self.root, type_id='tida')
        core.save_document(document, core.actor_for(self.user), 'Initial content',
                           data=b'Contact jane.doe@operator.example or tsbfgtida@itu.int.', filename='note.md')
        url = f'/doc/{document.name}/download/0.0/'
        staff = b''.join(self.client.get(url).streaming_content)
        self.assertIn(b'jane.doe@operator.example', staff)
        member = get_user_model().objects.create_user('member', password='test-password')
        for login in (member, None):
            self.client.logout()
            if login:
                self.client.force_login(login)
            data = b''.join(self.client.get(url).streaming_content)
            self.assertNotIn(b'operator.example', data)
            self.assertIn(b'(e-mail hidden)', data)
            self.assertIn(b'tsbfgtida@itu.int', data)
            text = self.client.get(f'/doc/{document.name}/text/0.0/')
            self.assertNotContains(text, 'operator.example')
