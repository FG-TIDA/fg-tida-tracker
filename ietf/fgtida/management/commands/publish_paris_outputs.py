"""Publish the outputs of the first FG-TIDA meeting (Paris) from the files bundled in Git.

    python ietf/manage.py publish_paris_outputs            # plan only
    python ietf/manage.py publish_paris_outputs --apply    # publish

Four meeting documents, all listed on the meeting's Materials page:

- FG-TIDA-O-001 and FG-TIDA-O-002, outgoing liaison statements (Word), for
  information, approved by the FG-TIDA management on 8 December 2026; they
  are also listed under Liaison Statements;
- the draft report (v0.15) and draft executive summary (v0.7): the Markdown
  source is the archived file, the PDF is offered next to it.

The files live in ``ietf/fgtida/paris_outputs`` and are checked against their
SHA-256. The Co-Chairs are recorded as authors. A document that already exists
keeps its file; only its authors are corrected, so the command is safe to run
again. The Render start script runs it with ``--apply`` on every start, and
retries while the file scanner is not yet reachable (deploy/render_start.py),
so a redeploy is enough to publish them.

The GitHub sync imports every file of FG-TIDA/meetings as its own document
(typed as a slide, version 0.0, no authors). Once the documents above exist,
those copies of the report and summary are hidden and no longer synchronized,
so each output appears once.
"""
import hashlib
from datetime import date
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

FOLDER = Path(__file__).resolve().parents[2] / 'paris_outputs'
MEETING = 'tida-2026-11-30-first-focus-group-meeting'
APPROVED = date(2026, 12, 8)
CO_CHAIRS = ['Debora Comparin', 'Amir Banifatemi']
CO_CHAIR_AFFILIATIONS = ['Thales', 'Cognizant']
SYNCED_REPOSITORY = 'FG-TIDA/meetings'
DRAFT_NOTE = ('Draft, approved for publication as a draft by the FG-TIDA management on 8 December 2026. '
              'FG-TIDA reserves the right to modify it until its second meeting in January 2027.')

OUTPUTS = [
    {
        'name': 'fg-tida-o-001',
        'title': 'FG-TIDA-O-001 – LS/o on the outcome of the first meeting of FG-TIDA (Paris, 30 November – 1 December 2026) [to ITU-T SG17]',
        'file': 'FG-TIDA-O-001.docx',
        'sha256': '108b60314039459dbafe95b7101e05080beb7922aed07b1c7147c572fde22624',
        'version': '0.0',
        'type': 'Liaison Statement',
        'abstract': ('For information. FG-TIDA informs its parent group, ITU-T Study Group 17, of the outcome of its first '
                     'meeting (Paris, UNESCO Headquarters, 30 November – 1 December 2026) and transmits its draft executive '
                     'summary and draft report. SG17 is invited to note the report, and SG17 members to contribute directly '
                     'to FG-TIDA by 16 January 2027 at the latest. Approved by the FG-TIDA management on 8 December 2026.'),
        'listing': {'reference': 'FG-TIDA-O-001', 'destination': 'ITU-T Study Group 17'},
    },
    {
        'name': 'fg-tida-o-002',
        'title': 'FG-TIDA-O-002 – LS/o on the outcome of the first meeting of FG-TIDA (Paris, 30 November – 1 December 2026) [to partner organizations]',
        'file': 'FG-TIDA-O-002.docx',
        'sha256': '6ba916c8b6e7efa43dc77b994cd2599ec91c40d871127bcf6222d6748a51acc8',
        'version': '0.0',
        'type': 'Liaison Statement',
        'abstract': ('For information. FG-TIDA informs the organizations with which it collaborates of the outcome of its first '
                     'meeting (Paris, UNESCO Headquarters, 30 November – 1 December 2026), transmits its draft executive '
                     'summary and draft report, and invites their experts to contribute to its second meeting (Geneva, '
                     '26–27 January 2027). Approved by the FG-TIDA management on 8 December 2026.'),
        'listing': {'reference': 'FG-TIDA-O-002', 'destination': (
            'ITU-T Study Groups 11, 13 and 20; ITU-T Focus Groups; ITU-T JCA on AI; ITU GCC; IETF (RATS, WIMSE, OAuth, '
            'DAWN and SCITT working groups); W3C; ISO/IEC JTC 1/SC 27 and SC 42; ETSI TC SAI and TC CYBER; 3GPP (SA2, SA3); '
            'GSMA; OpenID Foundation; FIDO Alliance; Trusted Computing Group; GlobalPlatform; Confidential Computing '
            'Consortium; OASIS; Decentralized Identity Foundation; Secure Identity Alliance; UNESCO; UNICEF; OHCHR')},
    },
    {
        'name': 'fg-tida-paris-2026-meeting-report-draft',
        'title': 'DRAFT report of the first meeting of FG-TIDA (Paris, 30 November – 1 December 2026), v0.15',
        'file': 'FG-TIDA-Paris-1st-meeting-report-draft-v0.15.md',
        'sha256': '9fb05a1ce8aef68a71f138f179a47034daf2e2cbbdd2c36e4efd027447a83932',
        'pdf': 'FG-TIDA-Paris-1st-meeting-report-draft-v0.15.pdf',
        'pdf_sha256': 'a1e9d5b9728353774dc4a8b592162ac5b1e18ed1af768b3aa80c0cfdfd016f1a',
        'version': '0.15',
        'type': 'Meeting report',
        'abstract': ('Report of the first meeting of the ITU-T Focus Group on Trust and Identity for Humans and Agentic AI, '
                     'UNESCO Headquarters, Paris, hosted by the French Ministry of the Interior. ' + DRAFT_NOTE +
                     ' The Markdown file is the source text: reuse it, quote it or propose changes.'),
    },
    {
        'name': 'fg-tida-paris-2026-executive-summary-draft',
        'title': 'DRAFT executive summary of the first meeting of FG-TIDA (Paris, 30 November – 1 December 2026), v0.7',
        'file': 'FG-TIDA-Paris-1st-meeting-executive-summary-draft-v0.7.md',
        'sha256': '3b7d16522a7f0ffcb9f8a43d8750131f1c63b753f029b63c516c4c4c87044dd7',
        'pdf': 'FG-TIDA-Paris-1st-meeting-executive-summary-draft-v0.7.pdf',
        'pdf_sha256': '05da0f260c78892aa8b897729db56489d645bda665db1864856a1e42bcbb03f8',
        'version': '0.7',
        'type': 'Executive summary',
        'abstract': ('Executive summary of the first meeting of FG-TIDA (Paris, 30 November – 1 December 2026): key figures, '
                     'decisions, status of the Working Groups, debates to follow and actions before the second meeting. '
                     + DRAFT_NOTE + ' The Markdown file is the source text: reuse it, quote it or propose changes.'),
    },
]


