# -*- coding: utf-8 -*-

import unicodedata
from dataclasses import dataclass

from django.core.paginator import Page as PaginatorPage
from django.core.paginator import Paginator
from django.db.models import OuterRef, Subquery

from wiki.models import Page, PageRevision, normalize_search_text
from wiki.navigation import PageTree
from wiki.rendering import page_text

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


def fold_with_offsets(text: str) -> tuple[str, list[int]]:
    folded: list[str] = []
    offsets: list[int] = []
    for index, char in enumerate(text):
        for folded_char in char.casefold().replace("ё", "е"):
            folded.append(folded_char)
            offsets.append(index)

    return "".join(folded), offsets


def build_snippet(content: str, query: str) -> Snippet | None:
    text = " ".join(unicodedata.normalize("NFKC", page_text(content)).split())
    needle = normalize_search_text(query)
    folded, offsets = fold_with_offsets(text)
    found = folded.find(needle)
    if not needle or found < 0:
        return None

    index = offsets[found]
    match_end = offsets[found + len(needle) - 1] + 1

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


def find_page_ids(tree: PageTree, query: str) -> list[int]:
    needle = normalize_search_text(query)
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
    results = Paginator(find_page_ids(tree=tree, query=query), RESULTS_PER_PAGE).get_page(page_number)
    latest_content = PageRevision.objects.filter(page=OuterRef("pk")).order_by("-number").values("content")[:1]
    contents = dict(
        Page.objects.filter(pk__in=list(results.object_list))
        .order_by()
        .annotate(content=Subquery(latest_content))
        .values_list("pk", "content")
    )
    results.object_list = [
        SearchResult(
            page=tree.pages[pk],
            path=tree.ancestors(tree.pages[pk]),
            snippet=build_snippet(contents.get(pk) or "", query),
        )
        for pk in results.object_list
    ]
    return results
