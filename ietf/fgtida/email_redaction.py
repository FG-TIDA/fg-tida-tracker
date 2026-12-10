"""Hide personal e-mail addresses inside files offered for download.

Pages already hide addresses (``email_masking``). Contributions, submissions
and other documents can also contain addresses in their own text, so the copy
handed out has them replaced by ``(e-mail hidden)``:

- text sources: RST, Markdown, plain text, HTML, XML, CSV, JSON, YAML, BibTeX;
- Office files (Word, Excel, PowerPoint): their document, header, footer,
  footnote and comment text, and ``mailto:`` links;
- ZIP packages: every text or Office file inside, including a Word file
  inside a ZIP.

The archived bytes are not changed, and staff (the administration side)
download the file as received. The same addresses stay visible as on pages:
the Secretariat and mailing lists. PDF files and images are handed out
unchanged: an address drawn in a PDF page cannot be removed reliably without
re-making the document.

Word sometimes splits one address over several formatting runs (for example
when only part of it was re-typed); such an address is not recognised and is
left as it is.
"""
import io
import re
import zipfile
from pathlib import PurePosixPath

from .email_masking import EMAIL, HIDDEN, public_addresses
from .office_safety import OFFICE_SUFFIXES

TEXT_SUFFIXES = {'.rst', '.txt', '.md', '.markdown', '.html', '.htm', '.xhtml', '.xml', '.rels', '.csv', '.tsv',
                 '.json', '.yaml', '.yml', '.bib', '.tex', '.svg', '.ics', '.vcf'}
PACKAGE_SUFFIXES = {*OFFICE_SUFFIXES, '.zip'}
MAILTO_TARGET = re.compile(r'(Target=)(["\'])mailto:([^"\']*)\2', re.IGNORECASE)
MAX_DEPTH = 2


def redact_text(text, allowed=None, found=None):
    """Return (text, count) with personal addresses replaced; ``found`` collects them."""
    allowed = public_addresses() if allowed is None else allowed
    count = 0

    def target(match):
        nonlocal count
        from urllib.parse import unquote
        address = unquote(match.group(3).split('?', 1)[0]).strip()
        if address in allowed:
            return match.group(0)
        count += 1
        if found is not None:
            found.add(address)
        return f'{match.group(1)}{match.group(2)}about:blank{match.group(2)}'

    def hide(match):
        nonlocal count
        if match.group(0) in allowed:
            return match.group(0)
        count += 1
        if found is not None:
            found.add(match.group(0))
        return HIDDEN

    text = MAILTO_TARGET.sub(target, text)
    return EMAIL.sub(hide, text), count


def _redact_member(data, name, allowed, depth, found=None):
    suffix = PurePosixPath(name).suffix.lower()
    if suffix in TEXT_SUFFIXES and b'@' in data:
        if data.startswith((b'\xff\xfe', b'\xfe\xff')):
            encoding = 'utf-16'
        else:
            try:
                data.decode('utf-8')
                encoding = 'utf-8'
            except UnicodeDecodeError:
                encoding = 'latin-1'  # Addresses are ASCII; other bytes are kept as they are.
        redacted, count = redact_text(data.decode(encoding), allowed, found)
        return (redacted.encode(encoding), count) if count else (data, 0)
    if suffix in PACKAGE_SUFFIXES and depth < MAX_DEPTH:
        return _redact_package(data, allowed, depth + 1, found)
    return data, 0


def _redact_package(data, allowed, depth, found=None):
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return data, 0
    total, members = 0, []
    with archive:
        for info in archive.infolist():
            content = b'' if info.is_dir() else archive.read(info)
            if not info.is_dir():
                content, count = _redact_member(content, info.filename, allowed, depth, found)
                total += count
            members.append((info, content))
    if not total:
        return data, 0
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as rebuilt:
        for info, content in members:
            copy = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            copy.compress_type = info.compress_type
            copy.external_attr = info.external_attr
            copy.comment = info.comment
            rebuilt.writestr(copy, content)
    return output.getvalue(), total


def redact_file(data, filename, allowed=None):
    """Return (bytes, count): the file with personal addresses hidden."""
    allowed = public_addresses() if allowed is None else allowed
    return _redact_member(data, filename or '', allowed, 0)


def addresses_in(data, filename, allowed=None):
    """Personal addresses a file contains, read the same way as for redaction."""
    found = set()
    _redact_member(data, filename or '', public_addresses() if allowed is None else allowed, 0, found)
    return found


def for_download(request, data, filename):
    """The copy of a file to hand to this visitor: staff receive it as archived."""
    user = getattr(request, 'user', None)
    if user is not None and user.is_authenticated and user.is_staff:
        return data
    return redact_file(data, filename)[0]
