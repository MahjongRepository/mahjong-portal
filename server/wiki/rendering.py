# -*- coding: utf-8 -*-

import html
import re
import secrets
from dataclasses import dataclass
from functools import partial
from html.parser import HTMLParser
from xml.etree.ElementTree import Element

import markdown
import nh3
from django.conf import settings
from django.utils.safestring import SafeString, mark_safe
from markdown.extensions import Extension
from markdown.inlinepatterns import InlineProcessor
from markdown.treeprocessors import Treeprocessor

TILES_NOTATION = r"[0-9mpszx_=-]{1,100}"
TILES_FILE = ".svg?h=40"
TILES_TAG = r"\{\{t:(" + TILES_NOTATION + r")\}\}"

ROW_ID_PREFIX = "term-"
HEADING_ID_PREFIX = "section-"
RESERVED_ID_PREFIXES = (ROW_ID_PREFIX, "wiki-", "bd-")
STASH_PLACEHOLDER = re.compile(r"\x02(?:wzxhzdk:(\d+)|(\d+)|[^\x03]*)\x03")
ENTITY = re.compile(r"&#?\w+;")
HEADING_TAGS = ("h1", "h2", "h3", "h4", "h5", "h6")
TOC_LEVELS = (2, 3)
TABLE_WRAPPER_CLASS = "wiki-table"
BLOCK_TAGS = frozenset(
    {
        "article",
        "aside",
        "blockquote",
        "br",
        "caption",
        "center",
        "dd",
        "details",
        "div",
        "dl",
        "dt",
        "figcaption",
        "figure",
        "footer",
        "header",
        "hgroup",
        "hr",
        "li",
        "nav",
        "ol",
        "p",
        "pre",
        "summary",
        "table",
        "td",
        "th",
        "tr",
        "ul",
    }
    | set(HEADING_TAGS)
)

ALLOWED_ATTRIBUTES = {
    **nh3.ALLOWED_ATTRIBUTES,
    "tr": nh3.ALLOWED_ATTRIBUTES["tr"] | {"id"},
    **{tag: nh3.ALLOWED_ATTRIBUTES.get(tag, set()) | {"id"} for tag in HEADING_TAGS},
}


@dataclass(frozen=True)
class Heading:
    level: int
    anchor: str
    text: str


@dataclass(frozen=True)
class TocEntry:
    heading: Heading
    children: list[Heading]


def build_toc(headings: list[Heading]) -> list[TocEntry]:
    entries: list[TocEntry] = []
    for heading in headings:
        if heading.level == TOC_LEVELS[0] or not entries or entries[-1].heading.level != TOC_LEVELS[0]:
            entries.append(TocEntry(heading=heading, children=[]))
        else:
            entries[-1].children.append(heading)
    return entries


@dataclass(frozen=True)
class RenderedPage:
    html: SafeString
    headings: list[Heading]


def build_tiles_url(notation: str) -> str:
    return f"{settings.WIKI_TILES_URL}{notation}{TILES_FILE}"


class TilesProcessor(InlineProcessor):
    def handleMatch(self, m: re.Match[str], data: str) -> tuple[Element, int, int]:
        image = Element("img")
        image.set("src", build_tiles_url(m.group(1)))
        image.set("alt", m.group(1))
        return image, m.start(0), m.end(0)


class TilesExtension(Extension):
    def extendMarkdown(self, md: markdown.Markdown) -> None:
        md.inlinePatterns.register(TilesProcessor(TILES_TAG, md), "wiki_tiles", 175)


def visible_text(md: markdown.Markdown, text: str) -> str:
    def resolve(match: re.Match[str]) -> str:
        if match.group(2):
            return chr(int(match.group(2)))

        stashed = md.htmlStash.rawHtmlBlocks[int(match.group(1))] if match.group(1) else ""
        return html.unescape(stashed) if isinstance(stashed, str) and ENTITY.fullmatch(stashed) else " "

    return STASH_PLACEHOLDER.sub(resolve, text)


def build_anchor(text: str) -> str:
    return re.sub(r"[\W_]+", "-", text.lower()).strip("-")


def build_row_id(first_cell_text: str) -> str | None:
    slug = build_anchor(first_cell_text)
    return f"{ROW_ID_PREFIX}{slug}" if slug else None


