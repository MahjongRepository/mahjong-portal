# -*- coding: utf-8 -*-

import html
import re
import secrets
from dataclasses import dataclass
from functools import lru_cache, partial
from html.parser import HTMLParser
from xml.etree.ElementTree import Element

import markdown
import nh3
from django.utils.safestring import SafeString, mark_safe
from markdown.extensions import Extension
from markdown.extensions.tables import TableProcessor
from markdown.inlinepatterns import InlineProcessor, LinkInlineProcessor
from markdown.treeprocessors import Treeprocessor

from wiki.tiles import TILES_NOTATION, draw_tiles, parse_tiles

TILES_TAG = r"\{\{t:(" + TILES_NOTATION + r")\}\}"

ROW_ID_PREFIX = "term-"
HEADING_ID_PREFIX = "section-"
RESERVED_ID_PREFIXES = (ROW_ID_PREFIX, "wiki-", "bd-")
STASH_PLACEHOLDER = re.compile(r"\x02(?:wzxhzdk:(\d+)|(\d+)|[^\x03]*)\x03")
ENTITY = re.compile(r"&#?\w+;")
HEADING_TAGS = ("h1", "h2", "h3", "h4", "h5", "h6")
TOC_LEVELS = (2, 3)
TABLE_WRAPPER_CLASS = "wiki-table"
MAX_LINK_TARGET_LENGTH = 2000
MAX_TABLE_CELLS = 10_000
MAX_TILES = 5000
RENDERED_PAGES_KEPT = 64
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


class TilesProcessor(InlineProcessor):
    """Puts an image that names a drawing in place of the tiles: the drawing itself would not pass the sanitizer."""

    def __init__(self, md: markdown.Markdown, render_token: str, drawings: list[str]) -> None:
        super().__init__(TILES_TAG, md)
        self.render_token = render_token
        self.drawings = drawings
        self.tile_count = 0

    def handleMatch(self, m: re.Match[str], data: str) -> tuple[Element | None, int | None, int | None]:
        tiles = parse_tiles(m.group(1))
        if tiles is None or self.tile_count + len(tiles) > MAX_TILES:
            return None, None, None

        self.tile_count += len(tiles)
        image = Element("img")
        image.set("src", f"{self.render_token}{len(self.drawings)}")
        self.drawings.append(draw_tiles(notation=m.group(1), tiles=tiles))
        return image, m.start(0), m.end(0)


class TilesExtension(Extension):
    def __init__(self, render_token: str, drawings: list[str]) -> None:
        super().__init__()
        self.render_token = render_token
        self.drawings = drawings

    def extendMarkdown(self, md: markdown.Markdown) -> None:
        md.inlinePatterns.register(TilesProcessor(md, self.render_token, self.drawings), "wiki_tiles", 175)


class LinkParser:
    """Finds the text and target of a link without rescanning the whole paragraph for every link.

    Markdown replaces each link it has parsed and starts over on the new string, so its own scan is
    quadratic. Only the text after a link decides where its brackets close, and that text stays the same.
    """

    def __init__(self, processor: LinkInlineProcessor) -> None:
        self.parse_target = processor.getLink
        self.scanned = ""
        self.closing: list[int | None] = [None]

    def get_text(self, data: str, index: int) -> tuple[str, int, bool]:
        rest = data[index:]
        if not self.scanned.endswith(rest):
            self.scanned = rest
            self.closing = find_closing_brackets(rest)

        start = len(self.scanned) - len(rest)
        end = self.closing[start]
        if end is None:
            return rest, len(data), False

        return rest[: end - start], index + end - start + 1, True

    def get_link(self, data: str, index: int) -> tuple[str, str | None, int, bool]:
        """Markdown reports a negative end for some targets with an unclosed quote; reject it to keep the text after."""
        target = data[index : index + MAX_LINK_TARGET_LENGTH]
        href, title, length, handled = self.parse_target(target, 0)
        return href, title, index + length, handled and length > 0


def find_closing_brackets(text: str) -> list[int | None]:
    """For each index, the position of the "]" that closes a "[" standing right before that index."""
    closing: list[int | None] = [None] * (len(text) + 1)
    enclosing: list[int] = []
    for position in range(len(text) - 1, -1, -1):
        if text[position] == "]":
            enclosing.append(position)
        elif text[position] == "[" and enclosing:
            enclosing.pop()

        closing[position] = enclosing[-1] if enclosing else None

    return closing


class LinkParserExtension(Extension):
    def extendMarkdown(self, md: markdown.Markdown) -> None:
        for processor in md.inlinePatterns:
            if isinstance(processor, LinkInlineProcessor):
                parser = LinkParser(processor)
                processor.getText = parser.get_text
                processor.getLink = parser.get_link


class LimitedTableProcessor(TableProcessor):
    """Leaves a table as text once the page has too many cells: every short row is filled up to the header's width."""

    def __init__(self, md: markdown.Markdown) -> None:
        super().__init__(md.parser, {"use_align_attribute": False})
        self.cell_count = 0

    def test(self, parent: Element, block: str) -> bool:
        return super().test(parent, block) and self.cell_count + self.count_cells(block) <= MAX_TABLE_CELLS

    def run(self, parent: Element, blocks: list[str]) -> None:
        self.cell_count += self.count_cells(blocks[0])
        super().run(parent, blocks)

    def count_cells(self, block: str) -> int:
        return len(self.separator) * len(block.split("\n"))


class LimitedSyntaxExtension(Extension):
    """Turns off raw HTML and reference links: the wiki does not use them, and a short text could make a huge page."""

    def extendMarkdown(self, md: markdown.Markdown) -> None:
        md.preprocessors.deregister("html_block")
        md.inlinePatterns.deregister("html")
        md.parser.blockprocessors.deregister("reference")
        for name in ("reference", "image_reference", "short_reference", "short_image_ref"):
            md.inlinePatterns.deregister(name)

        md.parser.blockprocessors.register(LimitedTableProcessor(md), "table", 75)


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
        last_suffixes: dict[str, int] = {}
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
            while unique in used_ids:
                last_suffixes[anchor] = last_suffixes.get(anchor, 1) + 1
                unique = f"{anchor}-{last_suffixes[anchor]}"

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
        return value if value.startswith(render_token) else None

    if attribute == "id":
        return value.removeprefix(render_token) if value.startswith(render_token) else None

    return value


def render_page(text: str) -> RenderedPage:
    render_token = secrets.token_hex(16)
    headings: list[Heading] = []
    drawings: list[str] = []
    extensions = [
        "tables",
        "fenced_code",
        "sane_lists",
        LinkParserExtension(),
        LimitedSyntaxExtension(),
        TilesExtension(render_token, drawings),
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
    drawn = re.sub(rf'<img src="{render_token}(\d+)">', lambda match: drawings[int(match[1])], cleaned)
    return RenderedPage(html=mark_safe(wrap_tables(drawn)), headings=headings)


@lru_cache(maxsize=RENDERED_PAGES_KEPT)
def render_saved_page(text: str) -> RenderedPage:
    return render_page(text)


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
        elif tag == "svg":
            self.parts.append(dict(attrs)["aria-label"])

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
