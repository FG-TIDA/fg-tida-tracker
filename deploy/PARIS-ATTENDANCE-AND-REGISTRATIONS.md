# Paris attendance and registration lists

The participant records now have a **List type** field: **Registered** or
**Attended**. Existing records remain Registered. Publication, imports and
replacement are scoped to one meeting and one list type; no user accounts or
emails are created or changed.

For Paris, the replacement attendance workbook supersedes the earlier PDF.
It contains 321 entries: 139 In-person and 182 Remote. The owner confirmed
that the exact repeated remote entry should count once: **320 participants,
139 onsite and 181 online**. The registration spreadsheet remains unchanged:
493 entries and four exact duplicates, giving **489 registrations**. Names
retain their supplied spelling and the last-name column comes first. No
participation mode is inferred for the four-column registration spreadsheet.

The published meeting folder is
[2026-11-30-first-focus-group-meeting](https://github.com/FG-TIDA/meetings/tree/0a94cb681f5b5bc523f1b5a2c92e5c29c771f309/2026-11-30-first-focus-group-meeting).
Its README renders the agenda and both lists as HTML tables. Standalone HTML
and CSV files are also provided. Only the requested public columns are included;
the supplied PDF and workbook are not committed. The agenda is copied from the
public Datatracker page; these imports do not modify the Datatracker agenda.

## Deploy and import on Render

First publish meetings commit `0a94cb681f5b5bc523f1b5a2c92e5c29c771f309` and
deploy the tracker change. The normal migration step applies
`0061_meetingparticipant_list_type`; that migration does not import names.

In the **Datatracker web service** Shell, download the two public CSVs from the
pinned meetings commit. This does not require SSH upload or GitHub credentials:

```sh
mkdir -p /tmp/fgtida-paris-rosters
curl --fail --silent --show-error --location 'https://raw.githubusercontent.com/FG-TIDA/meetings/0a94cb681f5b5bc523f1b5a2c92e5c29c771f309/2026-11-30-first-focus-group-meeting/participants.csv' -o /tmp/fgtida-paris-rosters/participants.csv
curl --fail --silent --show-error --location 'https://raw.githubusercontent.com/FG-TIDA/meetings/0a94cb681f5b5bc523f1b5a2c92e5c29c771f309/2026-11-30-first-focus-group-meeting/registrations.csv' -o /tmp/fgtida-paris-rosters/registrations.csv
```

Check the downloaded bytes before importing. Both lines must say **OK**:

```sh
printf '%s\n' 'ae270f65dc01e9e2677065c5863ed8bc9c1186f5886eb04b2f528a77d70b08a0  /tmp/fgtida-paris-rosters/participants.csv' '3ea76b627af9fefb78fe72ffe4d3775272fd86fc7f4cb1225ed805831bd97e79  /tmp/fgtida-paris-rosters/registrations.csv' | sha256sum --check
```

Preview both imports; these commands do not change the database:

```sh
python ietf/manage.py import_fgtida_participants --meeting tida-2026-11-30-first-focus-group-meeting --csv /tmp/fgtida-paris-rosters/participants.csv --list-type attended --publish --replace-public --skip-checks
python ietf/manage.py import_fgtida_participants --meeting tida-2026-11-30-first-focus-group-meeting --csv /tmp/fgtida-paris-rosters/registrations.csv --list-type registered --publish --replace-public --skip-checks
```

Apply the two reviewed lists:

```sh
python ietf/manage.py import_fgtida_participants --meeting tida-2026-11-30-first-focus-group-meeting --csv /tmp/fgtida-paris-rosters/participants.csv --list-type attended --publish --replace-public --apply --skip-checks
python ietf/manage.py import_fgtida_participants --meeting tida-2026-11-30-first-focus-group-meeting --csv /tmp/fgtida-paris-rosters/registrations.csv --list-type registered --publish --replace-public --apply --skip-checks
```

`--replace-public` unpublishes older rows absent from the corresponding complete
roster, retaining their records for admin review. It does not affect the other
list or other meetings. Repeating an import matches existing identities.
Ambiguous existing identities cause a rollback and an admin-review message.

## Verify and maintain

- [Participants](https://tida-datatracker.org/meeting/tida-2026-11-30-first-focus-group-meeting/participants/):
  Last name, First name, Organization, Country, Attendance; 320 total,
  139 onsite and 181 online.
- [Registered participants](https://tida-datatracker.org/meeting/tida-2026-11-30-first-focus-group-meeting/registrations/):
  Last name, First name, Organization, Country; 489 total.
- **Admin > Meeting participants**: filter by meeting and **List type** to edit
  either list independently. Publication status controls visibility.

Both lists remain on one page and sort by last name by default. Meetings that
have only legacy registration records retain their existing participant page.
Once an attendance roster is created, the Participants page uses that roster,
including when its rows are unpublished; it never replaces unpublished
attendance with registration names.

Validation: 17 meeting/import regression tests passed, including independent
list replacement, repeated imports, last-name order, publication boundaries,
legacy roster compatibility and meeting selection. All public CSV rows were
compared with their HTML tables; the copied agenda's 30 session rows retain
the source text, times and material links.
