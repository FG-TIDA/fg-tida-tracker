# Geneva agenda (2nd meeting) and WG0 rename

## Geneva agenda

The 2nd FG-TIDA meeting runs 26–27 January 2027 in Geneva (Europe/Zurich).
The agenda is transcribed from the supplied
`FG-TIDA 2nd Meeting Time Plan (DRAFT)v2.docx` (draft of 18 December 2026)
into `ietf/fgtida/geneva_agenda_2027.json`: 39 rows, with one row per room
in each parallel slot. It uses the Paris agenda design: Time, Location
and Event columns.

The rooms are **Room Popov**, **Room H1**, **Room H2**, **Room K1** and **Room K2**.
Each shows its yellow room badge (Popov, H1, H2, K1, K2), as ROOM XI did in
Paris. The time plan gives no location for registration, coffee breaks or
lunch, so these show **TBC**. You can edit them under Admin → Time slots.
The source writes "UCT0" in some WG0 rows. These rows show WG0 (UCTO).
Sessions that run at the same time are listed in the order their rooms were
created, which is the column order of the time plan (Popov, H1, H2, K1, K2).
Before this change they were listed alphabetically by room name.

`update_geneva_agenda` follows `update_paris_agenda`. It creates the meeting
`tida-2027-01-26-second-focus-group-meeting` only if no FG-TIDA meeting starts
on 26 January 2027. If one exists, the command fills only its empty fields and
sets its timezone to Europe/Zurich. It reuses sessions and keeps unmatched
earlier sessions off the agenda, without deleting them. Repeating the command
does not create duplicates.

## WG0 rename

Migration `fgtida.0062_rename_wg0_ucto` renames WG0 to
**Use Cases, Terminology, Taxonomy and Ontology (UCTO)**. It changes the
group's description, live FG-TIDA agenda text and the topic shorthand
(`uct` → `ucto`). The group acronym `tidawg0` stays the same, so URLs,
memberships, documents and permissions are unchanged. Existing GitHub
repositories, such as `fg-tida-wg0/wg0-uct-charter`, keep their names. Only a
repository created later uses `wg0-ucto-…`. Published Paris outputs and
uploaded document titles are historical records and are not changed.

## Apply on Render

After deployment, the pre-deploy migration renames WG0. Take a database
backup. Then, in Render → Datatracker web service → Shell, run the preview:

```sh
python ietf/manage.py update_geneva_agenda --skip-checks
```

Then apply:

```sh
python ietf/manage.py update_geneva_agenda --apply --skip-checks
```

If the preview reports more than one meeting, add `--meeting EXACT_MEETING_NUMBER`
to both commands.
