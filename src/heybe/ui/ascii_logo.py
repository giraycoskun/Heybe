"""ASCII-art rendering of the Heybe Kilim logo for the TUI background."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from rich.containers import Lines
    from rich.text import Text

BLUE_CHAR = "."
RED_CHAR = "%"
CREAM_CHAR = "@"

LOGO_ROWS: tuple[str, ...] = (
    "%%%%%%%%%%%%%%%%%%%%%%      %%%%%%%%%%%%%%%%%%%%%%",
    "%%%@@@%%%%@@@%%%%@@@%%%    %%%@@@%%%%@@@%%%%@@@%%%",
    "%%%%%%%%%%%%%%%%%%%%%%%....%%%%%%%%%%%%%%%%%%%%%%%",
    "..................................................",
    ".......................    .......................",
    ".....@@@@@@.............    .......................",
    ".....@@@@@@@@@..........    .......................",
    "........@@@@@@..........    .......................",
    "...........@@@@@@........   .......................",
    "..............@@@@@......  ........................",
    "............@@@@@@........  ........................",
    ".........@@@@@@...........  ........................",
    "......@@@@@@@@@...........  .....@@@@@@@@@@@@@@@@@....",
    ".......@@@@@..............  .....@@@@@@@@@@@@@@@@.....",
    "......................      ......................",
    "....  .... .....            ..... ....  ....",
    "...  ....  ...              ...  ....  ...",
)

LOGO_CHAR_STYLES: dict[str, str] = {
    BLUE_CHAR: "#1b275c",
    RED_CHAR: "#3a1a18",
    CREAM_CHAR: "#463e26",
}


def logo_ascii_text() -> str:
    """Return the logo rows centered into a rectangular text block."""

    width = max(len(row) for row in LOGO_ROWS)
    return "\n".join(row.center(width) for row in LOGO_ROWS)


def _line_cells(line: Any) -> list[tuple[str, Any]]:
    plain = line.plain
    styles: list[Any] = [None] * len(plain)
    for span in line.spans:
        for index in range(max(0, span.start), min(len(plain), span.end)):
            styles[index] = span.style
    return [(char, styles[index]) for index, char in enumerate(plain)]


def _wrap_overlay(overlay: Text, width: int) -> tuple[Lines, int]:
    from rich.console import Console

    horizontal_padding = 1 if width >= 4 else 0
    wrap_width = max(1, width - horizontal_padding * 2)
    wrapped = overlay.wrap(Console(width=wrap_width), wrap_width, overflow="fold")
    return wrapped, horizontal_padding


def canvas_content_height(overlay: Text, *, width: int) -> int:
    """Return the number of rows needed to show all wrapped overlay text."""

    wrapped, _ = _wrap_overlay(overlay, max(1, width))
    return max(1, len(wrapped) + 2)


def compose_logo_canvas(overlay: Text, *, width: int, height: int) -> Text:
    """Compose command text over the dim ASCII Kilim logo."""

    from rich.text import Text

    canvas_width = max(1, width)
    canvas_height = max(1, height)
    grid: list[list[tuple[str, Any]]] = [
        [(" ", None) for _ in range(canvas_width)] for _ in range(canvas_height)
    ]

    logo_rows = logo_ascii_text().splitlines()
    logo_width = max(len(row) for row in logo_rows)
    if logo_width > canvas_width:
        crop_left = (logo_width - canvas_width) // 2
        logo_rows = [row[crop_left : crop_left + canvas_width] for row in logo_rows]
        logo_width = canvas_width
    if len(logo_rows) > canvas_height:
        crop_top = (len(logo_rows) - canvas_height) // 2
        logo_rows = logo_rows[crop_top : crop_top + canvas_height]
    left = max(0, (canvas_width - logo_width) // 2)
    top = max(0, (canvas_height - len(logo_rows)) // 2)
    for row_index, row in enumerate(logo_rows):
        canvas_y = top + row_index
        if canvas_y >= canvas_height:
            break
        for col_index, char in enumerate(row):
            canvas_x = left + col_index
            if canvas_x >= canvas_width or char == " ":
                continue
            grid[canvas_y][canvas_x] = (char, LOGO_CHAR_STYLES.get(char))

    wrapped, horizontal_padding = _wrap_overlay(overlay, canvas_width)
    for line_index, line in enumerate(wrapped):
        canvas_y = 1 + line_index
        if canvas_y >= canvas_height:
            break
        for col_index, (char, style) in enumerate(_line_cells(line)):
            canvas_x = horizontal_padding + col_index
            if canvas_x >= canvas_width:
                break
            grid[canvas_y][canvas_x] = (" ", None) if char == " " else (char, style)

    result = Text()
    for row_index, row in enumerate(grid):
        for char, style in row:
            if style is None:
                result.append(char)
            else:
                result.append(char, style=style)
        if row_index < len(grid) - 1:
            result.append("\n")
    return result
