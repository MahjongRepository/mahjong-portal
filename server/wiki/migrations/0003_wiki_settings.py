# -*- coding: utf-8 -*-

from django.apps.registry import Apps
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor


def create_settings(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    apps.get_model("wiki", "WikiSettings").objects.create()


class Migration(migrations.Migration):
    dependencies = [
        ("wiki", "0002_navigation"),
    ]

    operations = [
        migrations.CreateModel(
            name="WikiSettings",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_on", models.DateTimeField(auto_now_add=True)),
                ("updated_on", models.DateTimeField(auto_now=True)),
                (
                    "editing_enabled",
                    models.BooleanField(
                        default=True,
                        help_text="When off, nobody can create, edit, revert or delete wiki pages, superusers included",
                        verbose_name="Editing enabled",
                    ),
                ),
            ],
            options={
                "verbose_name": "Wiki settings",
                "verbose_name_plural": "Wiki settings",
            },
        ),
        migrations.RunPython(create_settings, migrations.RunPython.noop),
    ]