class TableRowIdsProcessor(Treeprocessor):
    def __init__(self, md: markdown.Markdown, render_token: str) -> None:
        super().__init__(md)
        self.render_token = render_token

    def run(self, root: Element) -> None:
        used_ids: set[str] = set()
        for row in root.iterfind(".//tbody/tr"):
            first_cell = row.find("td")
            if first_cell is None:
                continue

            row_id = build_row_id(visible_text(self.md, "".join(first_cell.itertext())))
            if row_id is None or row_id in used_ids:
                continue

            used_ids.add(row_id)
            row.set("id", f"{self.render_token}{row_id}")


class TableRowIdsExtension(Extension):
    def __init__(self, render_token: str) -> None:
        super().__init__()
        self.render_token = render_token

    def extendMarkdown(self, md: markdown.Markdown) -> None:
        md.treeprocessors.register(TableRowIdsProcessor(md, self.render_token), "wiki_table_row_ids", 5)


class HeadingIdsProcessor(Treeprocessor):
    def __init__(self, md: markdown.Markdown, render_token: str, headings: list[Heading]) -> None:
        super().__init__(md)
        self.render_token = render_token
        self.headings = headings

    def run(self, root: Element) -> None:
        used_ids = {
            element.get("id").removeprefix(self.render_token)
            for element in root.iter()
            if element.get("id", "").startswith(self.render_token)
        }
        for element in root.iter():
            if element.tag not in HEADING_TAGS:
                continue

            text = " ".join(visible_text(self.md, "".join(element.itertext())).split())
            anchor = build_anchor(text)
            if not anchor:
                continue

            if anchor.startswith(RESERVED_ID_PREFIXES):
                anchor = f"{HEADING_ID_PREFIX}{anchor}"

            unique = anchor
            counter = 1
            while unique in used_ids:
                counter += 1
                unique = f"{anchor}-{counter}"

            used_ids.add(unique)
            element.set("id", f"{self.render_token}{unique}")
            level = int(element.tag[1])
            if level in TOC_LEVELS:
                self.headings.append(Heading(level=level, anchor=unique, text=text))


class HeadingIdsExtension(Extension):
    def __init__(self, render_token: str, headings: list[Heading]) -> None:
        super().__init__()
        self.render_token = render_token
        self.headings = headings

    def extendMarkdown(self, md: markdown.Markdown) -> None:
        md.treeprocessors.register(HeadingIdsProcessor(md, self.render_token, self.headings), "wiki_heading_ids", 4)


def filter_attribute(render_token: str, tag: str, attribute: str, value: str) -> str | None:
    if tag == "img" and attribute == "src":
        is_tiles = re.fullmatch(re.escape(settings.WIKI_TILES_URL) + TILES_NOTATION + re.escape(TILES_FILE), value)
        return value if is_tiles else None

    if attribute == "id":
        return value.removeprefix(render_token) if value.startswith(render_token) else None

    return value


def render_page(text: str) -> RenderedPage:
    render_token = secrets.token_hex(16)
    headings: list[Heading] = []
    extensions = [
        "tables",
        "fenced_code",
        "sane_lists",
        TilesExtension(),
        TableRowIdsExtension(render_token),
        HeadingIdsExtension(render_token, headings),
    ]
    html = markdown.markdown(text, extensions=extensions)
    cleaned = nh3.clean(
        html,
        attributes=ALLOWED_ATTRIBUTES,
        attribute_filter=partial(filter_attribute, render_token),
        link_rel="noopener noreferrer nofollow ugc",
    )
    return RenderedPage(html=mark_safe(wrap_tables(cleaned)), headings=headings)


def wrap_tables(html: str) -> str:
    opened = re.sub(r"<table\b", '<div class="' + TABLE_WRAPPER_CLASS + '"><table', html)
    return opened.replace("</table>", "</table></div>")


def render_markdown(text: str) -> SafeString:
    return render_page(text).html


class TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in BLOCK_TAGS:
            self.parts.append(" ")
        elif tag == "img":
            self.parts.append(dict(attrs).get("alt") or "")

    def handle_endtag(self, tag: str) -> None:
        if tag in BLOCK_TAGS:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def page_text(text: str) -> str:
    extractor = TextExtractor()
    extractor.feed(render_page(text).html)
    extractor.close()
    return " ".join("".join(extractor.parts).split())
