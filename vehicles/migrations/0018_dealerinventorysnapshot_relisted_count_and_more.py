from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("vehicles", "0017_listing_vin_checked_at_listing_vin_lookup_error"),
    ]

    operations = [
        migrations.AddField(
            model_name="dealerinventorysnapshot",
            name="relisted_count",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AlterField(
            model_name="listing",
            name="repeat_detection_method",
            field=models.CharField(
                blank=True,
                choices=[
                    ("vin", "VIN match"),
                    ("exact_capture", "Exact same-capture vehicle match"),
                ],
                max_length=20,
            ),
        ),
    ]
