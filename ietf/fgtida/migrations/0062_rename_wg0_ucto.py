from django.db import migrations


OLD_NAME = 'Use Cases, Taxonomy, and Terminology'
NEW_NAME = 'Use Cases, Terminology, Taxonomy and Ontology'
REPLACEMENTS = [
    (OLD_NAME + ' (UCT)', NEW_NAME + ' (UCTO)'),
    (OLD_NAME, NEW_NAME),
]


def replace(text):
    for old, new in REPLACEMENTS:
        text = text.replace(old, new)
    return text


def rename_wg0(apps, schema_editor):
    """Rename WG0 to UCTO, keeping group IDs, URLs (tidawg0), memberships,
    documents and existing GitHub repository names (e.g. wg0-uct-charter)."""
    alias = schema_editor.connection.alias
    Group = apps.get_model('group', 'Group')
    Config = apps.get_model('fgtida', 'WorkingGroupConfiguration')
    Session = apps.get_model('meeting', 'Session')
    config = Config.objects.using(alias).filter(number=0).first()
    group = Group.objects.using(alias).filter(pk=config.group_id).first() if config else \
        Group.objects.using(alias).filter(acronym='tidawg0').first()
    if group is not None:
        Group.objects.using(alias).filter(pk=group.pk).update(
            name=NEW_NAME if group.name.strip() in {OLD_NAME, 'Use Cases and Terminology'} else group.name,
            description=replace(group.description or ''))
        # Only the displayed shorthand and names of repositories created later
        # change; linked repositories keep their names.
        Config.objects.using(alias).filter(group_id=group.pk, topic_acronym='uct').update(topic_acronym='ucto')
    # Live agenda text; session IDs, schedules and materials are unchanged.
    for session in Session.objects.using(alias).filter(meeting__type_id='tida').iterator():
        fields = {field: replace(getattr(session, field) or '') for field in ['name', 'agenda_note', 'agenda_presenters']
                  if replace(getattr(session, field) or '') != (getattr(session, field) or '')}
        if fields:
            Session.objects.using(alias).filter(pk=session.pk).update(**fields)


class Migration(migrations.Migration):
    dependencies = [('fgtida', '0061_meetingparticipant_list_type')]
    operations = [migrations.RunPython(rename_wg0, migrations.RunPython.noop)]
