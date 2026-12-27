"""Submitted text and Office files must be read in time proportional to their size."""
import io
import time
import zipfile

from django.test import SimpleTestCase

from .github_attribution import document_attribution, plain_value, proposer_credits
from .issue_packages import listed_people
from .office_safety import neutralize
from .rendering import preview_abstract, without_duplicate_title
from .source_versions import declared_version
from .submission_template import EXAMPLE_TEXT, PLACEHOLDER, problems

RELATIONSHIPS = 'http://schemas.openxmlformats.org/package/2006/relationships'
IMAGE = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/image'


class LinearTimeTests(SimpleTestCase):
    def assertFast(self, function, *args):
        started = time.process_time()
        function(*args)
        self.assertLess(time.process_time() - started, 5)

    def test_placeholder_check(self):
        for pattern in (PLACEHOLDER, EXAMPLE_TEXT):
            self.assertFast(pattern.search, 'lorem,' + ' ,' * 50000 + 'x')
            for text in ('Lorem ipsum', 'lorem,  ipsum', 'LOREM\n, ipsum'):
                self.assertTrue(pattern.search(text))
            self.assertFalse(pattern.search('loremipsum'))

    def test_repeated_characters(self):
        readers = (problems, declared_version, document_attribution, plain_value, proposer_credits,
                   lambda text: list(listed_people(text)),
                   lambda text: preview_abstract('Summary', [text]),
                   lambda text: without_duplicate_title(text, 'Title'))
        for reader in readers:
            for part in ('\n', ' ', '\t', '!', '[', '[a](', '<!--', '# ', '- a — ', '| ', '* - Version\n'):
                with self.subTest(reader=reader, part=part):
                    self.assertFast(reader, 'Version' + part * (60000 // len(part)) + 'x')

    def test_results_are_unchanged(self):
        self.assertEqual(declared_version('Title\n\n\n  **Version**: 1.2\n'), '1.2')
        self.assertEqual(declared_version('   * - Version\n     - Date\n\n   * - 0.3\n     - today\n'), '0.3')
        self.assertEqual(declared_version('| Version | Date |\n|---|---|\n\n| 0.4 | x |\n'), '0.4')
        self.assertEqual(plain_value('[Jane Doe](https://example.org) <jane@example.org>'), 'Jane Doe')
        self.assertEqual(plain_value('x' * 80 + '@example.org John')[-4:], 'John')
        self.assertEqual(proposer_credits('Jane Doe  (Example Institute)'), proposer_credits('Jane Doe (Example Institute)'))
        self.assertEqual(list(listed_people('- Jane Doe — Example Institute: lead\n- no affiliation: x\nJane — y: z')),
                         [('Jane Doe', 'Example Institute')])
        self.assertEqual(document_attribution('<!-- Author: Hidden Person -->\nAuthor: Jane Doe\n<!-- open')['authors'], ['Jane Doe'])


class OfficeLinkTests(SimpleTestCase):
    def cleaned(self, relationships):
        source = io.BytesIO()
        with zipfile.ZipFile(source, 'w') as archive:
            archive.writestr('[Content_Types].xml', '<Types/>')
            archive.writestr('word/_rels/document.xml.rels', relationships)
        data, findings = neutralize(source.getvalue(), 'file.docx')
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return archive.read('word/_rels/document.xml.rels'), findings

    def test_external_links_are_disabled_in_every_valid_notation(self):
        link = f'Type="{IMAGE}" Target="file://elsewhere/x.png" TargetMode="External"'
        plain = f'<Relationships xmlns="{RELATIONSHIPS}"><Relationship Id="r1" {link}/></Relationships>'
        notations = (
            plain,
            plain.replace('Id="r1"', 'Id="r1" note="/>"'),
            plain.replace('Id="r1"', '''Id="Target='x'"'''),
            plain.replace('/></', '></Relationship></'),
            plain.replace('<Rel', '<p:Rel').replace('</Rel', '</p:Rel').replace('xmlns=', 'xmlns:p='),
            ('<?xml version="1.0" encoding="utf-16"?>' + plain).encode('utf-16'),
        )
        for relationships in notations:
            with self.subTest(relationships=relationships):
                result, findings = self.cleaned(relationships)
                self.assertEqual(len(findings), 1)
                self.assertNotIn(b'elsewhere', result)
                self.assertIn(b'about:blank', result)

    def test_internal_links_are_kept_byte_for_byte(self):
        plain = f'<Relationships xmlns="{RELATIONSHIPS}"><Relationship Id="r1" Type="{IMAGE}" Target="media/x.png"/></Relationships>'
        for relationships in (plain.encode(), ('<?xml version="1.0" encoding="utf-16"?>' + plain).encode('utf-16')):
            self.assertEqual(self.cleaned(relationships), (relationships, []))

    def test_damaged_files_are_read_quickly(self):
        for part in ('<Relationship ', '<Relationship>', '<Relationship a="', 'a="', '<Relationship a = '):
            started = time.process_time()
            self.cleaned(part * (300000 // len(part)))
            self.assertLess(time.process_time() - started, 5)
