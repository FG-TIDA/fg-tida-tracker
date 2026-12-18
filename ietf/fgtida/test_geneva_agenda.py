from datetime import date, datetime
from importlib import import_module
from io import StringIO
from zoneinfo import ZoneInfo
from django.apps import apps
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.urls import reverse
from ietf.group.models import Group
from ietf.meeting.models import Meeting, Room, SchedTimeSessAssignment, Session
from . import tests as native_tests
from .models import WorkingGroupConfiguration
from .templatetags.fgtida import group_label, room_label


@override_settings(FGTIDA_REQUIRE_ADMIN_MFA=False, FGTIDA_MAIL_ENABLED=False)
class GenevaAgendaTests(TestCase):
    setUp = native_tests.NativeDatatrackerTests.setUp

    def test_room_badges(self):
        for name, badge in [('ROOM XI', 'XI'), ('Room Popov', 'Popov'), ('Room K1', 'K1'), ('Room K2', 'K2'),
                            ('Room H1', 'H1'), ('Room H2', 'H2')]:
            self.assertIn(f'<span class="fgtida-room-badge">{badge}</span>', room_label(Room(name=name)))
        self.assertNotIn('fgtida-room-badge', room_label(Room(name='TBC')))

    def test_preview_writes_nothing_and_apply_is_repeatable(self):
        call_command('update_geneva_agenda', stdout=StringIO())
        self.assertFalse(Meeting.objects.filter(date=date(2027, 1, 26)).exists())
        for _ in range(2):
            call_command('update_geneva_agenda', apply=True, stdout=StringIO())
        meeting = Meeting.objects.get(number='tida-2027-01-26-second-focus-group-meeting')
        self.assertEqual((meeting.time_zone, meeting.days), ('Europe/Zurich', 2))
        entries = SchedTimeSessAssignment.objects.filter(schedule=meeting.schedule)
        self.assertEqual(entries.count(), 39)
        self.assertEqual(Session.objects.filter(meeting=meeting).count(), 39)
        opening = entries.get(session__name='Opening plenary').timeslot
        self.assertEqual(opening.time, datetime(2027, 1, 26, 9, tzinfo=ZoneInfo('Europe/Zurich')))
        self.assertEqual(opening.location.name, 'Room Popov')
        parallel = entries.filter(timeslot__time=datetime(2027, 1, 26, 11, tzinfo=ZoneInfo('Europe/Zurich')))
        self.assertEqual(sorted(parallel.values_list('timeslot__location__name', flat=True)),
                         ['Room H1', 'Room H2', 'Room K1', 'Room K2', 'Room Popov'])
        wg0 = parallel.get(timeslot__location__name='Room Popov').session
        self.assertEqual(wg0.name, 'WG0 (UCTO) (1/6) Use-case register: new use cases')
        response = self.client.get(reverse('fgtida:meeting', args=[meeting.number]))
        for badge in ['Popov', 'H1', 'H2', 'K1', 'K2']:
            self.assertContains(response, f'<span class="fgtida-room-badge">{badge}</span>')
        self.assertNotContains(response, 'UCT0')
        # Parallel rooms follow the time plan's column order: Popov, H1, H2, K1, K2.
        page = response.content.decode()
        order = [page.index(text) for text in ['Use-case register', 'D1 problem statement', 'WG4 proposal (1/2)',
                                               'WG7 (1/3)', 'WG5 (1/3)']]
        self.assertEqual(order, sorted(order))


@override_settings(FGTIDA_REQUIRE_ADMIN_MFA=False)
class Wg0RenameTests(TestCase):
    setUp = native_tests.NativeDatatrackerTests.setUp

    def test_wg0_renamed_keeping_acronym_and_repositories(self):
        group, _ = Group.objects.get_or_create(acronym='tidawg0', defaults={
            'parent': self.root, 'type_id': 'wg', 'state_id': 'active'})
        Group.objects.filter(pk=group.pk).update(name='Use Cases, Taxonomy, and Terminology',
            description='FG-TIDA WG0: Use Cases, Taxonomy, and Terminology. Charter decisions remain with FG-TIDA editors.')
        WorkingGroupConfiguration.objects.update_or_create(group=group, defaults={'number': 0, 'topic_acronym': 'uct'})
        meeting = Meeting.objects.create(number='ucto-test', type_id='tida', date=date(2026, 11, 30), days=2)
        session = Session.objects.create(meeting=meeting, group=group, purpose_id='regular', type_id='session',
            name='Session 7 – WG0: Use Cases, Taxonomy, and Terminology (UCT)',
            agenda_note='Document: [FG-TIDA WG0 (UCT) charter, v0.9](https://example.org/)')
        migration = import_module('ietf.fgtida.migrations.0062_rename_wg0_ucto')
        for _ in range(2):
            migration.rename_wg0(apps, connection.schema_editor())
        group = Group.objects.get(pk=group.pk)
        self.assertEqual(group.acronym, 'tidawg0')
        self.assertEqual(group_label(group), 'WG0: Use Cases, Terminology, Taxonomy and Ontology (UCTO)')
        self.assertIn('Ontology', group.description)
        session.refresh_from_db()
        self.assertEqual(session.name, 'Session 7 – WG0: Use Cases, Terminology, Taxonomy and Ontology (UCTO)')
        self.assertIn('WG0 (UCT) charter', session.agenda_note)  # document titles are not rewritten
