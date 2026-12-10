"""Offline specification front-matter checks; no uploaded configuration executes.

Completeness is not technical approval, proof of authorship or malware safety.
"""
import re
from django.core.exceptions import ValidationError

TEMPLATE_URL = 'https://fg-tida.github.io/spec-template/'
PROFILE = 'spec-front-matter-2026-11-25'
SECTIONS = ('Abstract', 'History', 'Authors', 'Keywords', 'Foreword')
PLACEHOLDER = re.compile(
    r'lorem(?:\s|,\s*)+ipsum|Not supplied\s*[—-]\s*administrator review required|'
    r'<(?:version|title|date|acronym|Jane Doe|John Smith|Organization / Company|[^<>\n]*@example\.com)>', re.I)
EXAMPLE_TEXT = re.compile(r'lorem(?:\s|,\s*)+ipsum|<(?:Jane Doe|John Smith|Organization / Company|[^<>\n]*@example\.com)>', re.I)


def sections(text):
    """Read unindented RST headings, ignoring prose mentions and code blocks."""
    lines = text.splitlines()
    headings = []
    for index, line in enumerate(lines[:-1]):
        if not line.strip() or line != line.lstrip() or line.startswith('.. '):
            continue
        underline = lines[index + 1].strip()
        if re.fullmatch(r'([=~^+#*\-])\1{2,}', underline) and len(underline) >= len(line.rstrip()):
            label = re.sub(r'^\d+(?:\.\d+)*[.)]?\s+', '', line.strip())
            label = {name.casefold(): name for name in SECTIONS}.get(label.casefold(), label)
            label = {'author(s)': 'Authors', 'author': 'Authors'}.get(label.casefold(), label)
            headings.append((index, label))
    blocks = {}
    for position, (start, label) in enumerate(headings):
        end = headings[position + 1][0] if position + 1 < len(headings) else len(lines)
        blocks.setdefault(label, []).append('\n'.join(lines[start + 2:end]).strip())
    return headings, blocks


def substantive(body):
    lines = [line for line in body.splitlines() if not re.match(r'^\s*(?:\.\.|:[\w-]+:)', line)]
    words = re.findall(r'[\w@]+', '\n'.join(lines), re.UNICODE)
    headers = {'name', 'affiliation', 'contact', 'version', 'document', 'approval', 'focus', 'group', 'working',
               'header', 'rows', 'widths', 'tida'}
    return any(word.casefold() not in headers for word in words)


def problems(text):
    from .versioning import declared_version
    headings, blocks = sections(text)
    issues = []
    if not headings or headings[0][1] in SECTIONS or headings[0][1].casefold() in {
            'title of this document', '<title>', 'title'}:
        issues.append('Add your actual document title as a heading before Abstract.')
    if headings:
        front_start = next((index for index, label in headings if label == 'Abstract'), headings[0][0])
        prefix = '\n'.join(text.splitlines()[:front_start])
        if re.search(r'(?m)^\s*(?:\.\.\s+(?:\|[^|]+\|\s+)?(?:image|figure|list-table|csv-table)::|[+|])', prefix):
            issues.append('Start with the document title, not logos or cover tables. Put supporting figures and tables in the document body.')
    positions = []
    for label in SECTIONS:
        bodies = blocks.get(label, [])
        if not bodies:
            issues.append(f'Add the {label} heading and complete its content.')
            continue
        positions.append(next(index for index, name in headings if name == label))
        if len(bodies) != 1:
            issues.append(f'Keep one {label} front-matter section.')
        body = bodies[0]
        if not substantive(body) or PLACEHOLDER.search(body) or re.fullmatch(r'TBD|TBC|TODO|N/?A', body.strip(), re.I):
            issues.append(f'Complete {label}; remove empty cells, instructions and template placeholders.')
        if label == 'History' and not declared_version(body):
            issues.append('History must include a Version column with an X.Y value (e.g. 0.0), or a Version: 0.0 field. Leave the approval date blank for an unapproved draft.')
    if positions != sorted(positions):
        issues.append('Use this front-matter order: ' + ', '.join(SECTIONS) + '.')
    return issues


# Stricter rules for new contributions and revisions (strict=True). The
# lenient rules above stay for GitHub issue packages and template repairs.
ABSTRACT_MIN_WORDS = 30
FOREWORD = re.compile(r'Focus\s+Group\s+on\s+Trust\s+and\s+Identity', re.I)


