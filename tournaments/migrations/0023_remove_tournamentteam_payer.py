from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("tournaments", "0022_convert_billing_only_members"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="tournamentteam",
            name="payer",
        ),
    ]
