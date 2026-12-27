# -*- coding: utf-8 -*-

from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import OuterRef, Subquery
from django.utils import timezone
from django.utils.text import normalize_newlines
from django.utils.translation import gettext as _

from account.models import User
from wiki.models import (
    HOME_SLUG,
    MAX_DEPTH,
    MAX_NEW_PAGES_PER_DAY,
    MAX_POSITION,
    RESERVED_SLUGS,
    Page,
    PageRevision,
    normalize_search_text,
)
from wiki.rendering import page_text


class EditConflict(Exception):
    pass


class NothingChanged(Exception):
    pass


class PageExists(Exception):
    pass


class InvalidPlacement(Exception):
    pass


class HasChildren(Exception):
    pass


class ReservedSlug(Exception):
    pass


class TooManyNewPages(Exception):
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


def subtree_height(page_id: int, parent_ids: dict[int, int | None]) -> int:
    children: dict[int | None, list[int]] = {}
    for child_id, parent_id in parent_ids.items():
        children.setdefault(parent_id, []).append(child_id)

    height = 0
    level = [page_id]
    seen: set[int] = set()
    while level:
        height += 1
        seen.update(level)
        level = [child_id for pk in level for child_id in children.get(pk, []) if child_id not in seen]

    return height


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

    if page is not None and parent.pk == page.parent_id:
        return

    parent_ids = dict(Page.objects.filter(language=language).order_by().values_list("pk", "parent_id"))
    seen: set[int] = set()
    ancestor_id: int | None = parent.pk
    while ancestor_id is not None and ancestor_id not in seen:
        if page is not None and ancestor_id == page.pk:
            raise InvalidPlacement(_("A page cannot be placed under itself or its subpages"))

        seen.add(ancestor_id)
        ancestor_id = parent_ids.get(ancestor_id)

    height = 1 if page is None else subtree_height(page_id=page.pk, parent_ids=parent_ids)
    if len(seen) + height > MAX_DEPTH:
        raise InvalidPlacement(_("Pages can be nested at most %(max)s levels deep") % {"max": MAX_DEPTH})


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

            current = page.revisions.first()
            if current is None or current.number != base_number:
                raise EditConflict

            text_changes = current.title != title or normalize_newlines(current.content) != normalize_newlines(content)
            if not (deleted or current.deleted or placement_changes or text_changes):
                raise NothingChanged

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


def delete_permanently(page: Page) -> None:
    with transaction.atomic():
        lock_structure(page.language)
        if has_live_children(page):
            raise HasChildren

        page.delete()


def check_new_page_limit(author: User | None) -> None:
    if author is None or author.is_superuser:
        return

    day_ago = timezone.now() - timedelta(days=1)
    if PageRevision.objects.filter(author=author, number=1, created_on__gt=day_ago).count() >= MAX_NEW_PAGES_PER_DAY:
        raise TooManyNewPages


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
            check_new_page_limit(author)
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
