"""ASCII-art rendering of the Heybe Kilim logo for the TUI background."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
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


def compose_logo_canvas(overlay: Text, *, width: int, height: int) -> Text:
    """Compose command text over the dim ASCII Kilim logo."""

    from rich.console import Console
    from rich.text import Text

    canvas_width = max(width, 54)
    canvas_height = max(height, len(LOGO_ROWS) + 2)
    grid: list[list[tuple[str, Any]]] = [
        [(" ", None) for _ in range(canvas_width)] for _ in range(canvas_height)
    ]
    logo_rows = logo_ascii_text().splitlines()
    logo_width = max(len(row) for row in logo_rows)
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

    wrap_width = max(12, canvas_width - 3)
    wrapped = overlay.wrap(Console(width=wrap_width), wrap_width, overflow="fold")
    overlay_height = len(wrapped) + 2
    if overlay_height > canvas_height:
        grid.extend(
            [
                [(" ", None) for _ in range(canvas_width)]
                for _ in range(overlay_height - canvas_height)
            ]
        )
        canvas_height = overlay_height
    for line_index, line in enumerate(wrapped):
        canvas_y = 1 + line_index
        for col_index, (char, style) in enumerate(_line_cells(line)):
            canvas_x = 1 + col_index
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
