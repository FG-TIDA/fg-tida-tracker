"""Working group management for its chairs, co-chairs and editors.

They may only, for their own working group: change contribution/document
status along the defined workflow, move contributions between their working group and the "NWI for
Incubation" stream (which has no chairs or editors of its own), link deliverables from GitHub for the
scheduled synchronization, and choose its participants among registered users. Chairs and co-chairs also
announce the group's meetings.
"""
import uuid
from urllib.parse import urlencode
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods
from ietf.group.models import GroupEvent, Role
from ietf.group.utils import save_group_in_history
from ietf.person.models import Person
from . import core, wg_meetings
from .models import Contribution, GitHubAccount, GitHubJob, GitHubRepository
from .work_items import TRANSITIONS, state_of, transition

STATE_TYPES = ('tida', 'charter')
STATE_ORDER = ['submitted', 'incubated', 'draft', 'review', 'approved', 'published', 'rejected', 'withdrawn']
# Incubated is the plenary's dispatch decision, recorded by the administrators.
LEADER_STATES = set(STATE_ORDER) - {'incubated', 'submitted'}


def parse_github_file(url):
    """Return (owner, repository, branch, path) for a public GitHub file link."""
    from .tracked_sources import parse_github_link
    return parse_github_link(url, allow_repository=False)


def allowed_accounts(group):
    organizations = {'fg-tida'}
    configuration = getattr(group, 'tida_configuration', None)
    if configuration and configuration.github_account_id:
        organizations.add(configuration.github_account.organization.lower())
    return [account for account in GitHubAccount.objects.filter(enabled=True) if account.organization.lower() in organizations]


@transaction.atomic
def link_deliverable(group, url, user):
    owner, name, branch, path = parse_github_file(url)
    account = next((account for account in allowed_accounts(group) if account.organization.lower() == owner.lower()), None)
    if account is None:
        raise ValidationError('This GitHub organization is not registered for this working group. Ask an administrator to register it.')
    evidence = f'https://github.com/{account.organization}/{name}'
    repository = GitHubRepository.objects.select_for_update().filter(account=account, name__iexact=name).first()
    if repository is None:
        repository = GitHubRepository.objects.create(account=account, name=name, group=group, branch=branch,
            mode='files', category='deliverables', category_evidence=evidence, group_evidence=evidence, paths=[path])
        created = True
    else:
        if repository.group_id != group.pk or repository.mode != 'files' or repository.category != 'deliverables':
            raise ValidationError('This repository is already linked for another purpose. Ask an administrator to review it.')
        if repository.branch != branch:
            raise ValidationError(f'This repository is tracked on its {repository.branch} branch. Link a file on that branch.')
        if path in repository.paths:
            raise ValidationError('This deliverable is already tracked.')
        repository.paths = [*repository.paths, path]
        repository.enabled = True
        repository.save(update_fields=['paths', 'enabled'])
        created = False
    GitHubJob.objects.create(kind='catalog', repository=repository, key='wg-manage:' + str(uuid.uuid4()))
    GroupEvent.objects.create(group=group, by=core.actor_for(user), type='info_changed',
                              desc=f'Deliverable source linked: {evidence}/blob/{branch}/{path}.')
    return created


def change_state(group, document_pk, state, user):
    document = get_object_or_404(core.documents().filter(group=group, type_id__in=STATE_TYPES), pk=document_pk)
    current = state_of(document)
    if state not in TRANSITIONS.get(current, set()) & LEADER_STATES:
        raise ValidationError('This status change is not allowed by the workflow.')
    transition(document, state, core.actor_for(user), f'Status changed by the {group.acronym} working group leadership.')
    return document


def change_membership(group, user, *, add=None, remove=None):
    actor = core.actor_for(user)
    if add is not None:
        person = get_object_or_404(Person.objects.filter(user__is_active=True), pk=add)
        email = person.email()
        if email is None and person.user.email:
            # Registered accounts keep their address on the user; record it on the profile.
            from ietf.person.models import Email
            email, _ = Email.objects.get_or_create(address=person.user.email.lower(), defaults={'person': person, 'active': True, 'origin': person.user.username})
            if email.person_id != person.pk:
                email = None
        if email is None:
            raise ValidationError(f'{person.name} has no email address on their profile.')
        if Role.objects.filter(group=group, person=person, name_id='member').exists():
            return f'{person.name} is already a participant.'
        save_group_in_history(group)
        Role.objects.create(group=group, person=person, email=email, name_id='member')
        GroupEvent.objects.create(group=group, by=actor, type='info_changed', desc=f'Membership updated: {person.name} (Member).')
        return f'{person.name} added as a participant.'
    role = get_object_or_404(Role, pk=remove, group=group, name_id='member')
    name = role.person.name
    save_group_in_history(group)
    role.delete()
    GroupEvent.objects.create(group=group, by=actor, type='info_changed', desc=f'Membership removed: {name} (Member).')
    return f'{name} removed from the participants.'


