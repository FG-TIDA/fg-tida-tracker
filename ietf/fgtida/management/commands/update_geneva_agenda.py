"""Create or update the 2nd FG-TIDA meeting (Geneva, 26–27 January 2027) agenda.

Same mechanism as ``update_paris_agenda``: rows come from a reviewed JSON
transcription of the supplied Word time plan; sessions are reused, never deleted.
"""
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from ietf.fgtida import core, workflow
from ietf.meeting.models import Meeting, Room, Schedule, SchedTimeSessAssignment, Session, TimeSlot


MEETING_NUMBER = 'tida-2027-01-26-second-focus-group-meeting'
MEETING_DATE = date(2027, 1, 26)
TIME_ZONE = 'Europe/Zurich'
ROOMS = ['Room Popov', 'Room H1', 'Room H2', 'Room K1', 'Room K2']
MEETING_DEFAULTS = {
    'title': '2nd ITU-T Focus Group on Trust and Identity for Humans and Agentic AI',
    'city': 'Geneva, Switzerland', 'country': 'CH',
    'venue_name': 'ITU headquarters, Geneva',
    'venue_addr': 'Place des Nations, 1211 Geneva 20, Switzerland',
    'agenda_warning_note': '**Note:** Draft time plan (18 December 2026). The schedule may change before or during the meeting.',
}


def rows():
    path = Path(__file__).resolve().parents[2] / 'geneva_agenda_2027.json'
    return json.loads(path.read_text(encoding='utf-8-sig'))


class Command(BaseCommand):
    help = 'Preview the Geneva agenda; use --apply after taking a database backup.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--meeting', help='Exact meeting number if date lookup is ambiguous.')

    @transaction.atomic
    def handle(self, *args, **options):
        meetings = core.meetings().filter(number=options['meeting']) if options['meeting'] else \
            core.meetings().filter(date=MEETING_DATE)
        if meetings.count() > 1 or (options['meeting'] and not meetings.exists()):
            raise CommandError('Select exactly one Geneva meeting using --meeting NUMBER. No data was changed.')
        meeting = meetings.first()
        if meeting and (meeting.date != MEETING_DATE or meeting.days != 2):
            raise CommandError('The selected meeting must run 26–27 January 2027.')
        agenda = rows()
        apply = options['apply']
        self.stdout.write(f'{meeting.number if meeting else MEETING_NUMBER + " (new)"}: {len(agenda)} agenda rows. '
                          + ('Applying.' if apply else 'Preview only; use --apply to save.'))
        actor = core.actor_for() if apply else None
        if apply:
            if not meeting:
                meeting = Meeting.objects.create(number=MEETING_NUMBER, type_id='tida', date=MEETING_DATE, days=2,
                                                 time_zone=TIME_ZONE, **MEETING_DEFAULTS)
                self.stdout.write('Meeting created.')
            else:
                # Fill only empty descriptive fields; keep administrator edits.
                changed = [field for field, value in MEETING_DEFAULTS.items() if not getattr(meeting, field)]
                for field in changed:
                    setattr(meeting, field, MEETING_DEFAULTS[field])
                if meeting.time_zone != TIME_ZONE:
                    meeting.time_zone = TIME_ZONE
                    changed.append('time_zone')
                if changed:
                    meeting.save(update_fields=changed)
            if not meeting.schedule_id:
                meeting.schedule = Schedule.objects.create(meeting=meeting, name='official', owner=actor, public=True, visible=True)
                meeting.save(update_fields=['schedule'])
            for name in ROOMS:
                Room.objects.get_or_create(meeting=meeting, name=name)
        zone = ZoneInfo(TIME_ZONE)
        matched = set()
        for index, row in enumerate(agenda, 1):
            lines = row['event'].splitlines()
            title = lines[0].strip()
            short = f'geneva2027-{index:02}'
            session = None
            if meeting:
                candidates = Session.objects.filter(meeting=meeting).exclude(pk__in=matched)
                session = candidates.filter(short=short).first() or candidates.filter(name=title).first()
            times = re.findall(r'\d{2}[:.]\d{2}', row['time'])
            day = MEETING_DATE + timedelta(days=row['day'])
            start = datetime.combine(day, datetime.strptime(times[0].replace('.', ':'), '%H:%M').time(), zone)
            end = datetime.combine(day, datetime.strptime(times[1].replace('.', ':'), '%H:%M').time(), zone) if len(times) > 1 else None
            self.stdout.write(f'{start:%Y-%m-%d %H:%M} {row["location"]}: {title}')
            if session:
                matched.add(session.pk)
            if not apply:
                continue
            wg = re.search(r'\bWG([0-9]+)\b', title)
            group = None
            if wg:
                group = core.groups().filter(tida_configuration__number=int(wg[1])).first() or \
                    core.groups().filter(acronym='tidawg' + wg[1]).first()
            if not session:
                session = Session(meeting=meeting, purpose_id='regular', type_id='session')
            session.group = group or core.groups().get(acronym='tida')
            session.name, session.short = title, short
            session.agenda_note = '\n'.join(lines[1:])
            session.agenda_presenters = row['presenters']
            session.agenda_outcome = row['outcome']
            session.agenda_open_ended = end is None
            session.on_agenda = True
            session.save()
            matched.add(session.pk)
            assignments = session.timeslotassignments.filter(schedule=meeting.schedule)
            if assignments.count() > 1:
                raise CommandError(f'{title} has multiple assignments. Review before updating.')
            assignment = assignments.select_related('timeslot').first()
            slot = assignment.timeslot if assignment and not assignment.timeslot.sessionassignments.exclude(pk=assignment.pk).exists() \
                else TimeSlot(meeting=meeting, type_id='session')
            slot.time, slot.name = start, title
            slot.duration = end - start if end else timedelta(0)
            slot.location, _ = Room.objects.get_or_create(meeting=meeting, name=row['location'])
            slot.save()
            if assignment:
                assignment.timeslot = slot
                assignment.save(update_fields=['timeslot'])
            else:
                SchedTimeSessAssignment.objects.create(session=session, schedule=meeting.schedule, timeslot=slot)
            if not session.schedulingevent_set.exists():
                workflow.set_session_status(session, 'appr', actor)
        if apply:
            old = Session.objects.filter(meeting=meeting).exclude(pk__in=matched)
            self.stdout.write(f'{old.count()} previous unmatched sessions retained off agenda.')
            old.update(on_agenda=False)
            SchedTimeSessAssignment.objects.filter(schedule=meeting.schedule, session__in=old).delete()