def _clean(cell):
    return ' '.join(cell.replace('*', '').replace('`', '').split())


def _list_tables(body):
    """Rows of RST list-table directives (the template's own format)."""
    tables, rows = [], None
    for line in body.splitlines():
        if re.match(r'^\s*\.\.\s+list-table::', line):
            rows = []
            tables.append(rows)
        elif rows is not None:
            row = re.match(r'^\s*\*\s+-\s?(.*)$', line)
            cell = re.match(r'^\s+-\s?(.*)$', line)
            if row:
                rows.append([row[1]])
            elif cell and rows:
                rows[-1].append(cell[1])
            elif line.strip() and not line.startswith((' ', '\t')):
                rows = None
    return tables


def tables(body):
    """Every table in a section as (headers, data rows), headers in lower case."""
    from .source_versions import table_rows
    found = []
    for rows in [*_list_tables(body), *table_rows(body)]:
        rows = [[_clean(cell) for cell in row] for row in rows]
        rows = [row for row in rows if any(row) and not all(re.fullmatch(r':?-{2,}:?', cell) for cell in row if cell)]
        if len(rows) >= 2:
            found.append(([cell.casefold() for cell in rows[0]], rows[1:]))
    return found


FIELD_KEYS = re.compile(
    r'(?<![\w-])(?:\*\*)?(author\(s\)|authors?|name|affiliation\(s\)|affiliations?|organi[sz]ation|contact|'
    r'document version|version|document title|document|title|approval(?: date)?|focus group|working group|wg)'
    r'(?:\*\*)?\s*:', re.I)


def fields(body):
    """``Name: value`` fields, keys in lower case.

    Read per paragraph, not per line: a Word document converted to RST can put
    "Author: ... Affiliation: ... Contact: ..." on one line or wrap a value.
    """
    values = {}
    for paragraph in re.split(r'\n\s*\n', body):
        text = ' '.join(paragraph.split())
        matches = list(FIELD_KEYS.finditer(text))
        for match, following in zip(matches, matches[1:] + [None]):
            value = text[match.end():following.start() if following else len(text)]
            values.setdefault(' '.join(match[1].split()).casefold(), []).append(value.replace('*', '').strip(' ,;|'))
    return values


def _column(headers, *names):
    return next((index for index, header in enumerate(headers) if header in names), None)


def history_record(body):
    """The latest History entry as a {field: value} dict, from a table or from fields."""
    from decimal import Decimal
    for headers, rows in tables(body):
        version = _column(headers, 'version', 'document version')
        if version is None:
            continue
        dated = [row for row in rows if version < len(row) and re.fullmatch(r'v?\d+\.\d+', row[version])]
        if dated:
            latest = max(dated, key=lambda row: Decimal(row[version].lstrip('vV')))
            return {header: (latest[index] if index < len(latest) else '') for index, header in enumerate(headers)}
    return {key: value[-1] for key, value in fields(body).items()}


def author_problem(body):
    """None if every author has an affiliation, otherwise the problem."""
    for headers, rows in tables(body):
        name = _column(headers, 'name', 'author', 'authors', 'author(s)', 'author name')
        affiliation = _column(headers, 'affiliation', 'affiliations', 'affiliation(s)', 'organization', 'organisation')
        if name is None:
            continue
        people = [row for row in rows if name < len(row) and row[name]]
        if not people:
            break
        if affiliation is None or any(affiliation >= len(row) or not row[affiliation] for row in people):
            return 'Give the affiliation of every author in the Authors table (Name, Affiliation, Contact).'
        return None
    values = fields(body)
    names = [value for key in ('author', 'authors', 'author(s)', 'name') for value in values.get(key, []) if value]
    affiliations = [value for key in ('affiliation', 'affiliations', 'affiliation(s)', 'organization', 'organisation')
                    for value in values.get(key, []) if value]
    if names and affiliations and len(affiliations) >= len(names):
        return None
    return ('List every author with an affiliation, using the template\'s Authors table (Name, Affiliation, Contact). '
            'The Contact column can stay empty.')


