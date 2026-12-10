# -*- coding: utf-8 -*-

from django.db import IntegrityError, transaction
from django.db.models import Max

from account.models import User
from wiki.models import Page, PageRevision


class EditConflict(Exception):
    pass


class PageExists(Exception):
    pass


def save_revision(
    page: Page,
    base_number: int,
    title: str,
    content: str,
    comment: str,
    author: User,
    parent: Page | None,
    deleted: bool = False,
) -> PageRevision:
    current = page.revisions.aggregate(m=Max("number"))["m"]
    if current != base_number:
        raise EditConflict

    try:
        with transaction.atomic():
            revision = PageRevision.objects.create(
                page=page,
                number=base_number + 1,
                title=title,
                content=content,
                comment=comment,
                author=author,
                deleted=deleted,
            )
            if deleted:
                page.children.update(parent=None)
            if page.parent_id != (parent.pk if parent else None):
                page.parent = parent
                page.save(update_fields=["parent", "updated_on"])
            return revision
    except IntegrityError as err:
        if PageRevision.objects.filter(page=page, number=base_number + 1).exists():
            raise EditConflict from err
        raise


def create_page(
    language: str, slug: str, title: str, content: str, comment: str, author: User, parent: Page | None
) -> Page:
    try:
        with transaction.atomic():
            page = Page.objects.create(language=language, slug=slug, parent=parent)
            PageRevision.objects.create(
                page=page, number=1, title=title, content=content, comment=comment, author=author
            )
    except IntegrityError as err:
        if Page.objects.filter(language=language, slug=slug).exists():
            raise PageExists from err
        raise

    return page
