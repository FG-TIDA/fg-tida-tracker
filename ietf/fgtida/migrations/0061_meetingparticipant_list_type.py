from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('fgtida', '0060_hide_detached_paris_duplicates')]
    operations = [migrations.AddField(
        model_name='meetingparticipant', name='list_type',
        field=models.CharField(max_length=10, default='registered',
            choices=[('registered', 'Registered'), ('attended', 'Attended')],
            help_text='Keep meeting registration separate from confirmed participation.'))]
