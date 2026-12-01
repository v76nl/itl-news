import csv
import os
from typing import Any, Callable, Dict, Iterable, List, Optional, TextIO


def atomic_write(path: str, write: Callable[[TextIO], None], encoding: str = "utf-8", newline: Optional[str] = None) -> None:
    """一時ファイルに書き終えてから置き換え、書き出しの途中で止まっても壊れたファイルが残らないようにする。"""
    parent_dir = os.path.dirname(path)
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w", encoding=encoding, newline=newline) as f:
        write(f)
    os.replace(tmp_path, path)


def write_csv(
    path: str,
    fieldnames: List[str],
    rows: Iterable[Dict[str, Any]],
    encoding: str = "utf-8",
    extrasaction: str = "raise",
) -> None:
    def write(f: TextIO) -> None:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction=extrasaction)
        writer.writeheader()
        writer.writerows(rows)

    atomic_write(path, write, encoding=encoding, newline="")