@transaction.atomic
def move_from_incubation(group, contribution_pk, user):
    """Allocate an incubated contribution to this working group, which then decides adoption."""
    item = get_object_or_404(Contribution.objects.select_for_update(), pk=contribution_pk, group__acronym='incubation',
                             status__in=['pending', 'accepted', 'catalogued'], duplicate_of__isnull=True)
    if item.document_id and item.document.group.acronym != 'incubation':
        raise ValidationError('This contribution has already been allocated to a working group.')
    actor = core.actor_for(user)
    item.group = group
    item.save(update_fields=['group'])
    document = item.document
    if document and document.group.acronym == 'incubation':
        document.group = group
        core.save_document(document, actor, f'Moved from NWI for Incubation to {group.name}.')
        if state_of(document) == 'incubated':
            # Allocated to this working group: Submitted until the group decides adoption.
            transition(document, 'submitted', actor, f'Allocated to {group.name}; awaiting its adoption decision.')
    GroupEvent.objects.create(group=group, by=actor, type='info_changed',
                              desc=f'Contribution moved from NWI for Incubation: {item.title}.')
    return item


@transaction.atomic
def mark_incubated(contribution_pk, user):
    """Record the plenary's dispatch of a Submitted item to the incubation queue."""
    if not core.can_mark_incubated(user):
        raise Http404
    item = get_object_or_404(Contribution.objects.select_for_update().select_related('document'), pk=contribution_pk,
                             group__acronym='incubation', duplicate_of__isnull=True, document__isnull=False)
    if item.document.group.acronym != 'incubation' or state_of(item.document) != 'submitted':
        raise ValidationError('Only Submitted contributions in NWI for Incubation can be marked Incubated.')
    transition(item.document, 'incubated', core.actor_for(user), 'Incubated: placed in the incubation queue.')
    return item


@transaction.atomic
def move_to_incubation(group, contribution_pk, user):
    """Return a contribution this group has not adopted to the NWI for Incubation stream."""
    item = get_object_or_404(Contribution.objects.select_for_update(), pk=contribution_pk, group=group,
                             status='pending', duplicate_of__isnull=True)
    document = item.document
    if document and (document.group_id != group.pk or state_of(document) != 'submitted'):
        raise ValidationError('Only contributions not yet adopted by this working group can be moved to NWI for Incubation.')
    incubation = core.groups().get(acronym='incubation')
    actor = core.actor_for(user)
    item.group = incubation
    item.save(update_fields=['group'])
    if document:
        document.group = incubation
        core.save_document(document, actor, f'Moved from {group.name} to NWI for Incubation.')
    GroupEvent.objects.create(group=group, by=actor, type='info_changed',
                              desc=f'Contribution moved to NWI for Incubation: {item.title}.')
    return item


def posted_id(request, name):
    """Return a record id sent by the form; anything else is an unknown record."""
    value = request.POST.get(name, '')
    if not (value.isascii() and value.isdigit() and len(value) <= 18):
        raise Http404
    return int(value)


