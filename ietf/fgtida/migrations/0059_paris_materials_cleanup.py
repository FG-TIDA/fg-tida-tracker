"""Tidy the Paris meeting materials so each one reads as its agenda item.

- Prefix every slide title with its agenda number (for example "6.5 Power of
  Attorney"), as in the approved agenda v0.8.
- Move the MLDA slides (item 6.10, 14:20) from Session 6 part 1 to part 2.
- Detach three byte-identical duplicates that were filed as "Agenda" next to
  the "Slide" copy. Only the session link is removed; documents, files and
  versions stay in the archive.
- Fill in authors that were missing or wrong, taken from the slides and the
  agenda.

Each change applies only to the expected record, so a title an administrator
has already numbered is left alone and the migration can run on any database.
"""
from django.db import migrations

MEETING = 'tida-2026-11-30-first-focus-group-meeting'

TITLES = {
    'session01paris': '1.3 Opening address by the Co-Chairs',
    'session2': '2.1–2.4 Terms of reference, objectives, state of the Working Groups and calendar',
    'session3paris': '3.1–3.2 Structure and leadership',
    'session04parismeeting': '4.1 Aligning against frameworks and mental models',
    'dispatchfolder': '5.1 Dispatch Committee – Report 1: proposed dispatch of contributions',
    'session6-1paris': '6.1–6.3 WG2 opening, scope and charter',
    'session6-4parismeeting': '6.4 Operation-Bound Least Agency (OBLA)',
    'paris-session6vanfrankvan01': '6.5 Power of Attorney',
    'session6-part2parismeeting': '6.8 Invariant and Variant Properties of Agent Identity',
    'session6paris30': '6.10 Multi-Level Delegated Authorization (MLDA)',
    'session7-duncanparis01': '7.2 Terminology: one vocabulary for FG-TIDA',
    'session8parismeeting': '8.3 Two use cases, one gap: natural person or AI agent?',
    'session12parismeeting': '12.1 Continuous and Dynamic Remote Attestation for Agentic AI (CDRA)',
    'paris-2026-dispatch-report-2-working-groups': '13.1 Dispatch Committee – Report 2: Working Groups to discuss',
    'session15parismeeting01': '15.1 ATHENA proposal',
    'session15parismeeti': '15.2 Agent Communication Network (ACN)',
    'session17parismeeting01': '17.1 WG5 ICAP – Launch at FG-TIDA',
    'session17parismeeting02': '17.1 ICAP adoption and the SG17 modernization programme',
    'session18parismeeting03': '18.1 Child-Aware Delegated Identity for Agentic AI',
    'session18parismeeting01': '18.2 Child online protection after PP-26 (Resolution 179)',
    'session18parsimeeting02': '18.3 UNICEF: child-specific behavioural reference for benchmarking LLMs',
    'session19parismeeting02': '19.1–19.3 Agentic AI Trust Control Plane (ATCP) and charter proposal',
    'session19parismeeting': '19.2 Behaviour of populations of multi-objective AI agents in the ATCP',
    'session7parismeeting': '20.2 Maintaining agent identity and action-time state across changing executions',
    'session20paris02': '20.3 A national payment rail defers agentic deployment until authority can be traced to a principal',
    'workingmethod01': '21.2 Tutorial on FG working methods (Recommendation ITU-T A.7)',
}

AUTHORS = {
    'session6-1paris': ['Artur Hecker', 'Cyril Gorlla'],
    'session6-4parismeeting': ['Mohamed ElBendary'],
    'session6-part2parismeeting': ['Evangelos Haleplidis', 'Artur Hecker'],
    'session6paris30': ['Cheng-Kang Chu', 'Tieyan Li', 'Liangliang Zhang', 'Ye Tao', 'Ying Wang'],
    'session7parismeeting': ['Syed Amir Hamza'],
}

# Byte-identical "Agenda" copies of 6.4 OBLA, MLDA and Session 3.
DUPLICATES = ('sesssion6-4paris', 'session6paris', 'session3')
MOVED_TO_PART_2 = 'session6paris30'


def tidy_materials(apps, schema_editor):
    alias = schema_editor.connection.alias
    Meeting = apps.get_model('meeting', 'Meeting')
    Session = apps.get_model('meeting', 'Session')
    Presentation = apps.get_model('meeting', 'SessionPresentation')
    Document = apps.get_model('doc', 'Document')
    Attribution = apps.get_model('fgtida', 'DocumentAttribution')
    meeting = Meeting.objects.using(alias).filter(number=MEETING, type_id='tida').first()
    if meeting is None:
        return
    links = Presentation.objects.using(alias).filter(session__meeting_id=meeting.pk)
    linked = set(links.values_list('document__name', flat=True))

    for name, title in TITLES.items():
        if name not in linked:
            continue
        number = title.split(' ', 1)[0]
        document = Document.objects.using(alias).get(name=name)
        if not document.title.startswith(number + ' '):
            Document.objects.using(alias).filter(pk=document.pk).update(title=title)

    for name, authors in AUTHORS.items():
        if name not in linked:
            continue
        document = Document.objects.using(alias).get(name=name)
        attribution, _ = Attribution.objects.using(alias).get_or_create(document_id=document.pk)
        provenance = dict(attribution.credit_provenance or {})
        provenance['authors'] = {'mode': 'manual'}
        Attribution.objects.using(alias).filter(pk=attribution.pk).update(
            authors='\n'.join(authors), credit_provenance=provenance)

    sessions = Session.objects.using(alias).filter(meeting_id=meeting.pk, name__startswith='Session 6')
    part_1 = sessions.filter(name__iendswith='part 1').first()
    part_2 = sessions.filter(name__iendswith='part 2').first()
    if part_1 and part_2:
        for link in links.filter(session_id=part_1.pk, document__name=MOVED_TO_PART_2):
            if links.filter(session_id=part_2.pk, document_id=link.document_id).exists():
                link.delete()
            else:
                order = max(links.filter(session_id=part_2.pk).values_list('order', flat=True), default=0) + 1
                Presentation.objects.using(alias).filter(pk=link.pk).update(session_id=part_2.pk, order=order)

    links.filter(document__name__in=DUPLICATES).delete()


class Migration(migrations.Migration):
    dependencies = [
        ('fgtida', '0058_preparation_meetings_are_virtual'),
        ('doc', '0038_rpcactionholderopenentry'),
        ('meeting', '0026_session_agenda_open_ended_session_agenda_outcome'),
    ]
    operations = [migrations.RunPython(tidy_materials, migrations.RunPython.noop)]
