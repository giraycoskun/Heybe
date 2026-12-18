"""Test helper functions."""

from __future__ import annotations

import json
from typing import Any


def parse_json(result: Any) -> Any:
    return json.loads(result.stdout)
