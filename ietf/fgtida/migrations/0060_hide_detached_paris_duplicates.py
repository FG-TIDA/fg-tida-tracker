"""Hide the three Paris duplicates that 0059 detached from their sessions.

Agenda and slide documents find their file through their meeting
(proceedings/<meeting>/<type>/). Once 0059 removed their only session link,
the three byte-identical "Agenda" copies no longer resolved to a file, and the
startup publication check counted them as missing uploads. They are kept in
the archive (files untouched) and excluded from the public catalogue, which is
what detaching them was meant to achieve.
"""
from django.db import migrations

DUPLICATES = ('sesssion6-4paris', 'session6paris', 'session3')


def hide_duplicates(apps, schema_editor):
    alias = schema_editor.connection.alias
    Document = apps.get_model('doc', 'Document')
    DocTagName = apps.get_model('name', 'DocTagName')
    Presentation = apps.get_model('meeting', 'SessionPresentation')
    tag = DocTagName.objects.using(alias).filter(slug='tida-uncatalogued').first()
    if tag is None:
        return
    for document in Document.objects.using(alias).filter(name__in=DUPLICATES):
        # Only a document 0059 actually detached: one still linked to a session
        # was restored by an administrator and stays as they left it.
        if not Presentation.objects.using(alias).filter(document_id=document.pk).exists():
            document.tags.add(tag)


class Migration(migrations.Migration):
    dependencies = [('fgtida', '0059_paris_materials_cleanup'), ('name', '__first__')]
    operations = [migrations.RunPython(hide_duplicates, migrations.RunPython.noop)]
