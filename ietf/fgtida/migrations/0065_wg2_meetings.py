"""Record the online WG2 meetings of 15 December 2026 and 12 January 2027.

A date on which WG2 already has its own meeting is left alone.
"""
from datetime import datetime, timedelta, timezone
from django.db import migrations

CATEGORY = 'Working group meeting'
TITLE = 'WG2 meeting'
MYWORKSPACE = ('https://www.itu.int/myworkspace/E-meetings?q=FG-TIDA%20WG2:%20Identity,%20Behaviour%20and%20Enforcement'
               '%20for%20AI%20Agents%20%28IBEA%29&room=All&group=All')
JOINING = (f'On ITU MyMeetings. Sign in with your ITU account and join from [MyWorkspace]({MYWORKSPACE}), '
           'up to 30 minutes before the start.')
DELIVERABLES = 'https://github.com/fg-tida-wg2/wg2-ibea-charter/tree/main/deliverables'
MEETINGS = [
    (datetime(2026, 12, 15, 15, 0, tzinfo=timezone.utc), 'appr', JOINING,
     f'Documents for agenda items 2 and 3: [D1 outline, D5 fixture format and first shared fixture]({DELIVERABLES}).'),
    (datetime(2027, 1, 12, 15, 0, tzinfo=timezone.utc), 'sched', JOINING,
     'Role offers are due by Thursday 7 January. Contributions for the Geneva meeting are due on the Datatracker '
     'by Tuesday 19 January, 23:59 UTC.'),
]


def add_meetings(apps, schema_editor):
    model = apps.get_model
    Meeting, Session = model('meeting', 'Meeting'), model('meeting', 'Session')
    group = model('group', 'Group').objects.filter(acronym='tidawg2', type_id='wg').first()
    if not group:
        return
    people = model('person', 'Person').objects
    # The same system profile as core.actor_for().
    system = (people.filter(name='FG-TIDA Tracker', user=None).order_by('pk').first()
              or people.create(name='FG-TIDA Tracker', ascii='FG-TIDA Tracker'))
    category, _ = model('meeting', 'MeetingCategory').objects.get_or_create(name=CATEGORY)
    for start, status, joining, note in MEETINGS:
        day = start.date()
        number = f'tidawg2-{day.isoformat()}'
        if (Meeting.objects.filter(number=number).exists()
                or Session.objects.filter(group=group, meeting__type_id='tida', meeting__date=day).exists()):
            continue
        meeting = Meeting.objects.create(number=number, type_id='tida', title=TITLE, category=category, date=day, days=1,
                                         city='Virtual', time_zone='Europe/Zurich', agenda_info_note=f'{joining}\n\n{note}')
        meeting.schedule = model('meeting', 'Schedule').objects.create(
            meeting=meeting, name='official', owner=system, public=True, visible=True)
        meeting.save()
        model('fgtida', 'MeetingSubmissionWindow').objects.update_or_create(
            meeting=meeting, defaults={'accepting_submissions': False})
        session = Session.objects.create(meeting=meeting, group=group, name=TITLE, purpose_id='regular',
                                         type_id='session', on_agenda=True)
        slot = model('meeting', 'TimeSlot').objects.create(
            meeting=meeting, type_id='session', name=TITLE, time=start, duration=timedelta(hours=1))
        model('meeting', 'SchedTimeSessAssignment').objects.create(
            session=session, schedule=meeting.schedule, timeslot=slot)
        model('meeting', 'SchedulingEvent').objects.create(session=session, status_id=status, by=system)


class Migration(migrations.Migration):
    dependencies = [
        ('fgtida', '0064_workflow_states'),
        ('group', '0008_alter_group_used_roles_and_more'), ('person', '0008_ensure_case_insensitive_email_columns'),
        ('meeting', '0026_session_agenda_open_ended_session_agenda_outcome'),
    ]
    operations = [migrations.RunPython(add_meetings, migrations.RunPython.noop)]
