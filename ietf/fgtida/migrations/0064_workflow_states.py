from django.db import migrations, models

# State order and names of the published FG-TIDA workflow; Draft and Approved
# are kept, unused, for history only.
ORDER = [('submitted', 'Submitted', True), ('incubated', 'Incubated', True), ('review', 'Under review', True),
         ('published', 'Published', True), ('rejected', 'Rejected', True), ('withdrawn', 'Withdrawn', True),
         ('draft', 'Draft', False), ('approved', 'Approved', False)]


def apply_workflow(apps, schema_editor):
    alias = schema_editor.connection.alias
    State = apps.get_model('doc', 'State')
    Document = apps.get_model('doc', 'Document')
    if not apps.get_model('doc', 'StateType').objects.using(alias).filter(slug='tida').exists():
        return  # configure_fgtida creates the states on a new database.
    for order, (slug, name, used) in enumerate(ORDER):
        State.objects.using(alias).update_or_create(type_id='tida', slug=slug,
            defaults={'name': name, 'used': used, 'order': order})
    review = State.objects.using(alias).get(type_id='tida', slug='review')
    for old in State.objects.using(alias).filter(type_id='tida', slug__in=['draft', 'approved']):
        # Adopted items are Under review until published.
        for document in Document.objects.using(alias).filter(type_id='tida', states=old):
            document.states.remove(old)
            document.states.add(review)


class Migration(migrations.Migration):
    dependencies = [('fgtida', '0063_charter_titles_and_authors'), ('doc', '0038_rpcactionholderopenentry')]
    operations = [
        migrations.AlterField(model_name='contribution', name='status', field=models.CharField(
            choices=[('pending', 'Submitted'), ('accepted', 'Adopted (Under review)'), ('rejected', 'Rejected'),
                     ('catalogued', 'Imported from GitHub')], db_index=True, default='pending', max_length=16)),
        migrations.RunPython(apply_workflow, migrations.RunPython.noop),
    ]