def read(filename, digest):
    data = (FOLDER / filename).read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise CommandError(f'{filename} does not match its reviewed checksum (was the file changed, for example its line endings?).')
    return data


def check_pdf(data, filename):
    """The upload checks for a PDF: no scripts, actions or embedded files, plus the configured scanner.

    Run here rather than in the isolated text extractor, whose 10-second CPU
    limit is too short for the 71-page report; the file is pinned by checksum.
    """
    import io
    from pypdf import PdfReader
    from ietf.fgtida.file_safety import validate_file
    from ietf.fgtida.file_validation import validate_passive_pdf
    validate_passive_pdf(PdfReader(io.BytesIO(data)))
    validate_file(data, filename)


def describe(error):
    if isinstance(error, ValidationError):
        return '; '.join(error.messages)
    return f'{error.__class__.__name__}: {error}'


def meeting_session(meeting):
    """The session holding the meeting-wide documents: the one with the agenda, else Session 1."""
    from ietf.meeting.models import Session
    sessions = Session.objects.filter(meeting=meeting)
    return (sessions.filter(presentations__document__type_id='agenda').order_by('pk').first()
            or sessions.filter(name__regex=r'^Session 1([^0-9]|$)').order_by('pk').first()
            or sessions.order_by('pk').first())


def credit_co_chairs(document):
    """Record the Co-Chairs as authors (an editor override). Returns True if anything changed."""
    from ietf.fgtida.models import DocumentAttribution
    wanted = {'authors': '\n'.join(CO_CHAIRS), 'affiliations': '\n'.join(CO_CHAIR_AFFILIATIONS),
              'contacts': '\n'.join(CO_CHAIRS)}
    metadata, _ = DocumentAttribution.objects.get_or_create(document=document)
    if all(getattr(metadata, field) == value for field, value in wanted.items()):
        return False
    for field, value in wanted.items():
        setattr(metadata, field, value)
    metadata.credit_provenance = {**(metadata.credit_provenance or {}),
                                  'authors': {'mode': 'manual'}, 'affiliations': {'mode': 'manual'}}
    metadata.save()
    return True


def hide_synced_copies(item, document):
    """Hide and stop synchronizing the GitHub-imported copies of this output. Returns how many were hidden."""
    from ietf.fgtida.models import GitHubSource
    from ietf.name.models import DocTagName
    names = [item['file']] + ([item['pdf']] if item.get('pdf') else [])
    tag = DocTagName.objects.filter(slug='tida-uncatalogued').first()
    hidden = 0
    organization, repository = SYNCED_REPOSITORY.split('/')
    sources = GitHubSource.objects.filter(repository__account__organization__iexact=organization,
                                          repository__name__iexact=repository).select_related('document')
    for source in sources:
        if not source.source_key.endswith(tuple(names)):
            continue
        if source.sync_mode != 'excluded':
            source.sync_mode = 'excluded'
            source.save(update_fields=['sync_mode'])
        copy = source.document
        if copy and copy.pk != document.pk and tag and not copy.tags.filter(pk=tag.pk).exists():
            copy.tags.add(tag)
            hidden += 1
    return hidden


