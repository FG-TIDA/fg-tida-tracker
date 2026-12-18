from django.db import migrations

# Chairs named in each charter's "Chair(s) / co-chairs" row on GitHub.
CHARTER_AUTHORS = {
    0: (['Trisha Chakraborty', 'Lisa Bechtold'], []),
    1: (['Henk Birkholz', 'Houda Labiod'], ['Huawei']),
    2: (['Artur Hecker', 'Cyril Gorlla'], ['Huawei Technologies', 'CTGT']),
}


def fix_charters(apps, schema_editor):
    alias = schema_editor.connection.alias
    Config = apps.get_model('fgtida', 'WorkingGroupConfiguration')
    Document = apps.get_model('doc', 'Document')
    Author = apps.get_model('doc', 'DocumentAuthor')
    Attribution = apps.get_model('fgtida', 'DocumentAttribution')
    for config in Config.objects.using(alias).select_related('group'):
        group = config.group
        charters = Document.objects.using(alias).filter(group=group, type_id='charter')
        charter = charters.filter(pk=group.charter_id).first() if group.charter_id else None
        charter = charter or charters.order_by('-time').first()
        if charter is None:
            continue
        acronym = (config.topic_acronym or '').upper()
        title = f'FG-TIDA WG{config.number}: {group.name}' + (f' ({acronym})' if acronym else '')
        if charter.title != title:
            Document.objects.using(alias).filter(pk=charter.pk).update(title=title)
        if config.number not in CHARTER_AUTHORS or Author.objects.using(alias).filter(document=charter).exists():
            continue
        attribution, _ = Attribution.objects.using(alias).get_or_create(document=charter)
        if attribution.authors.strip():
            continue
        authors, affiliations = CHARTER_AUTHORS[config.number]
        provenance = dict(attribution.credit_provenance or {})
        attribution.authors = '\n'.join(authors)
        provenance['authors'] = {'mode': 'manual'}
        if affiliations and not attribution.affiliations.strip():
            attribution.affiliations = '\n'.join(affiliations)
            provenance['affiliations'] = {'mode': 'manual'}
        attribution.credit_provenance = provenance
        attribution.save(using=alias)


class Migration(migrations.Migration):
    dependencies = [('fgtida', '0062_rename_wg0_ucto'), ('doc', '0038_rpcactionholderopenentry')]
    operations = [migrations.RunPython(fix_charters, migrations.RunPython.noop)]
