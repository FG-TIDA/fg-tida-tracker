from datetime import date, datetime, timedelta, timezone as utc
from importlib import import_module
from django.apps import apps
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from ietf.group.models import Group, Role
from ietf.meeting.models import Meeting, MeetingCategory, Session
from . import core, test_wg_management, wg_meetings
from . import tests as native_tests
from .meeting_submissions import open_meetings


@override_settings(FGTIDA_REQUIRE_ADMIN_MFA=False, FGTIDA_MAIL_ENABLED=False)
class WorkingGroupMeetingTests(TestCase):
    setUp_native = native_tests.NativeDatatrackerTests.setUp
    make_user = test_wg_management.WorkingGroupManagementTests.make_user

    def setUp(self):
        self.setUp_native()
        self.wg1, self.wg2 = (Group.objects.get(acronym=name) for name in ('tidawg1', 'tidawg2'))
        self.chair = self.make_user('wg1-chair')
        self.add_role(self.chair, 'chair')
        self.client.logout()
        self.client.force_login(self.chair)
        self.url = reverse('fgtida:group-manage', args=['tidawg1'])
        self.day = timezone.localdate() + timedelta(days=20)

    def add_role(self, user, name):
        person = core.actor_for(user)
        Role.objects.create(group=self.wg1, person=person, email=person.email(), name_id=name)

    def add(self, **values):
        return self.client.post(self.url, {'action': 'add_meeting', 'title': 'Attestation call', 'date': self.day.isoformat(),
                                           'start': '16:00', 'end': '17:00', 'joining': 'On ITU MyMeetings.', 'time_zone': 'Europe/Zurich', **values}, follow=True)

    def test_chair_adds_a_meeting_to_the_group_pages_only(self):
        self.assertContains(self.add(), 'added to the Meetings page')
        meeting = Meeting.objects.get(title='Attestation call')
        self.assertEqual((meeting.date, meeting.city, meeting.category.name), (self.day, 'Virtual', core.GROUP_MEETING))
        self.client.logout()
        for name in ('group-meetings', 'group'):
            page = self.client.get(reverse('fgtida:' + name, args=['tidawg1']))
            self.assertContains(page, 'Attestation call')
            self.assertContains(page, '16:00–17:00 CE')
        self.assertContains(self.client.get(reverse('fgtida:group-meetings', args=['tidawg1'])), 'On ITU MyMeetings.')
        self.assertNotContains(self.client.get(reverse('fgtida:group-meetings', args=['tidawg2'])), 'Attestation call')
        self.assertContains(self.client.get(reverse('fgtida:meetings')), 'Attestation call')
        self.assertContains(self.client.get(reverse('fgtida:meeting', args=[meeting.number])), 'On ITU MyMeetings.')
        calendar = self.client.get(reverse('fgtida:group-calendar', args=['tidawg1'])).content.decode()
        self.assertIn('SUMMARY:Attestation call', calendar)

    def test_focus_group_meeting_and_submissions_are_unaffected(self):
        before, opened = core.current_meeting(), list(open_meetings())
        self.add(date=timezone.localdate().isoformat())
        self.assertTrue(Meeting.objects.filter(title='Attestation call').exists())
        self.assertEqual(core.current_meeting(), before)
        self.assertEqual(list(open_meetings()), opened)

    def test_on_site_meeting_in_another_time_zone(self):
        self.add(location='Seoul, Republic of Korea and online', time_zone='Asia/Seoul')
        for name in ('group-meetings', 'group'):
            page = self.client.get(reverse('fgtida:' + name, args=['tidawg1']))
            self.assertContains(page, 'Seoul, Republic of Korea and online')
            self.assertContains(page, '16:00–17:00 KST')
        self.assertEqual(Meeting.objects.get(title='Attestation call').timeslot_set.get().time.astimezone(utc.utc).hour, 7)

    def test_group_page_lists_focus_group_meetings_it_takes_part_in(self):
        plenary = Meeting.objects.create(number='plenary-y', title='Plenary in Geneva', type_id='tida', date=self.day, days=2, city='Geneva')
        Session.objects.create(meeting=plenary, group=self.wg1, purpose_id='regular', type_id='session')
        self.assertContains(self.client.get(reverse('fgtida:group', args=['tidawg1'])), 'Plenary in Geneva')
        self.assertNotContains(self.client.get(self.url), 'Plenary in Geneva')

    def test_past_meeting_without_times(self):
        self.add(date=(timezone.localdate() - timedelta(days=5)).isoformat(), start='', end='')
        page = self.client.get(reverse('fgtida:group-past', args=['tidawg1']))
        self.assertContains(page, 'Attestation call')
        self.assertNotContains(self.client.get(reverse('fgtida:group-meetings', args=['tidawg1'])), 'Attestation call')

    def test_invalid_values_are_rejected(self):
        for values in ({'date': 'x'}, {'date': '1990-01-01'}, {'end': ''}, {'end': '15:00'}, {'time_zone': 'Nowhere'}):
            self.add(**values)
            self.assertFalse(Meeting.objects.filter(title='Attestation call').exists(), values)

    def test_two_meetings_on_one_day_and_cancelling(self):
        self.add()
        self.add(title='Second call')
        first, second = (Meeting.objects.get(title=title) for title in ('Attestation call', 'Second call'))
        self.assertNotEqual(first.number, second.number)
        self.client.post(self.url, {'action': 'cancel_meeting', 'meeting': first.pk})
        self.assertEqual(wg_meetings.upcoming(self.wg1, own=True), [second])
        self.assertNotIn(first, wg_meetings.upcoming(self.wg1))
        self.assertContains(self.client.get(reverse('fgtida:group-meetings', args=['tidawg1'])), 'Cancelled')

    def test_only_own_meetings_can_be_cancelled(self):
        other = wg_meetings.create(self.wg2, self.chair, {'date': self.day, 'title': 'WG2 call'})
        plenary = Meeting.objects.create(number='plenary-x', type_id='tida', date=self.day, days=1)
        Session.objects.create(meeting=plenary, group=self.wg1, purpose_id='regular', type_id='session')
        for meeting in (other, plenary):
            response = self.client.post(self.url, {'action': 'cancel_meeting', 'meeting': meeting.pk})
            self.assertEqual(response.status_code, 404)
        self.assertEqual(Session.objects.with_current_status().get(meeting=other).current_status, 'sched')

    def test_editors_cannot_add_meetings(self):
        editor = self.make_user('wg1-editor')
        self.add_role(editor, 'editor')
        self.client.force_login(editor)
        page = self.client.get(self.url)
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, 'Add meeting')
        self.assertEqual(self.add().status_code, 404)
        self.assertFalse(Meeting.objects.filter(title='Attestation call').exists())

    def test_mailing_list_link(self):
        page = self.client.get(reverse('fgtida:group', args=['tidawg1']))
        self.assertContains(page, 'https://www.itu.int/en/ITU-T/focusgroups/tida/Pages/reg.aspx')

    def test_wg2_records(self):
        numbers = ['tidawg2-2026-12-15', 'tidawg2-2027-01-12']
        Meeting.objects.filter(number__in=numbers).delete()
        add_meetings = import_module('ietf.fgtida.migrations.0065_wg2_meetings').add_meetings
        for _ in range(2):
            add_meetings(apps, None)
        self.assertEqual(Meeting.objects.filter(number__in=numbers).count(), 2)
        held, following = (Meeting.objects.get(number=number) for number in numbers)
        for meeting, day in ((held, date(2026, 12, 15)), (following, date(2027, 1, 12))):
            slot = meeting.timeslot_set.get()
            self.assertEqual((meeting.date, slot.duration), (day, timedelta(hours=1)))
            self.assertEqual(slot.time, datetime(day.year, day.month, day.day, 15, tzinfo=utc.utc))
        pages = ''.join(self.client.get(reverse('fgtida:' + name, args=['tidawg2'])).content.decode()
                        for name in ('group-meetings', 'group-past'))
        self.assertIn('https://www.itu.int/myworkspace/E-meetings?q=FG-TIDA%20WG2', pages)
        self.assertIn('Joining details', pages)
        self.assertIn('https://github.com/fg-tida-wg2/wg2-ibea-charter/tree/main/deliverables', pages)
        self.assertIn('Tuesday 19 January, 23:59 UTC', pages)
        self.assertTrue(MeetingCategory.objects.filter(name=core.GROUP_MEETING).exists())
