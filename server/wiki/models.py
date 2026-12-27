# -*- coding: utf-8 -*-

import unicodedata

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from mahjong_portal.models import BaseModel

HOME_SLUG = "home"
SLUG_MAX_LENGTH = 100
RESERVED_SLUGS = {"new", "changes", "preview", "pages", "search"}
MAX_POSITION = 2147483647
MAX_CONTENT_LENGTH = 50_000
MAX_DEPTH = 5
MAX_NEW_PAGES_PER_DAY = 20


def normalize_search_text(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().replace("ё", "е").split())


class Page(BaseModel):
    language = models.CharField(_("Language"), max_length=10, choices=settings.LANGUAGES)
    slug = models.SlugField(_("Slug"), max_length=SLUG_MAX_LENGTH)
    parent = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="children",
        verbose_name=_("Parent page"),
    )
    position = models.PositiveIntegerField(_("Position"), null=True, blank=True)
    search_text = models.TextField(blank=True, editable=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["language", "slug"], name="wiki_page_language_slug_unique")]
        ordering = ["slug"]

    def __unicode__(self) -> str:
        return f"{self.language}/{self.slug}"

    def latest_revision(self) -> "PageRevision | None":
        return self.revisions.first()

    def get_absolute_url(self) -> str:
        if self.slug == HOME_SLUG:
            return reverse("wiki_home")
        return reverse("wiki_page", args=[self.slug])


class PageRevision(BaseModel):
    page = models.ForeignKey(Page, on_delete=models.CASCADE, related_name="revisions", verbose_name=_("Page"))
    number = models.PositiveIntegerField(_("Number"))
    title = models.CharField(_("Title"), max_length=255)
    content = models.TextField(_("Content"))
    comment = models.CharField(_("Comment"), max_length=255, blank=True)
    deleted = models.BooleanField(_("Deleted"), default=False)
    parent = models.ForeignKey(
        Page,
        on_delete=models.DO_NOTHING,
        db_constraint=False,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("Parent page"),
    )
    position = models.PositiveIntegerField(_("Position"), null=True, blank=True)
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        related_name="wiki_revisions",
        verbose_name=_("Author"),
    )

    class Meta:
        constraints = [models.UniqueConstraint(fields=["page", "number"], name="wiki_revision_page_number_unique")]
        indexes = [models.Index(fields=["created_on", "id"], name="wiki_revision_created_idx")]
        ordering = ["-number"]

    def __unicode__(self) -> str:
        return f"{self.page} #{self.number}"

    @property
    def author_display(self) -> str:
        if self.author is None:
            return gettext("Mahjong portal")
        if self.author.attached_player:
            return self.author.attached_player.full_name
        return gettext("User #%(id)s") % {"id": self.author_id}


class WikiSettings(BaseModel):
    editing_enabled = models.BooleanField(
        _("Editing enabled"),
        default=True,
        help_text=_("When off, nobody can create, edit, revert or delete wiki pages, superusers included"),
    )

    class Meta:
        verbose_name = _("Wiki settings")
        verbose_name_plural = _("Wiki settings")

    def __unicode__(self) -> str:
        return gettext("Wiki settings")

    @classmethod
    def is_editing_enabled(cls) -> bool:
        enabled = cls.objects.order_by("pk").values_list("editing_enabled", flat=True).first()
        return True if enabled is None else enabled