def strict_problems(text):
    """The template rules for a new contribution: the lenient rules plus complete front matter."""
    issues = problems(text)
    _, blocks = sections(text)
    abstract = blocks.get('Abstract', [''])[0]
    words = re.findall(r'\w+', '\n'.join(line for line in abstract.splitlines() if not line.strip().startswith('..')))
    if abstract and len(words) < ABSTRACT_MIN_WORDS:
        issues.append(f'Write an Abstract of at least {ABSTRACT_MIN_WORDS} words summarizing the contribution '
                      f'(it has {len(words)}).')
    history = blocks.get('History', [''])[0]
    if history:
        record = history_record(history)
        missing = [label for label, keys in (('Document', ('document', 'title', 'document title')),
                                             ('Focus Group', ('focus group',)),
                                             ('Working Group', ('working group', 'group', 'wg')))
                   if not any(record.get(key, '').strip() for key in keys)]
        if missing:
            issues.append('Complete the History table as in the template (Version, Document, Approval, Focus Group, '
                          'Working Group): ' + ', '.join(missing) + ' missing. Leave Approval blank for a draft.')
        elif 'tida' not in ' '.join(record.get('focus group', '').split()).casefold():
            issues.append('In History, the Focus Group is TIDA.')
    authors = blocks.get('Authors', [''])[0]
    if authors and (problem := author_problem(authors)):
        issues.append(problem)
    foreword = blocks.get('Foreword', [''])[0]
    if foreword and not FOREWORD.search(foreword):
        issues.append('Keep the template\'s standard Foreword, which presents the Focus Group on Trust and Identity '
                      'for Humans and Agentic AI (FG-TIDA). Put your own introduction in the document body.')
    return issues


# Addresses that are not personal data: documentation domains (RFC 2606 /
# RFC 6761) and image names such as logo@2x.png.
EXAMPLE_DOMAIN = re.compile(r'(?:^|\.)(?:example(?:\.(?:com|net|org))?|test|invalid|localhost)$', re.I)
FILE_NAME = re.compile(r'\.(?:png|jpe?g|gif|svg|webp|bmp|tiff?|pdf)$', re.I)


def personal_addresses(*files):
    """Personal e-mail addresses in the given (data, filename) pairs, sorted.

    The Secretariat and mailing-list addresses shown on the site are allowed.
    """
    from .email_redaction import addresses_in
    found = set()
    for data, filename in files:
        if data:
            found |= addresses_in(bytes(data), filename)
    return sorted({address for address in found
                   if not EXAMPLE_DOMAIN.search(address.rsplit('@', 1)[-1]) and not FILE_NAME.search(address)},
                  key=str.casefold)


def email_problem(*files):
    """The rejection message if a contribution contains a personal e-mail address (private data)."""
    found = personal_addresses(*files)
    if not found:
        return None
    shown = ', '.join(found[:10]) + (f' and {len(found) - 10} more' if len(found) > 10 else '')
    return ('Error: the contribution contains e-mail addresses (private data) and cannot be accepted. '
            'Remove every e-mail address, including in the Authors "Contact" column (leave it empty or give a '
            f'GitHub username), headers, footers and links, then submit again. Found: {shown}.')


def check_archive(archive, manifest, *, word=False, strict=False):
    from .source_packages import unpack
    files = unpack(archive)
    # Validate the converted Word body, never its generated navigation wrapper.
    entry = manifest['entry_document']
    # The Word converter produces a navigation-only index. Also allow that
    # same generated package to be edited and uploaded again as an RST ZIP.
    if 'chapters/01_contribution.rst' in files:
        index = files.get(entry, b'').decode('utf-8-sig')
        body = re.sub(r'(?m)^\.\. toctree::[^\n]*\n(?:(?:[ \t]+[^\n]*)?\n)*', '', index)
        nonempty = [line for line in body.splitlines() if line.strip()]
        if word or (len(nonempty) == 2 and re.fullmatch(r'([=~^+#*\-])\1{2,}', nonempty[1])):
            entry = 'chapters/01_contribution.rst'
    if entry not in files:
        raise ValidationError('The template entry document is missing.')
    issues = (strict_problems if strict else problems)(files[entry].decode('utf-8-sig'))
    # Catch unedited examples in chapters and optional front matter as well.
    if any(EXAMPLE_TEXT.search(data.decode('utf-8-sig')) for name, data in files.items() if name.endswith('.rst')):
        issues.append('Replace example text and placeholders throughout the RST source, including optional sections and chapters.')
    if issues:
        raise ValidationError(['Follow the FG-TIDA specification template before submitting.'] + issues + [TEMPLATE_URL])
    manifest['template_validation'] = {'profile': PROFILE + ('-strict' if strict else ''), 'entry_document': entry}
    return manifest
