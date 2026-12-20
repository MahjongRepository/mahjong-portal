# -*- coding: utf-8 -*-

import django.db.models.deletion
from django.apps.registry import Apps
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor

from wiki.services import build_search_text

NEW_RESERVED_SLUGS = ("pages", "search")


def check_reserved_slugs(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    Page = apps.get_model("wiki", "Page")
    taken = list(Page.objects.filter(slug__in=NEW_RESERVED_SLUGS).values_list("language", "slug"))
    if taken:
        raise RuntimeError(f"rename these wiki pages first, their addresses become reserved: {taken}")


def fill_navigation_fields(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    Page = apps.get_model("wiki", "Page")
    PageRevision = apps.get_model("wiki", "PageRevision")
    for page in Page.objects.all():
        PageRevision.objects.filter(page=page).update(parent_id=page.parent_id)
        latest = PageRevision.objects.filter(page=page).order_by("-number").first()
        if latest is not None and not latest.deleted:
            page.search_text = build_search_text(latest.content)
            page.save(update_fields=["search_text"])


class Migration(migrations.Migration):

    dependencies = [
        ("wiki", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(check_reserved_slugs, migrations.RunPython.noop),
        migrations.AddField(
            model_name="page",
            name="position",
            field=models.PositiveIntegerField(blank=True, null=True, verbose_name="Position"),
        ),
        migrations.AddField(
            model_name="pagerevision",
            name="parent",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to="wiki.page",
                verbose_name="Parent page",
            ),
        ),
        migrations.AddField(
            model_name="pagerevision",
            name="position",
            field=models.PositiveIntegerField(blank=True, null=True, verbose_name="Position"),
        ),
        migrations.AddField(
            model_name="page",
            name="search_text",
            field=models.TextField(blank=True, editable=False),
        ),
        migrations.AddIndex(
            model_name="pagerevision",
            index=models.Index(fields=["created_on", "id"], name="wiki_revision_created_idx"),
        ),
        migrations.RunPython(fill_navigation_fields, migrations.RunPython.noop),
    ]
