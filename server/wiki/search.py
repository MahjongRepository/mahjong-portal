# -*- coding: utf-8 -*-

from dataclasses import dataclass

from django.core.paginator import Page as PaginatorPage
from django.core.paginator import Paginator

from wiki.models import Page, normalize_search_text
from wiki.navigation import PageTree

RESULTS_PER_PAGE = 20
SNIPPET_RADIUS = 90


@dataclass(frozen=True)
class Snippet:
    before: str
    match: str
    after: str

    def __str__(self) -> str:
        return self.before + self.match + self.after


@dataclass(frozen=True)
class SearchResult:
    page: Page
    path: list[Page]
    snippet: Snippet | None


def build_snippet(text: str, needle: str) -> Snippet | None:
    index = text.find(needle)
    if index < 0:
        return None

    match_end = index + len(needle)

    start = max(0, index - SNIPPET_RADIUS)
    space = text.find(" ", start, index)
    if start > 0 and space >= 0:
        start = space + 1

    end = min(len(text), match_end + SNIPPET_RADIUS)
    space = text.rfind(" ", match_end, end)
    if end < len(text) and space >= 0:
        end = space

    return Snippet(
        before=("…" if start else "") + text[start:index],
        match=text[index:match_end],
        after=text[match_end:end] + ("…" if end < len(text) else ""),
    )


def find_page_ids(tree: PageTree, needle: str) -> list[int]:
    title_hits = sorted(
        (page for page in tree.pages.values() if needle in normalize_search_text(page.title or page.slug)),
        key=lambda page: (not normalize_search_text(page.title or "").startswith(needle), page.title or "", page.slug),
    )
    title_ids = [page.pk for page in title_hits]
    content_ids = (
        Page.objects.filter(language=tree.language, search_text__contains=needle)
        .exclude(pk__in=title_ids)
        .order_by()
        .values_list("pk", flat=True)
    )
    content_hits = sorted(
        (tree.pages[pk] for pk in content_ids if pk in tree.pages), key=lambda page: (page.title or "", page.slug)
    )
    return title_ids + [page.pk for page in content_hits]


def search_pages(tree: PageTree, query: str, page_number: str | None) -> PaginatorPage:
    needle = normalize_search_text(query)
    results = Paginator(find_page_ids(tree=tree, needle=needle), RESULTS_PER_PAGE).get_page(page_number)
    texts = dict(Page.objects.filter(pk__in=list(results.object_list)).order_by().values_list("pk", "search_text"))
    results.object_list = [
        SearchResult(
            page=tree.pages[pk],
            path=tree.ancestors(tree.pages[pk]),
            snippet=build_snippet(text=texts.get(pk, ""), needle=needle),
        )
        for pk in results.object_list
    ]
    return results
