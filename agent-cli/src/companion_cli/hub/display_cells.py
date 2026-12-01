"""Conservative terminal-cell sizing for common wide and combining characters.

Terminal fonts differ, particularly for emoji and ambiguous-width characters;
this deliberately uses only the standard Unicode width and combining data.
"""
from __future__ import annotations

import unicodedata


def cell_width(char: str) -> int:
    if unicodedata.category(char) in {'Mn', 'Me'} or unicodedata.combining(char):
        return 0
    return 2 if unicodedata.east_asian_width(char) in {'W', 'F'} else 1


def cells(text: str) -> int:
    return sum(cell_width(char) for char in text)


def clusters(text: str) -> list[str]:
    result: list[list[str]] = []
    for char in text:
        if cell_width(char) == 0 and result:
            result[-1].append(char)
        else:
            result.append([char])
    return [''.join(group) for group in result]


def prefix_cells(text: str, limit: int) -> str:
    result = []
    used = 0
    for cluster in clusters(text):
        width = cells(cluster)
        if used + width > limit:
            break
        result.append(cluster)
        used += width
    return ''.join(result)


def suffix_cells(text: str, limit: int) -> str:
    result = []
    used = 0
    for cluster in reversed(clusters(text)):
        width = cells(cluster)
        if used + width > limit:
            break
        result.append(cluster)
        used += width
    return ''.join(reversed(result))


def split_cells(text: str, limit: int) -> list[str]:
    if not text:
        return ['']
    result: list[str] = []
    current: list[str] = []
    used = 0
    for cluster in clusters(text):
        width = cells(cluster)
        if used + width > limit and current:
            result.append(''.join(current))
            current, used = [], 0
        # A wide glyph cannot fit into a one-cell area. Replace it rather than
        # let it escape the frame. Normal hub widths are at least 40 cells.
        if width > limit:
            current.append('?')
            used += 1
        else:
            current.append(cluster)
            used += width
    if current:
        result.append(''.join(current))
    return result
