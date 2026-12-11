# -*- coding: utf-8 -*-

import re
import unicodedata

from django import forms
from django.utils.translation import gettext_lazy as _

from utils.general import transliteration_table
from wiki.models import Page

RESERVED_SLUGS = {"new", "changes", "preview"}


def slug_from_title(title: str) -> str:
    transliterated = "".join(transliteration_table.get(letter, letter) for letter in title.lower())
    decomposed = unicodedata.normalize("NFKD", transliterated)
    unaccented = "".join(char for char in decomposed if not unicodedata.category(char).startswith("M"))
    return re.sub(r"[^a-z0-9]+", "-", unaccented).strip("-")[:100].rstrip("-")


class PageContentForm(forms.Form):
    parent = forms.ChoiceField(label=_("Parent page"), required=False)
    title = forms.CharField(
        label=_("Title"),
        max_length=255,
        widget=forms.TextInput(attrs={"placeholder": _("For example: Scoring")}),
    )
    content = forms.CharField(
        label=_("Content"),
        widget=forms.Textarea(
            attrs={"rows": 22, "class": "font-monospace wiki-editor", "placeholder": _("Page text in Markdown")}
        ),
        strip=False,
    )
    comment = forms.CharField(
        label=_("Comment"),
        max_length=255,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": _("Briefly describe what you changed")}),
    )

    def __init__(self, *args: object, parent_choices: list[tuple[Page, int]] | None, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        if parent_choices is None:
            del self.fields["parent"]
            return
        self.parent_pages = {str(page.pk): page for page, _depth in parent_choices}
        self.fields["parent"].choices = [("", "—")] + [
            (str(page.pk), "\u00a0\u00a0" * depth + (page.title or page.slug)) for page, depth in parent_choices
        ]

    def clean_parent(self) -> Page | None:
        return self.parent_pages.get(self.cleaned_data["parent"])


class PageCreateForm(PageContentForm):
    slug = forms.SlugField(
        label=_("Page address"),
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": _("for-example-scoring")}),
        help_text=_("Built from the title, can be changed. Latin letters, digits and hyphens."),
    )

    field_order = ["title", "slug", "parent", "content", "comment"]

    def clean_slug(self) -> str:
        slug = self.cleaned_data["slug"]
        if not slug and self.cleaned_data.get("title"):
            slug = slug_from_title(self.cleaned_data["title"])
        if not slug:
            raise forms.ValidationError(_("This field is required."))
        if slug in RESERVED_SLUGS:
            raise forms.ValidationError(_("This address is reserved"))
        return slug


class PageEditForm(PageContentForm):
    field_order = ["title", "parent", "content", "comment"]

    base_number = forms.IntegerField(widget=forms.HiddenInput)
