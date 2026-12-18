"""A small deterministic TOML writer and atomic text file helpers."""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

_BARE_KEY_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _format_key(key: str) -> str:
    if _BARE_KEY_RE.match(key):
        return key
    return json.dumps(key, ensure_ascii=False)


def _format_scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value != value:
            raise ValueError("TOML cannot represent NaN")
        if value in (float("inf"), float("-inf")):
            raise ValueError("TOML cannot represent infinity")
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_format_scalar(item) for item in value) + "]"
    if isinstance(value, Mapping):
        items = ", ".join(
            f"{_format_key(str(k))} = {_format_scalar(v)}"
            for k, v in sorted(value.items(), key=lambda item: str(item[0]))
            if v is not None
        )
        return "{ " + items + " }" if items else "{}"
    raise TypeError(f"Unsupported TOML value type: {type(value).__name__}")


def _is_table(value: Any) -> bool:
    return isinstance(value, Mapping)


def _is_array_of_tables(value: Any) -> bool:
    return (
        isinstance(value, (list, tuple))
        and bool(value)
        and all(isinstance(item, Mapping) for item in value)
    )


def _render_table(
    data: Mapping[str, Any],
    path: Sequence[str],
    *,
    header: bool,
) -> list[str]:
    lines: list[str] = []
    scalar_items = [
        (str(k), v)
        for k, v in data.items()
        if v is not None and not _is_table(v) and not _is_array_of_tables(v)
    ]
    table_items = [(str(k), v) for k, v in data.items() if v is not None and _is_table(v)]
    array_table_items = [
        (str(k), v) for k, v in data.items() if v is not None and _is_array_of_tables(v)
    ]

    if path:
        if lines:
            lines.append("")
        lines.append("[" + ".".join(_format_key(part) for part in path) + "]")
    for key, value in sorted(scalar_items, key=lambda item: item[0]):
        lines.append(f"{_format_key(key)} = {_format_scalar(value)}")
    for key, value in sorted(table_items, key=lambda item: item[0]):
        child_path = [*path, key]
        child_lines = _render_table(value, child_path, header=True)
        if lines and lines[-1] != "":
            lines.append("")
        lines.extend(child_lines)
    for key, value in sorted(array_table_items, key=lambda item: item[0]):
        for entry in value:
            if lines and lines[-1] != "":
                lines.append("")
            lines.append("[[" + ".".join(_format_key(part) for part in [*path, key]) + "]]")
            for sub_key, sub_value in sorted(entry.items(), key=lambda item: str(item[0])):
                if sub_value is None:
                    continue
                if _is_table(sub_value) or _is_array_of_tables(sub_value):
                    raise TypeError("Nested tables inside arrays of tables are not supported")
                lines.append(f"{_format_key(str(sub_key))} = {_format_scalar(sub_value)}")
    return lines


def dumps_toml(data: Mapping[str, Any]) -> str:
    """Serialize a mapping to deterministic TOML text."""

    lines = _render_table(data, [], header=False)
    text = "\n".join(lines).strip()
    return text + "\n" if text else ""


def atomic_write_text(path: Path, content: str, *, mode: int | None = None) -> None:
    """Atomically write UTF-8 text to ``path`` using a temp file and replace."""

    path = path.expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    if mode is None:
        mode = (path.stat().st_mode & 0o777) if path.exists() else 0o644
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
