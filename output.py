"""Write scraped rows to CSV and JSON."""

from __future__ import annotations

import csv
import json
import os
from typing import Iterable, Sequence


def write_csv(rows: Iterable[dict], path: str, fields: Sequence[str]) -> None:
    """Write rows to a CSV file with a header row. Missing values stay empty."""
    _make_parent(path)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(fields), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: "" if row.get(key) is None else row.get(key) for key in fields})


def write_json(rows: Iterable[dict], path: str) -> None:
    """Write rows to a JSON file as a list of objects. Missing values are null."""
    _make_parent(path)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(list(rows), f, ensure_ascii=False, indent=2)
        f.write("\n")


def _make_parent(path: str) -> None:
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
