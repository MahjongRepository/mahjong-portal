# -*- coding: utf-8 -*-

import re
from dataclasses import dataclass

from django.templatetags.static import static
from django.utils.html import format_html, format_html_join
from django.utils.safestring import SafeString

TILES_FILE = "img/tiles.svg"
TILES_NOTATION = r"[0-9mpszx_=-]{1,100}"
MAX_TILES_IN_ROW = 40

TILE_WIDTH = 30
TILE_HEIGHT = 40
TILE_SPACING = 1
GAP_WIDTH = 12

SIDEWAYS = "-"
ADDED = "="
GAP = "_"
BACK = "back"

MARK_AFTER_SUIT = re.compile(r"([mpsz])([-=])")
GROUP = re.compile(r"((?:[0-9][-=]?)+)([mps])|((?:[1-7][-=]?)+)(z)|([x_])")
RANK = re.compile(r"([0-9])([-=]?)")


@dataclass(frozen=True)
class Tile:
    symbol: str
    mark: str = ""


def parse_tiles(notation: str) -> list[Tile] | None:
    """Read ronin's notation: mpsz, "x" face down, "_" a gap, "-" a sideways tile, "=" a tile on top of that one.

    A mark follows its tile: right after the number, or after the suit letter for the last number.
    """
    notation = MARK_AFTER_SUIT.sub(r"\2\1", notation)
    if re.fullmatch(rf"(?:{GROUP.pattern})+", notation) is None:
        return None

    tiles: list[Tile] = []
    for group in GROUP.finditer(notation):
        ranks, suit = group[1] or group[3], group[2] or group[4]
        if ranks is None:
            tiles.append(Tile(GAP if group[5] == GAP else BACK))
            continue

        for rank, mark in RANK.findall(ranks):
            if mark == ADDED and (not tiles or tiles[-1].mark != SIDEWAYS):
                return None

            tiles.append(Tile(symbol=f"{rank}{suit}", mark=mark))

    count = sum(tile.symbol != GAP for tile in tiles)
    return tiles if 0 < count <= MAX_TILES_IN_ROW else None


def draw_tiles(notation: str, tiles: list[Tile]) -> SafeString:
    """Draw the row like ronin's /api/tiles, with every tile taken from one shared static file."""
    row_height = TILE_HEIGHT
    if any(tile.mark == ADDED for tile in tiles):
        row_height = 2 * TILE_WIDTH + TILE_SPACING

    x = 0
    spacing = 0
    places: list[tuple[str, SafeString]] = []
    for tile in tiles:
        if tile.symbol == GAP:
            x += GAP_WIDTH
            continue

        if tile.mark == ADDED:
            place = format_html('transform="translate({} 0) rotate(90)"', x)
        elif tile.mark == SIDEWAYS:
            x += spacing + TILE_HEIGHT
            place = format_html('transform="translate({} {}) rotate(90)"', x, row_height - TILE_WIDTH)
        else:
            place = format_html('x="{}" y="{}"', x + spacing, row_height - TILE_HEIGHT)
            x += spacing + TILE_WIDTH

        spacing = TILE_SPACING
        places.append((tile.symbol, place))

    url = static(TILES_FILE)
    return format_html(
        '<svg class="wiki-tiles" width="{0}" height="{1}" viewBox="0 0 {0} {1}" role="img" aria-label="{2}">{3}</svg>',
        x,
        row_height,
        notation,
        format_html_join(
            "",
            '<use href="{}#t-{}" {} width="{}" height="{}"/>',
            ((url, symbol, place, TILE_WIDTH, TILE_HEIGHT) for symbol, place in places),
        ),
    )
