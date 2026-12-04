from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('club', '0034_studentaccount')]
    operations = [
        migrations.RemoveConstraint(model_name='extraordinarycharge', name='club_extra_charge_purpose'),
        migrations.AlterField(model_name='extraordinarycharge', name='purpose',
            field=models.CharField(max_length=5, choices=[('entry','Ingreso parcial'),
                ('other','Otro concepto'),('demo','Demostración real $351')])),
        migrations.AddConstraint(model_name='extraordinarycharge',
            constraint=models.CheckConstraint(condition=models.Q(purpose__in=['entry','other','demo']),
                name='club_extra_charge_purpose')),
        migrations.AddConstraint(model_name='extraordinarycharge',
            constraint=models.CheckConstraint(condition=~models.Q(purpose='demo') | models.Q(amount=351,timing='immediate'),
                name='club_extra_demo_scope')),
    ]
