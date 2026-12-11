# -*- coding: utf-8 -*-

from django.db.models import OuterRef, Subquery

from wiki.models import HOME_SLUG, Page, PageRevision


class PageTree:
    def __init__(self, language: str) -> None:
        latest = PageRevision.objects.filter(page=OuterRef("pk")).order_by("-number")
        pages = list(
            Page.objects.filter(language=language)
            .annotate(title=Subquery(latest.values("title")[:1]), deleted=Subquery(latest.values("deleted")[:1]))
            .exclude(deleted=True)
        )
        self.pages = {page.pk: page for page in pages}
        self.children: dict[int | None, list[Page]] = {}
        for page in sorted(pages, key=lambda item: (item.slug != HOME_SLUG, item.title or "")):
            parent_id = page.parent_id if page.parent_id in self.pages else None
            self.children.setdefault(parent_id, []).append(page)

    def entries(self) -> list[tuple[Page, int]]:
        result: list[tuple[Page, int]] = []

        def walk(page: Page, depth: int) -> None:
            result.append((page, depth))
            for child in self.children.get(page.pk, []):
                walk(child, depth + 1)

        for root in self.children.get(None, []):
            walk(root, 0)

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

    def parent_choices(self, page: Page | None) -> list[tuple[Page, int]]:
        excluded: set[int] = set()
        stack = [page.pk] if page is not None else []
        while stack:
            pk = stack.pop()
            if pk not in excluded:
                excluded.add(pk)
                stack.extend(child.pk for child in self.children.get(pk, []))
        return [(item, depth) for item, depth in self.entries() if item.slug != HOME_SLUG and item.pk not in excluded]
