import uuid

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [('accounts', '0013_student_role')]

    operations = [migrations.CreateModel(
        name='AccessDenialEvent',
        fields=[
            ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
            ('occurred_at', models.DateTimeField(db_index=True, default=django.utils.timezone.now, editable=False)),
            ('status', models.PositiveSmallIntegerField(editable=False)),
            ('method', models.CharField(editable=False, max_length=8)),
            ('endpoint', models.CharField(editable=False, max_length=120)),
            ('route', models.CharField(editable=False, max_length=200)),
            ('resource_refs', models.JSONField(default=dict, editable=False)),
            ('actor', models.ForeignKey(blank=True, editable=False, null=True,
                on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
        ],
        options={'ordering': ('-occurred_at', '-id'), 'verbose_name': 'acceso denegado',
                 'verbose_name_plural': 'accesos denegados',
                 'constraints': [models.CheckConstraint(condition=models.Q(status__in=[401, 403, 404, 429]),
                                                        name='accounts_denial_status')]},
    )]