@login_required
@require_http_methods(['GET', 'POST'])
def manage(request, acronym):
    group = get_object_or_404(core.groups().filter(type_id='wg').select_related('tida_configuration__github_account'), acronym=acronym)
    if not core.can_manage_group(request.user, group):
        raise Http404
    can_schedule = core.can_schedule_meetings(request.user, group)
    meeting_form = wg_meetings.MeetingForm()
    if request.method == 'POST':
        action = request.POST.get('action')
        try:
            if action in {'adopt', 'reject'}:
                item = get_object_or_404(Contribution, pk=posted_id(request, 'contribution'), group=group,
                                         status='pending', duplicate_of__isnull=True)
                from . import contributions
                if action == 'adopt':
                    contributions.accept(item.pk, request.user, target_group=group)
                else:
                    contributions.reject(item.pk, request.user)
                messages.success(request, f'“{item.title}” {"adopted" if action == "adopt" else "rejected"}.')
            elif action == 'move':
                item = move_from_incubation(group, posted_id(request, 'contribution'), request.user)
                messages.success(request, f'“{item.title}” moved to this working group.')
            elif action == 'incubate':
                item = mark_incubated(posted_id(request, 'contribution'), request.user)
                messages.success(request, f'“{item.title}” is now Incubated.')
            elif action == 'to_incubation':
                item = move_to_incubation(group, posted_id(request, 'contribution'), request.user)
                messages.success(request, f'“{item.title}” moved to NWI for Incubation.')
            elif action == 'state':
                document = change_state(group, posted_id(request, 'document'), request.POST.get('state'), request.user)
                messages.success(request, f'Status of “{document.title}” updated.')
            elif action == 'deliverable':
                created = link_deliverable(group, request.POST.get('url', ''), request.user)
                messages.success(request, 'Deliverable linked. ' + ('It is checked now and then every two hours.' if created else 'Added to the tracked repository.'))
            elif action == 'add_meeting' and can_schedule:
                meeting_form = wg_meetings.MeetingForm(request.POST)
                if not meeting_form.is_valid():
                    raise ValidationError([error for errors in meeting_form.errors.values() for error in errors])
                meeting = wg_meetings.create(group, request.user, meeting_form.cleaned_data)
                messages.success(request, f'“{meeting.title}” added to the Meetings page.')
            elif action == 'cancel_meeting' and can_schedule:
                meeting = wg_meetings.cancel(group, posted_id(request, 'meeting'), request.user)
                messages.success(request, f'“{meeting.title}” cancelled.')
            elif action in {'add_member', 'remove_member'}:
                messages.success(request, change_membership(group, request.user,
                    add=posted_id(request, 'person') if action == 'add_member' else None,
                    remove=posted_id(request, 'role') if action == 'remove_member' else None))
            else:
                raise Http404
        except ValidationError as error:
            messages.error(request, ' '.join(error.messages))
        return redirect(request.get_full_path())

    pending = Contribution.objects.filter(group=group, status='pending', duplicate_of__isnull=True).order_by('created')
    incubated = (Contribution.objects.filter(group__acronym='incubation', status__in=['pending', 'accepted', 'catalogued'], duplicate_of__isnull=True)
                 .filter(Q(document__isnull=True) | Q(document__group__acronym='incubation'))
                 .select_related('document').order_by('created'))
    query = request.GET.get('q', '').strip()[:200]
    documents = core.documents().filter(group=group, type_id__in=STATE_TYPES).order_by('-time')
    if query:
        documents = documents.filter(Q(title__icontains=query) | Q(name__icontains=query))
    page = Paginator(documents, 20).get_page(request.GET.get('page'))
    from ietf.doc.models import State
    names = {(state.type_id, state.slug): state.name for state in State.objects.filter(type_id__in=STATE_TYPES)}
    rows = []
    for document in page:
        current = state_of(document)
        rows.append({'document': document, 'state': names.get((document.type_id, current), current.title()),
                     'choices': [(slug, names.get((document.type_id, slug), slug.title())) for slug in
                                 STATE_ORDER if slug in TRANSITIONS.get(current, set()) & LEADER_STATES]})
    people_query = request.GET.get('people', '').strip()[:100]
    members = Role.objects.filter(group=group, name_id='member').select_related('person').order_by('person__name')
    candidates = []
    if people_query:
        candidates = (Person.objects.filter(user__is_active=True).exclude(pk__in=members.values('person_id'))
            .filter(Q(name__icontains=people_query) | Q(email__address__icontains=people_query)).distinct().order_by('name')[:20])
    sources = GitHubRepository.objects.filter(group=group, category='deliverables').select_related('account').order_by('name')
    incubated = list(incubated)
    for item in incubated:
        item.state_slug = state_of(item.document) if item.document_id else 'submitted'
        item.state_label = 'Incubated' if item.state_slug == 'incubated' else 'Submitted'
    return render(request, 'fgtida/group_manage.html', {
        'group': group, 'group_obj': group, 'section': 'manage', 'pending': pending, 'incubated': incubated,
        'meeting_form': meeting_form if can_schedule else None, 'upcoming_meetings': wg_meetings.upcoming(group, own=True),
        'can_incubate': core.can_mark_incubated(request.user), 'page': page, 'rows': rows,
        'query': query, 'queryargs': urlencode({'q': query, 'people': people_query}), 'members': members, 'candidates': candidates, 'people_query': people_query,
        'sources': sources, 'organizations': [account.organization for account in allowed_accounts(group)]})
