"""Public registration fields and aggregate meeting statistics."""
from collections import Counter
from django.db.models import Case, CharField, F, Q, Value, When
from django.db.models.functions import Concat, Lower, Trim
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_safe
from . import core


@require_safe
def participant_list(request, num, list_type=None):
    registration_page = list_type == 'registered'
    route = 'fgtida:meeting-registrations' if registration_page else 'fgtida:participants'
    if selected_meeting := request.GET.get('meeting'):
        target = get_object_or_404(core.meetings(), number=selected_meeting)
        return redirect(route, num=target.number)
    meeting = get_object_or_404(core.meetings(), number=num)
    # Older meetings have only a registration roster. Preserve their existing
    # participant page until an explicitly published attendance roster exists.
    if list_type is None:
        list_type = 'attended' if meeting.tida_participants.filter(list_type='attended').exists() else 'registered'
    public = meeting.tida_participants.filter(published=True, list_type=list_type)
    statistics = list(public.values('affiliation', 'country', 'attendance'))
    countries = Counter(row['country'].strip() for row in statistics if row['country'].strip())
    organizations = Counter(row['affiliation'].strip() for row in statistics if row['affiliation'].strip())
    attendance_counts = Counter(row['attendance'] for row in statistics)
    query = request.GET.get('q', '').strip()[:200]
    attendance = request.GET.get('attendance', '')
    attendance = 'remote' if attendance == 'online' else attendance
    if attendance not in ('onsite', 'remote', 'unknown'):
        attendance = ''
    records = public.annotate(public_name=Case(When(full_name='', then=Trim(Concat('first_name', Value(' '), 'last_name'))),
        default=F('full_name'), output_field=CharField()),
        public_first=Case(When(first_name='', last_name='', then=F('full_name')),
            default=F('first_name'), output_field=CharField()),
        public_last=Case(When(last_name='', then=F('full_name')), default=F('last_name'), output_field=CharField()),
        public_type=Case(When(attendance='remote', then=Value('Online')),
            When(attendance='onsite', then=Value('Onsite')), default=Value(''), output_field=CharField()))
    if query:
        records = records.filter(Q(public_name__icontains=query) | Q(affiliation__icontains=query) | Q(country__icontains=query))
    if attendance:
        records = records.filter(attendance='' if attendance == 'unknown' else attendance)
    selected_sort = request.GET.get('sort', 'last')
    if selected_sort.removeprefix('-') == 'name':  # Keep earlier bookmarked sort URLs working.
        selected_sort = '-first' if selected_sort.startswith('-') else 'first'
    sorts = {'first': 'public_first', 'last': 'public_last',
             'organization': 'affiliation', 'country': 'country', 'type': 'public_type'}
    sort_key = selected_sort.removeprefix('-')
    if sort_key not in sorts:
        selected_sort = 'last'
        sort_key = 'last'
    ordering = Lower(sorts[sort_key])
    records = list(records.order_by(ordering.desc() if selected_sort.startswith('-') else ordering.asc(),
        Lower('last_name'), Lower('public_name'), 'pk'))

    def url(**changes):
        params = request.GET.copy()
        params.pop('page', None)
        params.update(changes)
        return '?' + params.urlencode()

    title = 'Participants' if list_type == 'attended' else 'Registered Participants'
    # The explicit registration list follows the four source-spreadsheet columns.
    # Legacy participant pages retain their existing participation column.
    show_attendance = not registration_page
    headings = [('last', 'Last name'), ('first', 'First name'), ('organization', 'Organization'), ('country', 'Country')]
    if show_attendance:
        headings.append(('type', 'Attendance' if list_type == 'attended' else 'Reg. type'))
    return render(request, 'fgtida/participants.html', {'meeting': meeting, 'section': 'registrations' if registration_page else 'participants',
        'roster_title': title, 'list_type': list_type, 'show_attendance': show_attendance,
        'column_count': len(headings), 'roster_url_name': route,
        'participants': records, 'filtered_count': len(records), 'query': query, 'selected_attendance': attendance,
        'meeting_choices': core.meetings().order_by('-date'),
        'sort_links': [(key, label, url(sort=('-' + key) if selected_sort == key else key),
            ('descending' if selected_sort.startswith('-') else 'ascending') if sort_key == key else 'none') for key, label in headings],
        'total': len(statistics), 'country_count': len(countries), 'organization_count': len({key.casefold() for key in organizations}),
        'countries': sorted(countries.items(), key=lambda pair: (-pair[1], pair[0])),
        'organizations': sorted(organizations.items(), key=lambda pair: (-pair[1], pair[0])),
        'onsite': attendance_counts['onsite'], 'online': attendance_counts['remote'], 'unknown': attendance_counts[''],
        'attendance_known': bool(attendance_counts['onsite'] or attendance_counts['remote'])})
