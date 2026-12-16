"""Python object -> JSON string, ready for ObjectScript to Write straight into HTTP.

One job only: keep JSON assembly out of ObjectScript.
"""

from __future__ import annotations

import json


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)
