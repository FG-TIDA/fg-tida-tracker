"""List contributions that do not follow the specification template or contain e-mail addresses.

Read-only. The output names each contribution, its submitter's and contact's
addresses (so the Secretariat can ask for a corrected version) and the
problem found. It contains personal data: keep it to the Secretariat.

    python ietf/manage.py report_fgtida_contributions [--csv FILE] [--skip-checks]
"""
import csv
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand


def template_issue(item):
    """The first template problem of the contribution's current source, or ''."""
    from ietf.fgtida.submission_template import check_archive
    if not item.source_archive:
        return f'Not from the template: {Path(item.filename).suffix.lower() or "file"} uploaded without an RST/Word/GitHub source'
    manifest = dict(item.source_manifest or {})
    manifest.setdefault('entry_document', item.entry_document or 'index.rst')
    try:
        check_archive(bytes(item.source_archive), manifest, word=(manifest.get('method') or item.submission_method) == 'word',
                      strict=True)
    except ValidationError as error:
        messages = error.messages
        return messages[1] if len(messages) > 1 else messages[0]
    except Exception as error:  # A damaged legacy package: report it, keep going.
        return f'Source cannot be read ({error.__class__.__name__})'
    return ''


class Command(BaseCommand):
    help = 'List contributions not following the spec template or containing e-mail addresses, with contributor e-mails.'

    def add_arguments(self, parser):
        parser.add_argument('--csv', help='Also write the rows to this CSV file.')

    def handle(self, *args, **options):
        from ietf.fgtida.models import Contribution
        from ietf.fgtida.submission_template import personal_addresses
        rows = []
        items = (Contribution.objects.filter(duplicate_of__isnull=True).exclude(status='rejected')
                 .select_related('submitter').order_by('number_prefix', 'sequence_number', 'pk'))
        for item in items.iterator(chunk_size=20):
            template = template_issue(item)
            emails = personal_addresses((item.content, item.filename), (item.source_archive, 'source.zip'))
            if not template and not emails:
                continue
            submitter = item.submitter
            rows.append({
                'reference': item.reference or f'#{item.pk}',
                'title': item.title,
                'submitter': (submitter.get_full_name() or submitter.username) if submitter else '',
                'submitter_email': submitter.email if submitter else '',
                'contact_name': item.contact_name,
                'contact_email': item.contact_email,
                'template_problem': template,
                'emails_in_contribution': ', '.join(emails),
            })
        fields = list(rows[0]) if rows else []
        out = self.stdout
        out.write(f'{len(rows)} contribution(s) need an update '
                  f'({sum(bool(r["template_problem"]) for r in rows)} template, '
                  f'{sum(bool(r["emails_in_contribution"]) for r in rows)} with e-mail addresses).\n')
        for row in rows:
            out.write(f"\n{row['reference']}  {row['title']}\n"
                      f"  Submitter: {row['submitter']} <{row['submitter_email']}>\n")
            if row['contact_email'] and row['contact_email'] != row['submitter_email']:
                out.write(f"  Contact:   {row['contact_name']} <{row['contact_email']}>\n")
            if row['template_problem']:
                out.write(f"  Template:  {row['template_problem']}\n")
            if row['emails_in_contribution']:
                out.write(f"  E-mails in the contribution: {row['emails_in_contribution']}\n")
        def recipients(problem):
            return '; '.join(sorted({address for row in rows if row[problem]
                                     for address in (row['submitter_email'], row['contact_email']) if address},
                                    key=str.casefold)) or '(none)'
        out.write('\nContributors whose contributions do not follow the template (paste into an e-mail):\n'
                  + recipients('template_problem') + '\n')
        out.write('\nContributors whose contributions contain e-mail addresses (paste into an e-mail):\n'
                  + recipients('emails_in_contribution') + '\n')
        if options['csv'] and rows:
            with open(options['csv'], 'w', newline='', encoding='utf-8') as handle:
                writer = csv.DictWriter(handle, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)
