# -*- coding: utf-8 -*-

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("wiki", "0003_wiki_settings"),
    ]

    operations = [
        migrations.AlterField(
            model_name="pagerevision",
            name="parent",
            field=models.ForeignKey(
                blank=True,
                db_constraint=False,
                null=True,
                on_delete=django.db.models.deletion.DO_NOTHING,
                related_name="+",
                to="wiki.page",
                verbose_name="Parent page",
            ),
        ),
    ]