class Command(BaseCommand):
    help = 'Publish the Paris meeting outputs (2 liaison statements, draft report, draft executive summary). Safe to re-run.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Publish. Without it, only report the plan.')

    def handle(self, *args, **options):
        from ietf.doc.models import Document
        from ietf.fgtida import core
        meeting = core.meetings().filter(number=MEETING).first()
        if meeting is None:
            self.stdout.write('Paris meeting not found; nothing to publish.')
            return
        session = meeting_session(meeting)
        if session is None:
            raise CommandError('The Paris meeting has no session to attach its documents to. Nothing published.')
        failures = []
        for item in OUTPUTS:
            try:
                data = read(item['file'], item['sha256'])
                pdf = read(item['pdf'], item['pdf_sha256']) if item.get('pdf') else None
            except CommandError as error:
                failures.append(item['name'])
                self.stderr.write(f"  {item['name']}: NOT published - {error}")
                continue
            existing = Document.objects.filter(name=item['name']).first()
            if not options['apply']:
                self.stdout.write(f"  {item['name']}: " + ('already published' if existing else f"would publish {item['file']}"
                                                         + (f" and {item['pdf']}" if pdf else '')))
                continue
            # Each output is published on its own: one failure never blocks the others.
            try:
                if existing:
                    with transaction.atomic():
                        changed = credit_co_chairs(existing)
                    note = 'already published' + ('; authors set to the Co-Chairs' if changed else '')
                else:
                    with transaction.atomic():
                        self.publish(item, data, meeting, session)
                    existing = Document.objects.get(name=item['name'])
                    note = 'published'
            except Exception as error:
                failures.append(item['name'])
                self.stderr.write(f"  {item['name']}: NOT published - {describe(error)}")
                continue
            if pdf:
                try:
                    if self.add_pdf(existing, item, pdf):
                        note += '; PDF added'
                except Exception as error:
                    # The Markdown stays published; the PDF is retried on the next run.
                    failures.append(item['pdf'])
                    note += f'; PDF not added yet - {describe(error)}'
            with transaction.atomic():
                hidden = hide_synced_copies(item, existing)
            if hidden:
                note += f'; {hidden} GitHub-synced copy hidden'
            self.stdout.write(f"  {item['name']}: {note}.")
        if failures:
            raise CommandError('Not done yet (retried at the next run): ' + ', '.join(failures))

    def add_pdf(self, document, item, pdf):
        """Offer the PDF next to the Markdown. Returns True if it was added now."""
        from ietf.fgtida.models import DocumentFormat
        if DocumentFormat.objects.filter(document=document, revision=document.rev, kind='pdf').exists():
            return False
        check_pdf(pdf, item['pdf'])
        DocumentFormat.objects.create(document=document, revision=document.rev, kind='pdf', filename=item['pdf'],
                                      content=pdf, sha256=item['pdf_sha256'])
        return True

    def publish(self, item, data, meeting, session):
        from ietf.doc.models import Document, State
        from ietf.doc.utils import save_document_in_history
        from ietf.fgtida import core
        from ietf.fgtida.models import DocumentAttribution, DocumentListing, PublicDocumentType
        document = Document(name=item['name'], title=item['title'], abstract=item['abstract'], type_id='tida',
                            group=core.groups().get(acronym='tida'))
        state = State.objects.filter(type_id='tida', used=True).order_by('order').first()
        core.save_document(document, core.actor_for(), f"Published {item['type'].lower()} of the first FG-TIDA meeting (Paris).",
                           data=data, filename=item['file'], state=state, session=session, version=item['version'],
                           source_metadata={'authors': CO_CHAIRS, 'file_sha256': item['sha256'],
                                            **({'liaison_reference': item['listing']['reference']} if 'listing' in item else {})})
        if 'listing' in item:
            from ietf.fgtida.management.commands.import_fgtida_liaisons import liaison_type
            public_type = liaison_type()  # The existing "Liaison Statement(s)" type, whatever its spelling.
        else:
            public_type = PublicDocumentType.objects.get_or_create(name=item['type'])[0]
        DocumentAttribution.objects.update_or_create(document=document, defaults={'public_type': public_type})
        credit_co_chairs(document)
        if 'listing' in item:
            DocumentListing.objects.create(document=document, direction='output', meeting=meeting,
                source='ITU-T FG-TIDA', purpose='For information', posted_date=APPROVED, **item['listing'])
        save_document_in_history(document)
