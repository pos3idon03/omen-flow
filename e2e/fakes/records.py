"""What the stand-ins got, in order."""

import itertools
import json
import time
from typing import Any


class Records:
    def __init__(self) -> None:
        self._all: list[tuple[dict[str, Any], str]] = []
        self._numbers = itertools.count(1)

    def add(self, service: str, name: str, data: dict[str, Any]) -> None:
        record = {"n": next(self._numbers), "at": time.time(), "service": service, "name": name, **data}
        self._all.append((record, json.dumps(data, ensure_ascii=False)))

    def find(self, service: str | None, name: str | None, has: list[str]) -> list[dict[str, Any]]:
        return [
            record for record, text in self._all
            if service in (None, record["service"]) and name in (None, record["name"]) and all(h in text for h in has)
        ]


records = Records()
