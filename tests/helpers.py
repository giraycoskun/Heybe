"""Test helper functions."""

from __future__ import annotations

import json
import re
from typing import Any

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def parse_json(result: Any) -> Any:
    return json.loads(result.stdout)


def strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)
