# -*- coding: utf-8 -*-

import re
import unicodedata
from collections import Counter

from django import forms
from django.core.validators import MaxLengthValidator
from django.utils.translation import gettext_lazy as _

from utils.general import transliteration_table
from wiki.models import MAX_CONTENT_LENGTH, MAX_POSITION, RESERVED_SLUGS, SLUG_MAX_LENGTH, Page

INDENT = "\u2003"


def slug_from_title(title: str) -> str:
    transliterated = "".join(transliteration_table.get(letter, letter) for letter in title.lower())
    decomposed = unicodedata.normalize("NFKD", transliterated)
    unaccented = "".join(char for char in decomposed if not unicodedata.category(char).startswith("M"))
    return re.sub(r"[^a-z0-9]+", "-", unaccented).strip("-")[:SLUG_MAX_LENGTH].rstrip("-")


def build_indented_choices(parent_choices: list[tuple[Page, int]]) -> list[tuple[str, str]]:
    title_counts = Counter(page.title for page, _depth in parent_choices)
    choices = []
    for page, depth in parent_choices:
        title = page.title or page.slug
        if title_counts[page.title] > 1:
            title = f"{title} ({page.slug})"

        choices.append((page.slug, INDENT * depth + title))

    return choices


class PageContentForm(forms.Form):
    parent = forms.ChoiceField(label=_("Parent page"))
    position = forms.IntegerField(
        label=_("Order"),
        min_value=0,
        max_value=MAX_POSITION,
        required=False,
        help_text=_("Pages with a lower number come first among their neighbours; pages without one go last."),
    )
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
        validators=[MaxLengthValidator(MAX_CONTENT_LENGTH)],
    )
    comment = forms.CharField(
        label=_("Comment"),
        max_length=255,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": _("Briefly describe what you changed")}),
    )

    def __init__(
        self,
        *args: object,
        parent_choices: list[tuple[Page, int]] | None,
        allow_root: bool,
        content_required: bool = True,
        **kwargs: object,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.has_no_place = False
        self.fields["content"].required = content_required
        if not content_required:
            self.fields["content"].help_text = _("Can stay empty: the page lists its subpages.")

        if parent_choices is None:
            del self.fields["parent"]
            del self.fields["position"]
            return

        self.parent_pages = {page.slug: page for page, _depth in parent_choices}
        root_choice = [("", _("— top level: a new section —"))] if allow_root else [("", "—")]
        self.fields["parent"].choices = root_choice + build_indented_choices(parent_choices)
        self.fields["parent"].required = not allow_root
        self.has_no_place = not allow_root and not parent_choices
        if self.has_no_place:
            self.fields["parent"].help_text = _(
                "This language has no sections yet. An administrator has to create the first one."
            )

    def clean_parent(self) -> Page | None:
        return self.parent_pages.get(self.cleaned_data["parent"])


class PageCreateForm(PageContentForm):
    slug = forms.SlugField(
        label=_("Page address"),
        max_length=SLUG_MAX_LENGTH,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": _("for-example-scoring")}),
        help_text=_("Built from the title, can be changed. Latin letters, digits and hyphens."),
    )

    field_order = ["title", "slug", "parent", "position", "content", "comment"]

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
    field_order = ["title", "parent", "position", "content", "comment"]

    base_number = forms.IntegerField(widget=forms.HiddenInput)
