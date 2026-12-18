"""Working group management for its chairs, co-chairs and editors.

They may only, for their own working group: change contribution/document
status along the defined workflow, link deliverables from GitHub for the
scheduled synchronization, and choose its participants among registered users.
"""
import re
import uuid
from urllib.parse import urlsplit, unquote, urlencode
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
from . import core
from .models import Contribution, GitHubAccount, GitHubJob, GitHubRepository
from .work_items import TRANSITIONS, state_of, transition

STATE_TYPES = ('tida', 'charter')
STATE_ORDER = ['submitted', 'draft', 'review', 'approved', 'published', 'rejected', 'withdrawn']
DELIVERABLE_SUFFIXES = {'.md', '.rst', '.txt', '.docx', '.pdf', '.pptx', '.xml'}


def parse_github_file(url):
    """Return (owner, repository, branch, path) for a public GitHub file link."""
    parts = urlsplit((url or '').strip())
    segments = [unquote(part) for part in parts.path.strip('/').split('/')]
    if (parts.scheme != 'https' or parts.netloc.lower() != 'github.com' or parts.query or parts.fragment
            or parts.username or parts.password or len(segments) < 5 or segments[2] != 'blob'):
        raise ValidationError('Paste the GitHub link of the deliverable file, for example '
                              'https://github.com/ORGANIZATION/REPOSITORY/blob/main/src/doc/index.rst')
    owner, name, _, branch, *path = segments
    path = '/'.join(path)
    name_pattern = r'[A-Za-z0-9][A-Za-z0-9_.-]{0,99}'
    if not (re.fullmatch(name_pattern, owner) and re.fullmatch(name_pattern, name) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,99}', branch)):
        raise ValidationError('This GitHub link is not supported.')
    if any(part in {'', '.', '..'} or part.startswith('.') for part in path.split('/')) or not any(path.lower().endswith(suffix) for suffix in DELIVERABLE_SUFFIXES):
        raise ValidationError('Link a document file (Markdown, RST, text, Word, PDF, PowerPoint or XML).')
    return owner, name.removesuffix('.git'), branch, path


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
    if state not in TRANSITIONS.get(current, set()):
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


@login_required
@require_http_methods(['GET', 'POST'])
def manage(request, acronym):
    group = get_object_or_404(core.groups().filter(type_id='wg').select_related('tida_configuration__github_account'), acronym=acronym)
    if not core.can_manage_group(request.user, group):
        raise Http404
    if request.method == 'POST':
        action = request.POST.get('action')
        try:
            if action in {'adopt', 'reject'}:
                item = get_object_or_404(Contribution, pk=request.POST.get('contribution'), group=group,
                                         status='pending', duplicate_of__isnull=True)
                from . import contributions
                if action == 'adopt':
                    contributions.accept(item.pk, request.user, target_group=group)
                else:
                    contributions.reject(item.pk, request.user)
                messages.success(request, f'“{item.title}” {"adopted" if action == "adopt" else "rejected"}.')
            elif action == 'state':
                document = change_state(group, request.POST.get('document'), request.POST.get('state'), request.user)
                messages.success(request, f'Status of “{document.title}” updated.')
            elif action == 'deliverable':
                created = link_deliverable(group, request.POST.get('url', ''), request.user)
                messages.success(request, 'Deliverable linked. ' + ('It is checked now and then every two hours.' if created else 'Added to the tracked repository.'))
            elif action in {'add_member', 'remove_member'}:
                messages.success(request, change_membership(group, request.user,
                    add=request.POST.get('person') if action == 'add_member' else None,
                    remove=request.POST.get('role') if action == 'remove_member' else None))
            else:
                raise Http404
        except ValidationError as error:
            messages.error(request, ' '.join(error.messages))
        return redirect(request.get_full_path())

    pending = Contribution.objects.filter(group=group, status='pending', duplicate_of__isnull=True).order_by('created')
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
                                 STATE_ORDER if slug in TRANSITIONS.get(current, set())]})
    people_query = request.GET.get('people', '').strip()[:100]
    members = Role.objects.filter(group=group, name_id='member').select_related('person').order_by('person__name')
    candidates = []
    if people_query:
        candidates = (Person.objects.filter(user__is_active=True).exclude(pk__in=members.values('person_id'))
            .filter(Q(name__icontains=people_query) | Q(email__address__icontains=people_query)).distinct().order_by('name')[:20])
    sources = GitHubRepository.objects.filter(group=group, category='deliverables').select_related('account').order_by('name')
    return render(request, 'fgtida/group_manage.html', {
        'group': group, 'group_obj': group, 'section': 'manage', 'pending': pending, 'page': page, 'rows': rows,
        'query': query, 'queryargs': urlencode({'q': query, 'people': people_query}), 'members': members, 'candidates': candidates, 'people_query': people_query,
        'sources': sources, 'organizations': [account.organization for account in allowed_accounts(group)]})
