# Paris meeting outputs and e-mail addresses in contributions

Added 10 December 2026. No migration and no new environment variable.

## E-mail addresses in contributions are refused

Every new contribution and every revision (RST ZIP, Word or GitHub) was
already checked against the specification template
(https://fg-tida.github.io/spec-template/). It is now also refused when it
contains a personal e-mail address, in any text or Word file of the package
(including headers, footers and `mailto:` links). The error says that the
contribution contains e-mail addresses (private data), lists them, and is
shown together with any template problems, so one corrected upload fixes
both.

Not counted as personal: the Secretariat address, mailing lists (as shown on
the site, `FGTIDA_PUBLIC_EMAILS` / `FGTIDA_PUBLIC_EMAIL_DOMAINS`),
documentation domains (`example.com`, `.example`, `.test`, `.invalid`) and
image names such as `logo@2x.png`. The template's Authors "Contact" column
can stay empty or give a GitHub username.

## Stricter template rules for new contributions

Added 10 December 2026. Besides the five front-matter headings in order and
an X.Y version, a new contribution or revision must now have:

- an **Abstract** of at least 30 words;
- a **History** entry giving the Document, the Focus Group (TIDA) and the
  Working Group, as in the template's table (fields such as
  `Document: ...` are accepted too); Approval stays blank for a draft;
- an affiliation for **every author** (template Authors table: Name,
  Affiliation, Contact; Contact may stay empty);
- the template's standard **Foreword**, which presents the Focus Group on
  Trust and Identity for Humans and Agentic AI.

Contributions already received are not changed. The report below applies the
same rules, so it lists those that would now be refused. GitHub issue imports
(themes, use cases) and template repairs keep the earlier, lenient rules.

## Report of contributions to correct

Read-only. Lists contributions already received that do not follow the
template or contain e-mail addresses, with the submitter's and contact's
addresses and a ready-to-paste list of recipients. The output contains
personal data: keep it to the Secretariat.

```bash
python ietf/manage.py report_fgtida_contributions --skip-checks
python ietf/manage.py report_fgtida_contributions --skip-checks --csv /tmp/contributions.csv
```

## Paris meeting outputs

`ietf/fgtida/paris_outputs/` holds the six files, pinned by SHA-256:
FG-TIDA-O-001 and -002 (Word), the draft report v0.15 and the draft executive
summary v0.7 (Markdown, with the PDF next to it). `publish_paris_outputs`
creates the four documents, attaches them to the Paris meeting (Materials
page) and lists the two liaison statements under Liaison Statements as
outgoing, for information, dated 8 December 2026.

The Co-Chairs (Debora Comparin, Thales; Amir Banifatemi, Cognizant) are the
authors. The report and summary carry their own versions (0.15 and 0.7).

The Render start script runs it with `--apply` before the publication check.
If it fails (for example the file scanner is not reachable yet) it is retried
every minute in the background for 30 minutes; a failure never stops the
start. Documents that already exist keep their files; only their authors are
corrected. A redeploy is therefore enough.

The GitHub sync also imports the report and summary from FG-TIDA/meetings, as
separate "Slide" documents at version 0.0 without authors. Once the documents
above exist, the command hides those copies (tag `tida-uncatalogued`) and sets
their GitHub sources to "Excluded", so each output appears once.

By hand:

```bash
python ietf/manage.py publish_paris_outputs --skip-checks          # plan
python ietf/manage.py publish_paris_outputs --apply --skip-checks  # publish
```

The Word files show the Co-Chairs' contact addresses; as for every file,
public downloads hide them and staff downloads keep them.
