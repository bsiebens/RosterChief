import django.core.validators
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("tournaments", "0020_referee_fees")]

    operations = [
        migrations.RenameField(model_name="tournamentreferee", old_name="fee_per_game", new_name="fee"),
        migrations.AlterField(
            model_name='tournament',
            name='referee_fee',
            field=models.DecimalField(decimal_places=2, default=0, max_digits=6, verbose_name='referee fee'),
        ),
        migrations.AlterField(
            model_name='tournamentreferee',
            name='fee',
            field=models.DecimalField(blank=True, decimal_places=2, help_text="Empty: the tournament's referee fee.", max_digits=6, null=True, validators=[django.core.validators.MinValueValidator(0)], verbose_name='own fee'),
        ),
    ]
