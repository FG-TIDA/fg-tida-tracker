from django.apps import AppConfig


class FgTidaConfig(AppConfig):
    name = 'ietf.fgtida'
    verbose_name = 'FG-TIDA configuration'

    def ready(self):
        from .admin import configure_admin
        configure_admin()
        from .security_events import connect as connect_security_events
        connect_security_events()
        from django.db.models.signals import post_delete, pre_delete, pre_save
        from ietf.group.models import Group, notify_rfceditor_of_group_name_change
        # The inherited RFC Editor notification is not part of FG-TIDA's workflow.
        pre_save.disconnect(notify_rfceditor_of_group_name_change, sender=Group)
        from ietf.doc.models import Document
        from .github_catalog import preserve_deletion
        pre_delete.connect(preserve_deletion, sender=Document, dispatch_uid='fgtida-github-deletion')
        from .models import Contribution, compact_contribution_numbers, lock_contribution_numbers
        pre_delete.connect(lock_contribution_numbers, sender=Contribution, dispatch_uid='fgtida-lock-contribution-order')
        post_delete.connect(compact_contribution_numbers, sender=Contribution, dispatch_uid='fgtida-contribution-order')
        from django.db.models.signals import post_save
        from .page_cache import clear_groups
        post_save.connect(clear_groups, sender=Group, dispatch_uid='fgtida-group-cache-save')
        post_delete.connect(clear_groups, sender=Group, dispatch_uid='fgtida-group-cache-delete')
        from .email_masking import clear_list_cache
        from ietf.mailinglists.models import NonWgMailingList
        for model in (Group, NonWgMailingList):
            post_save.connect(clear_list_cache, sender=model, dispatch_uid=f'fgtida-list-addresses-save-{model.__name__}')
            post_delete.connect(clear_list_cache, sender=model, dispatch_uid=f'fgtida-list-addresses-delete-{model.__name__}')
        from .models import MeetingPhoto
        from .photos import remove_photo_files
        post_delete.connect(remove_photo_files, sender=MeetingPhoto, dispatch_uid='fgtida-photo-files')
