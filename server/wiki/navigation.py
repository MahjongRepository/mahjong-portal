# -*- coding: utf-8 -*-

from dataclasses import dataclass

from django.db.models import OuterRef, Subquery
from django.utils.translation import gettext as _

from wiki.models import HOME_SLUG, Page, PageRevision


@dataclass(frozen=True)
class TreeItem:
    page: Page
    has_children: bool
    expanded: bool
    current: bool
    closes: range


def sibling_order(page: Page) -> tuple[bool, bool, int, str, str]:
    return (
        page.slug != HOME_SLUG,
        page.position is None,
        page.position or 0,
        (page.title or "").casefold(),
        page.slug,
    )


@dataclass(frozen=True)
class Directory:
    sections: list[tuple[Page, list[Page]]]


@dataclass(frozen=True)
class Crumb:
    title: str
    url: str | None
    current: bool = False


CRUMB_ANCESTOR_LIMIT = 3


class PageTree:
    def __init__(self, language: str) -> None:
        self.language = language
        latest = PageRevision.objects.filter(page=OuterRef("pk")).order_by("-number")
        pages = list(
            Page.objects.filter(language=language)
            .order_by()
            .defer("search_text")
            .annotate(title=Subquery(latest.values("title")[:1]))
            .alias(deleted=Subquery(latest.values("deleted")[:1]))
            .exclude(deleted=True)
        )
        self.pages = {page.pk: page for page in pages}
        self.children: dict[int | None, list[Page]] = {}
        self.orphans: list[Page] = []
        for page in sorted(pages, key=sibling_order):
            if page.parent_id is not None and page.parent_id not in self.pages:
                self.orphans.append(page)
                continue
            self.children.setdefault(page.parent_id, []).append(page)

    def sections(self) -> list[Page]:
        return [page for page in self.children.get(None, []) if page.slug != HOME_SLUG]

    def entries(self) -> list[tuple[Page, int]]:
        result: list[tuple[Page, int]] = []
        stack = [(root, 0) for root in reversed(self.children.get(None, []) + self.orphans)]
        while stack:
            page, depth = stack.pop()
            result.append((page, depth))
            stack.extend((child, depth + 1) for child in reversed(self.children.get(page.pk, [])))

        return result

    def ancestors(self, page: Page) -> list[Page]:
        result: list[Page] = []
        seen = {page.pk}
        parent = self.pages.get(page.parent_id)
        while parent is not None and parent.pk not in seen:
            seen.add(parent.pk)
            result.append(parent)
            parent = self.pages.get(parent.parent_id)
        return result[::-1]

    def section_of(self, page: Page) -> Page | None:
        if page.pk not in self.pages:
            return None
        top = (self.ancestors(page) or [page])[0]
        return top if top in self.sections() else None

    def descendant_ids(self, page: Page) -> set[int]:
        result: set[int] = set()
        stack = [page.pk]
        while stack:
            pk = stack.pop()
            if pk not in result:
                result.add(pk)
                stack.extend(child.pk for child in self.children.get(pk, []))
        return result

    def parent_choices(self, page: Page | None) -> list[tuple[Page, int]]:
        excluded = self.descendant_ids(page) if page is not None else set()
        return [(item, depth) for item, depth in self.entries() if item.slug != HOME_SLUG and item.pk not in excluded]

    def items(
        self,
        roots: list[Page],
        current: Page | None,
        expand_all: bool = False,
        omit: frozenset[int] = frozenset(),
    ) -> list[TreeItem]:
        path = {ancestor.pk for ancestor in self.ancestors(current)} if current is not None else set()
        result: list[TreeItem] = []
        stack = [(root, 0) for root in reversed(roots) if root.pk not in omit]
        while stack:
            page, closes_after = stack.pop()
            children = [child for child in self.children.get(page.pk, []) if child.pk not in omit]
            is_current = current is not None and page.pk == current.pk
            result.append(
                TreeItem(
                    page=page,
                    has_children=bool(children),
                    expanded=bool(children) and (expand_all or page.pk in path or is_current),
                    current=is_current,
                    closes=range(0 if children else closes_after),
                )
            )
            last = len(children) - 1
            stack.extend(
                (child, closes_after + 1 if index == last else 0)
                for index, child in reversed(list(enumerate(children)))
            )

        return result

    def directory(self) -> Directory | None:
        sections = [(section, self.children.get(section.pk, [])) for section in self.sections()]
        return Directory(sections=sections) if sections else None

    def crumbs(self, page: Page, home_url: str, page_title: str | None = None) -> list[Crumb]:
        if page.slug == HOME_SLUG:
            if page_title is None:
                return [Crumb(title=_("Wiki"), url=None, current=True)]
            return [Crumb(title=_("Wiki"), url=home_url)]

        path = [Crumb(title=ancestor.title, url=ancestor.get_absolute_url()) for ancestor in self.ancestors(page)]
        if page_title is not None:
            live = self.pages.get(page.pk)
            path.append(Crumb(title=live.title if live else page_title, url=page.get_absolute_url()))

        root = Crumb(title=_("Wiki"), url=home_url)
        if len(path) > CRUMB_ANCESTOR_LIMIT:
            return [root, path[0], Crumb(title="…", url=None), path[-1]]

        return [root, *path]
