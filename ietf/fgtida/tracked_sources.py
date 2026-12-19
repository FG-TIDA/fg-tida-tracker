"""Point an existing tracker document at a public GitHub file so the
scheduled synchronization keeps that same document updated."""
import re
import uuid
from urllib.parse import unquote, urlsplit
from django.core.exceptions import ValidationError
from django.db import transaction
from . import core
from .models import GitHubAccount, GitHubJob, GitHubRepository, GitHubSource

DEFAULT_ENTRY = ('main', 'src/doc/index.rst')  # Layout of repositories made from the specification template.
DOCUMENT_SUFFIXES = {'.md', '.rst', '.txt', '.docx', '.pdf', '.pptx', '.xml'}
NAME = r'[A-Za-z0-9][A-Za-z0-9_.-]{0,99}'


def parse_github_link(url, *, allow_repository=True):
    """Return (owner, repository, branch, path) for a public GitHub repository or file link."""
    parts = urlsplit((url or '').strip())
    segments = [unquote(part) for part in parts.path.strip('/').split('/')]
    if (parts.scheme != 'https' or parts.netloc.lower() != 'github.com' or parts.query or parts.fragment
            or parts.username or parts.password or len(segments) < 2):
        raise ValidationError('Use an HTTPS GitHub link, for example https://github.com/ORGANIZATION/REPOSITORY/blob/main/src/doc/index.rst')
    owner, name = segments[0], segments[1].removesuffix('.git')
    if len(segments) == 2 and allow_repository:
        branch, path = DEFAULT_ENTRY
    elif len(segments) >= 5 and segments[2] == 'blob':
        branch, path = segments[3], '/'.join(segments[4:])
    else:
        raise ValidationError('Paste the GitHub link of the document file (…/blob/BRANCH/PATH)'
                              + (' or of the repository.' if allow_repository else '.'))
    if not all(re.fullmatch(NAME, value) for value in (owner, name, branch)):
        raise ValidationError('This GitHub link is not supported.')
    if any(part in {'', '.', '..'} or part.startswith('.') for part in path.split('/')) \
            or not any(path.lower().endswith(suffix) for suffix in DOCUMENT_SUFFIXES):
        raise ValidationError('Link a document file (Markdown, RST, text, Word, PDF, PowerPoint or XML).')
    return owner, name, branch, path


def check_document_link(document, url):
    """Validate without writing; return the parsed link."""
    owner, name, branch, path = parse_github_link(url)
    repository = GitHubRepository.objects.filter(account__organization__iexact=owner, name__iexact=name).first()
    if repository:
        if repository.group_id != document.group_id:
            raise ValidationError(f'{owner}/{name} is already linked to another group. Review it under GitHub repositories first.')
        if repository.mode != 'files':
            raise ValidationError(f'{owner}/{name} is already tracked as a {repository.get_mode_display().lower()}. Review it under GitHub repositories first.')
        if repository.branch != branch:
            raise ValidationError(f'{owner}/{name} is tracked on its {repository.branch} branch. Link a file on that branch.')
        other = GitHubSource.objects.filter(repository=repository, source_key='file:' + path).exclude(document=document).first()
        if other and other.document_id:
            raise ValidationError('This GitHub file already updates another document.')
    return owner, name, branch, path


@transaction.atomic
def track_document(document, url, user):
    owner, name, branch, path = check_document_link(document, url)
    account = GitHubAccount.objects.filter(organization__iexact=owner).first() or GitHubAccount.objects.create(organization=owner)
    if not account.enabled:
        raise ValidationError(f'The GitHub organization {account.organization} is disabled. Enable it under GitHub accounts first.')
    evidence = f'https://github.com/{account.organization}/{name}'
    category = next((tag[len('tida-'):] for tag in document.tags.values_list('slug', flat=True)
                     if tag.startswith('tida-') and tag[len('tida-'):] in dict(core.categories())), '')
    repository = GitHubRepository.objects.select_for_update().filter(account=account, name__iexact=name).first()
    if repository is None:
        # Keep the document's group and public category when the sync refreshes it.
        repository = GitHubRepository.objects.create(account=account, name=name, group=document.group, branch=branch,
            mode='files', document_type=document.type_id, group_evidence=evidence,
            category=category, category_evidence=evidence if category else '', paths=[path])
    elif path not in repository.paths:
        repository.paths = [*repository.paths, path]
        repository.enabled = True
        repository.save(update_fields=['paths', 'enabled'])
    key = 'file:' + path
    # The new repository becomes the only automatic source of this document.
    GitHubSource.objects.filter(document=document, sync_mode='automatic').exclude(repository=repository, source_key=key).update(sync_mode='manual')
    source, _ = GitHubSource.objects.get_or_create(repository=repository, source_key=key, defaults={'document': document})
    source.document, source.sync_mode, source.checksum = document, 'automatic', ''
    source.source_url = f'{evidence}/blob/{branch}/{path}'
    source.save(update_fields=['document', 'sync_mode', 'checksum', 'source_url'])
    if document.external_url != source.source_url:
        document.external_url = source.source_url
        core.save_document(document, core.actor_for(user), f'GitHub source set to {source.source_url}.')
    GitHubJob.objects.create(kind='catalog', repository=repository, key='tracked-source:' + str(uuid.uuid4()))
    return source
