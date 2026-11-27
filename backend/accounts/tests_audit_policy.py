from django.apps import apps
from django.test import SimpleTestCase

from config.audit_permissions import APPEND_ONLY_TABLES


class AuditInventoryTests(SimpleTestCase):
    def test_every_change_and_event_model_is_covered_by_the_database_policy(self):
        evidence = {model._meta.db_table for model in apps.get_models()
                    if model._meta.app_label in ('accounts', 'club')
                    and model.__name__.endswith(('Change', 'Event'))}
        self.assertTrue(evidence)
        self.assertFalse(evidence.difference(APPEND_ONLY_TABLES),
                         'A new history model needs an explicit database protection policy')
