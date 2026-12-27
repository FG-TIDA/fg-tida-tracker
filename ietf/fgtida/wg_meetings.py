"""Online, on-site and hybrid meetings of a working group, announced from its Manage page."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from django import forms
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ietf.group.models import Group, GroupEvent
from ietf.meeting.models import TIMEZONES, Meeting, MeetingCategory, Schedule, SchedTimeSessAssignment, Session, TimeSlot
from . import core, workflow
from .models import MeetingSubmissionWindow

TIME_ZONE = 'Europe/Zurich'
ONLINE = 'Virtual'


class MeetingForm(forms.Form):
    title = forms.CharField(max_length=200, required=False, label='Title (optional)')
    location = forms.CharField(max_length=200, required=False, label='Location (leave empty if online only)',
                               widget=forms.TextInput(attrs={'placeholder': 'Paris, France, or Paris, France and online'}))
    date = forms.DateField(widget=forms.DateInput(attrs={'type': 'date'}))
    start = forms.TimeField(required=False, label='Start time', widget=forms.TimeInput(attrs={'type': 'time'}))
    end = forms.TimeField(required=False, label='End time', widget=forms.TimeInput(attrs={'type': 'time'}))
    time_zone = forms.ChoiceField(choices=TIMEZONES, initial=TIME_ZONE, label='Time zone')
    joining = forms.CharField(max_length=1000, required=False, label='How to join or attend (public)',
                              widget=forms.Textarea(attrs={'rows': 3}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, auto_id='meeting-%s', **kwargs)
        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-select' if isinstance(field, forms.ChoiceField) else 'form-control'

    def clean_date(self):
        date, today = self.cleaned_data['date'], timezone.localdate()
        if not today - timedelta(days=730) <= date <= today + timedelta(days=730):
            raise forms.ValidationError('Enter a date within two years of today.')
        return date

    def clean(self):
        data = super().clean()
        if not self.errors:
            start, end = data.get('start'), data.get('end')
            if (start is None) != (end is None):
                raise forms.ValidationError('Enter both a start and an end time, or neither.')
            if start is not None and end <= start:
                raise forms.ValidationError('The end time must be after the start time.')
        return data


def for_group(group):
    """This working group's own meetings, not the Focus Group meetings it takes part in."""
    return core.meetings().filter(category__name=core.GROUP_MEETING, session__group=group).distinct()


def upcoming(group, *, own=False):
    """Meetings from today on where this group meets, soonest first, with the times of its own meetings."""
    records = for_group(group) if own else core.meetings().filter(session__group=group).distinct()
    today = timezone.localdate()
    meetings = [meeting for meeting in records.select_related('category').filter(date__gte=today - timedelta(days=31)).order_by('date', 'pk')
                if meeting.date + timedelta(days=max(meeting.days, 1) - 1) >= today]
    add_times(meetings)
    return [meeting for meeting in meetings if workflow.meeting_status(meeting)['label'] != 'Cancelled']


def add_times(meetings):
    """Set starts_at and ends_at on working group meetings that have one scheduled session."""
    wanted = {meeting.schedule_id: meeting for meeting in meetings
              if meeting.schedule_id and meeting.category and meeting.category.name == core.GROUP_MEETING}
    for assignment in SchedTimeSessAssignment.objects.filter(schedule__in=wanted, session__isnull=False).select_related('timeslot'):
        meeting, slot = wanted[assignment.schedule_id], assignment.timeslot
        zone = ZoneInfo(meeting.time_zone or 'UTC')
        meeting.starts_at = timezone.localtime(slot.time, zone)
        meeting.ends_at = timezone.localtime(slot.time + slot.duration, zone)


@transaction.atomic
def create(group, user, data):
    Group.objects.select_for_update().get(pk=group.pk)  # One meeting number at a time.
    actor, date = core.actor_for(user), data['date']
    base = number = f'{group.acronym}-{date.isoformat()}'
    suffix = 2
    while Meeting.objects.filter(number=number).exists():
        number = f'{base}-{suffix}'
        suffix += 1
    configuration = getattr(group, 'tida_configuration', None)
    label = f'WG{configuration.number}' if configuration and configuration.number is not None else group.name
    title = data.get('title') or f'{label} meeting'
    category, _ = MeetingCategory.objects.get_or_create(name=core.GROUP_MEETING)
    meeting = Meeting.objects.create(number=number, type_id='tida', title=title, category=category, date=date, days=1,
                                     city=data.get('location') or ONLINE,
                                     time_zone=data.get('time_zone') or TIME_ZONE, agenda_info_note=data.get('joining', ''))
    meeting.schedule = Schedule.objects.create(meeting=meeting, name='official', owner=actor, public=True, visible=True)
    meeting.save(update_fields=['schedule'])
    # Contributions are submitted to the Focus Group meetings.
    MeetingSubmissionWindow.objects.update_or_create(meeting=meeting, defaults={'accepting_submissions': False})
    session = Session.objects.create(meeting=meeting, group=group, name=title, purpose_id='regular', type_id='session', on_agenda=True)
    if data.get('start'):
        zone = ZoneInfo(meeting.time_zone)
        start, end = (datetime.combine(date, data[key], zone) for key in ('start', 'end'))
        slot = TimeSlot.objects.create(meeting=meeting, type_id='session', name=title, time=start, duration=end - start)
        SchedTimeSessAssignment.objects.create(session=session, schedule=meeting.schedule, timeslot=slot)
    workflow.set_session_status(session, 'sched' if date >= timezone.localdate() else 'appr', actor)
    GroupEvent.objects.create(group=group, by=actor, type='info_changed', desc=f'Meeting added: {title}, {date.isoformat()}.')
    return meeting


@transaction.atomic
def cancel(group, meeting_pk, user):
    meeting = get_object_or_404(for_group(group), pk=meeting_pk, date__gte=timezone.localdate())
    actor = core.actor_for(user)
    for session in meeting.session_set.all():
        workflow.set_session_status(session, 'canceled', actor)
    GroupEvent.objects.create(group=group, by=actor, type='info_changed',
                              desc=f'Meeting cancelled: {meeting.title}, {meeting.date.isoformat()}.')
    return meeting
