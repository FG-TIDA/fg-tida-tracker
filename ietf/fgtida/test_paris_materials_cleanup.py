from datetime import date
from importlib import import_module

from django.apps import apps
from django.db import connection
from django.test import TestCase, override_settings

from ietf.doc.models import Document
from ietf.meeting.models import Meeting, Session, SessionPresentation
from . import tests as native_tests
from .models import DocumentAttribution

cleanup = import_module('ietf.fgtida.migrations.0059_paris_materials_cleanup')
hide = import_module('ietf.fgtida.migrations.0060_hide_detached_paris_duplicates')


@override_settings(FGTIDA_REQUIRE_ADMIN_MFA=False, FGTIDA_UPLOAD_SCAN_REQUIRED=False)
class ParisMaterialsCleanupTests(TestCase):
    setUp = native_tests.NativeDatatrackerTests.setUp

    def run_cleanup(self):
        cleanup.tidy_materials(apps, connection.schema_editor())

    def session(self, meeting, name):
        return Session.objects.create(meeting=meeting, group=self.root, name=name, type_id='session',
                                      purpose_id='regular', on_agenda=True)

    def material(self, session, name, title):
        document = Document.objects.create(name=name, title=title, group=self.root, type_id='slides', rev='00')
        SessionPresentation.objects.create(session=session, document=document)
        return document

    def test_titles_sessions_duplicates_and_authors(self):
        meeting = Meeting.objects.create(number=cleanup.MEETING, type_id='tida', date=date(2026, 11, 30), days=2)
        part_1 = self.session(meeting, 'Session 6 – WG2: Identity, Behaviour and Enforcement for AI Agents (IBEA) – part 1')
        part_2 = self.session(meeting, 'Session 6 – WG2: Identity, Behaviour and Enforcement for AI Agents (IBEA) – part 2')
        poa = self.material(part_1, 'paris-session6vanfrankvan01', 'Power of Attorney')
        mlda = self.material(part_1, 'session6paris30', 'Multi-Level Delegated Authorization (MLDA) · FG-TIDA Contribution 69')
        self.material(part_1, 'session6paris', 'Multi-Level Delegated Authorization (MLDA) · FG-TIDA Contribution 69')
        numbered = self.material(part_1, 'session6-4parismeeting', '6.4 Edited by an administrator')
        unrelated = self.material(part_1, 'another-material', 'Unrelated')
        other_meeting = Meeting.objects.create(number='geneva-test', type_id='tida', date=date(2027, 1, 26), days=2)
        elsewhere = self.material(self.session(other_meeting, 'Session 1'), 'session2', 'Kept as it is')

        self.run_cleanup()

        poa.refresh_from_db()
        mlda.refresh_from_db()
        numbered.refresh_from_db()
        elsewhere.refresh_from_db()
        self.assertEqual(poa.title, '6.5 Power of Attorney')
        self.assertEqual(mlda.title, '6.10 Multi-Level Delegated Authorization (MLDA)')
        self.assertEqual(numbered.title, '6.4 Edited by an administrator')
        self.assertEqual(elsewhere.title, 'Kept as it is')
        self.assertEqual(list(SessionPresentation.objects.filter(document=mlda).values_list('session', flat=True)), [part_2.pk])
        self.assertFalse(SessionPresentation.objects.filter(document__name='session6paris').exists())
        self.assertTrue(Document.objects.filter(name='session6paris').exists())
        self.assertTrue(SessionPresentation.objects.filter(document=unrelated, session=part_1).exists())
        attribution = DocumentAttribution.objects.get(document=mlda)
        self.assertEqual(attribution.authors.splitlines(), ['Cheng-Kang Chu', 'Tieyan Li', 'Liangliang Zhang', 'Ye Tao', 'Ying Wang'])
        self.assertEqual(attribution.credit_provenance['authors'], {'mode': 'manual'})
        page = self.client.get(f'/doc/{mlda.name}/')
        self.assertContains(page, 'Cheng-Kang Chu')

        self.run_cleanup()  # Running twice changes nothing.
        poa.refresh_from_db()
        self.assertEqual(poa.title, '6.5 Power of Attorney')
        self.assertEqual(SessionPresentation.objects.filter(document=mlda).count(), 1)

    def test_detached_duplicates_do_not_fail_the_startup_check(self):
        """A detached agenda copy loses its meeting and so its file path; it must leave the catalogue."""
        from pathlib import Path
        from . import core
        meeting = Meeting.objects.create(number=cleanup.MEETING, type_id='tida', date=date(2026, 11, 30), days=2)
        part_1 = self.session(meeting, 'Session 6 – WG2: Identity, Behaviour and Enforcement for AI Agents (IBEA) – part 1')
        duplicate = self.material(part_1, 'session6paris', 'MLDA copy')
        kept = self.material(part_1, 'session6paris30', 'MLDA')
        Document.objects.filter(pk=duplicate.pk).update(type_id='agenda', uploaded_filename='session6paris-00.pptx')
        Document.objects.filter(pk=kept.pk).update(uploaded_filename='session6paris30-00.pptx')
        for document in Document.objects.filter(pk__in=[duplicate.pk, kept.pk]):
            path = Path(document.get_file_name())
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'slides')

        self.run_cleanup()
        hide.hide_duplicates(apps, connection.schema_editor())

        # The same rule as check_fgtida_publication.
        missing = [doc.name for doc in core.documents().exclude(uploaded_filename='') if not Path(doc.get_file_name()).is_file()]
        self.assertEqual(missing, [])
        self.assertTrue(Document.objects.filter(name='session6paris', tags__slug='tida-uncatalogued').exists())
        self.assertFalse(Document.objects.filter(name='session6paris30', tags__slug='tida-uncatalogued').exists())

    def test_relinked_duplicate_is_left_public(self):
        meeting = Meeting.objects.create(number=cleanup.MEETING, type_id='tida', date=date(2026, 11, 30), days=2)
        self.material(self.session(meeting, 'Session 3 – Structure and leadership'), 'session3', 'Restored by an editor')
        hide.hide_duplicates(apps, connection.schema_editor())
        self.assertFalse(Document.objects.filter(name='session3', tags__slug='tida-uncatalogued').exists())

    def test_other_databases_are_untouched(self):
        self.run_cleanup()
        self.assertFalse(Meeting.objects.filter(number=cleanup.MEETING).exists())
