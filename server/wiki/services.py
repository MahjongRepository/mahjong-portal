# -*- coding: utf-8 -*-

from django.db import IntegrityError, transaction
from django.db.models import Max, OuterRef, Subquery
from django.utils.translation import gettext as _

from account.models import User
from wiki.models import HOME_SLUG, MAX_POSITION, RESERVED_SLUGS, Page, PageRevision, normalize_search_text
from wiki.rendering import page_text


class EditConflict(Exception):
    pass


class PageExists(Exception):
    pass


class InvalidPlacement(Exception):
    pass


class HasChildren(Exception):
    pass


class ReservedSlug(Exception):
    pass


def lock_structure(language: str) -> None:
    home = Page.objects.select_for_update().filter(language=language, slug=HOME_SLUG).values_list("pk", flat=True)
    if not list(home):
        list(Page.objects.select_for_update().filter(language=language).order_by("pk").values_list("pk", flat=True))


def is_live(page: Page) -> bool:
    return page.revisions.values_list("deleted", flat=True).first() is False


def has_live_children(page: Page) -> bool:
    latest_deleted = PageRevision.objects.filter(page=OuterRef("pk")).order_by("-number").values("deleted")[:1]
    return page.children.annotate(latest_deleted=Subquery(latest_deleted)).filter(latest_deleted=False).exists()


def build_search_text(content: str) -> str:
    return normalize_search_text(page_text(content))


def check_placement(page: Page | None, language: str, slug: str, parent: Page | None, position: int | None) -> None:
    if position is not None and not 0 <= position <= MAX_POSITION:
        raise InvalidPlacement(_("The order must be a number from 0 to %(max)s") % {"max": MAX_POSITION})

    if parent is None:
        return

    if slug == HOME_SLUG:
        raise InvalidPlacement(_("The home page cannot have a parent page"))

    if parent.language != language or parent.slug == HOME_SLUG:
        raise InvalidPlacement(_("This page cannot be a parent page"))

    if not is_live(parent):
        raise InvalidPlacement(_("The parent page was deleted; choose another parent page"))

    if page is None or parent.pk == page.parent_id:
        return

    parent_ids = dict(Page.objects.filter(language=language).order_by().values_list("pk", "parent_id"))
    seen: set[int] = set()
    ancestor_id: int | None = parent.pk
    while ancestor_id is not None and ancestor_id not in seen:
        if ancestor_id == page.pk:
            raise InvalidPlacement(_("A page cannot be placed under itself or its subpages"))

        seen.add(ancestor_id)
        ancestor_id = parent_ids.get(ancestor_id)


def save_revision(
    page: Page,
    base_number: int,
    title: str,
    content: str,
    comment: str,
    author: User | None,
    parent: Page | None,
    position: int | None,
    deleted: bool = False,
) -> PageRevision:
    try:
        with transaction.atomic():
            placement_changes = (page.parent_id, page.position) != (parent.pk if parent else None, position)
            if deleted or placement_changes or not is_live(page):
                lock_structure(page.language)

            current = page.revisions.aggregate(m=Max("number"))["m"]
            if current != base_number:
                raise EditConflict

            if deleted and has_live_children(page):
                raise HasChildren

            if not deleted:
                check_placement(page=page, language=page.language, slug=page.slug, parent=parent, position=position)

            revision = PageRevision.objects.create(
                page=page,
                number=base_number + 1,
                title=title,
                content=content,
                comment=comment,
                author=author,
                deleted=deleted,
                parent=parent,
                position=position,
            )
            page.parent = parent
            page.position = position
            page.search_text = "" if deleted else build_search_text(content)
            page.save(update_fields=["parent", "position", "search_text", "updated_on"])
            return revision
    except IntegrityError as err:
        if PageRevision.objects.filter(page=page, number=base_number + 1).exists():
            raise EditConflict from err
        raise


def create_page(
    language: str,
    slug: str,
    title: str,
    content: str,
    comment: str,
    author: User | None,
    parent: Page | None,
    position: int | None,
) -> Page:
    if slug in RESERVED_SLUGS:
        raise ReservedSlug(slug)

    try:
        with transaction.atomic():
            lock_structure(language)
            check_placement(page=None, language=language, slug=slug, parent=parent, position=position)
            page = Page.objects.create(
                language=language,
                slug=slug,
                parent=parent,
                position=position,
                search_text=build_search_text(content),
            )
            PageRevision.objects.create(
                page=page,
                number=1,
                title=title,
                content=content,
                comment=comment,
                author=author,
                parent=parent,
                position=position,
            )
    except IntegrityError as err:
        if Page.objects.filter(language=language, slug=slug).exists():
            raise PageExists from err
        raise

    return page
