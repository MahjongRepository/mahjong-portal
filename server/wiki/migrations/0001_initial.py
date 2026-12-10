# -*- coding: utf-8 -*-

import django.db.models.deletion
from django.apps.registry import Apps
from django.conf import settings
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor


HOME_PAGES = {
    "ru": ("Риичи-вики", "Здесь собраны материалы о риичи-маджонге.\n"),
    "en": (
        "Riichi wiki",
        "The wiki is available only in Russian for now: [open the Russian version](/ru/wiki/).\n",
    ),
}


def seed_home_pages(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    Page = apps.get_model("wiki", "Page")
    PageRevision = apps.get_model("wiki", "PageRevision")
    for language, (title, content) in HOME_PAGES.items():
        if Page.objects.filter(language=language, slug="home").exists():
            continue
        page = Page.objects.create(language=language, slug="home")
        PageRevision.objects.create(page=page, number=1, title=title, content=content)


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Page",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_on", models.DateTimeField(auto_now_add=True)),
                ("updated_on", models.DateTimeField(auto_now=True)),
                (
                    "language",
                    models.CharField(
                        choices=[("en", "English"), ("ru", "Russian")], max_length=10, verbose_name="Language"
                    ),
                ),
                ("slug", models.SlugField(max_length=100, verbose_name="Slug")),
                (
                    "parent",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="children",
                        to="wiki.page",
                        verbose_name="Parent page",
                    ),
                ),
            ],
            options={
                "ordering": ["slug"],
            },
        ),
        migrations.CreateModel(
            name="PageRevision",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_on", models.DateTimeField(auto_now_add=True)),
                ("updated_on", models.DateTimeField(auto_now=True)),
                ("number", models.PositiveIntegerField(verbose_name="Number")),
                ("title", models.CharField(max_length=255, verbose_name="Title")),
                ("content", models.TextField(verbose_name="Content")),
                ("comment", models.CharField(blank=True, max_length=255, verbose_name="Comment")),
                ("deleted", models.BooleanField(default=False, verbose_name="Deleted")),
                (
                    "author",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="wiki_revisions",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Author",
                    ),
                ),
                (
                    "page",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="revisions",
                        to="wiki.page",
                        verbose_name="Page",
                    ),
                ),
            ],
            options={
                "ordering": ["-number"],
            },
        ),
        migrations.AddConstraint(
            model_name="page",
            constraint=models.UniqueConstraint(fields=("language", "slug"), name="wiki_page_language_slug_unique"),
        ),
        migrations.AddConstraint(
            model_name="pagerevision",
            constraint=models.UniqueConstraint(fields=("page", "number"), name="wiki_revision_page_number_unique"),
        ),
        migrations.RunPython(seed_home_pages, migrations.RunPython.noop),
    ]
