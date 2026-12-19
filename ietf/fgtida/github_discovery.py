"""Discover document entry points only within explicitly registered WG owners."""
from .models import GitHubRepository, WorkingGroupConfiguration


def discover(client_for, apply, report):
    for config in WorkingGroupConfiguration.objects.filter(github_account__enabled=True).select_related('github_account', 'group'):
        client = client_for(config.github_account)
        for repo in client.pages('/orgs/'+config.github_account.organization+'/repos?type=public'):
            if repo.get('private') or repo.get('visibility', 'public') != 'public' or repo.get('fork') or repo.get('archived') or repo['name'].startswith('.') or repo['name'].lower() == 'deliverables':
                continue
            # Include disabled/manual mappings. Discovery must never re-enable them.
            if GitHubRepository.objects.filter(github_id=repo['id']).exists() or GitHubRepository.objects.filter(account=config.github_account, name__iexact=repo['name']).exists():
                continue
            tree = client.request('GET', '/repos/'+repo['full_name']+'/git/trees/'+repo['default_branch']+'?recursive=1')
            if not tree or tree.get('truncated'):
                report('Cannot inspect document entry points: '+repo['full_name'])
                continue
            available = {row['path'] for row in tree.get('tree', []) if row['type'] == 'blob'}
            charter = repo['name'].lower().endswith('-charter')
            candidates = ['charter.md', 'src/doc/index.rst'] if charter else ['src/doc/index.rst']
            path = next((path for path in candidates if path in available), None)
            if not path:
                continue
            report('Discovered '+repo['full_name']+' ('+path+')')
            if apply:
                GitHubRepository.objects.create(account=config.github_account, name=repo['name'], github_id=repo['id'],
                    group=config.group, branch=repo['default_branch'], mode='files' if charter else 'workitem', paths=[path],
                    document_type='charter' if charter else 'tida', group_evidence=repo['html_url'])


DELIVERABLES_REPOSITORY = 'deliverables'
DELIVERABLE_PATTERNS = ['*.md']  # Every Markdown file at any depth; README and similar support files are skipped.


def register_deliverables(client_for, apply, report):
    """Follow the public `deliverables` repository of each registered WG organization."""
    for config in WorkingGroupConfiguration.objects.filter(github_account__enabled=True).select_related('github_account', 'group'):
        account = config.github_account
        existing = GitHubRepository.objects.filter(account=account, name__iexact=DELIVERABLES_REPOSITORY).first()
        if existing:
            # Deliberately disabled or reassigned mappings are left to the administrators.
            if apply and existing.enabled and existing.group_id == config.group_id and existing.mode == 'files' \
                    and existing.category == 'deliverables' and not set(DELIVERABLE_PATTERNS) <= set(existing.paths):
                existing.paths = [*existing.paths, *DELIVERABLE_PATTERNS]
                existing.save(update_fields=['paths'])
                report(f'Following every Markdown file in {existing.full_name}')
            continue
        repo = client_for(account).request('GET', f'/repos/{account.organization}/{DELIVERABLES_REPOSITORY}')
        if not repo or repo.get('private') or repo.get('visibility', 'public') != 'public' or repo.get('fork') or repo.get('archived'):
            continue
        if GitHubRepository.objects.filter(github_id=repo['id']).exists():
            continue
        report(f'Found deliverables repository {repo["full_name"]} for {config.group.acronym}')
        if apply:
            GitHubRepository.objects.create(account=account, name=repo['name'], github_id=repo['id'], group=config.group,
                branch=repo['default_branch'], mode='files', document_type='tida', category='deliverables',
                category_evidence=repo['html_url'], group_evidence=repo['html_url'], paths=list(DELIVERABLE_PATTERNS))
