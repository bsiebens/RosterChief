from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("sponsoring", "0005_sponsor_notices"),
        # reads the field before it goes
        ("tournaments", "0022_convert_billing_only_members"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="sponsoragreement",
            name="payer",
        ),
    ]
