"""Structural and content preservation check for the eight Word copies."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from docx import Document

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "config" / "midtest_demo.json").read_text(encoding="utf-8"))
WORDS = ROOT / "demo_results" / "word"


def tokens(text: str) -> set[str]:
    return {t.casefold() for t in re.findall(r"[\w]{3,}", text, re.UNICODE)}


def main() -> None:
    manifest = json.loads((WORDS / "manifest.json").read_text(encoding="utf-8"))
    assert len(manifest) == 8
    for item in manifest:
        source = ROOT / "artifacts" / "final_real_acceptance" / CONFIG[item["case"]]["snapshot"] / "workspace" / item["source"]
        word = WORDS / item["word"]
        source_bytes, word_bytes = source.read_bytes(), word.read_bytes()
        assert hashlib.sha256(source_bytes).hexdigest() == item["source_sha256"]
        assert hashlib.sha256(word_bytes).hexdigest() == item["word_sha256"]
        doc = Document(word)
        body = "\n".join([p.text for p in doc.paragraphs] +
                         [cell.text for table in doc.tables for row in table.rows for cell in row.cells])
        source_tokens = tokens(source_bytes.decode("utf-8"))
        coverage = len(source_tokens & tokens(body)) / len(source_tokens)
        assert coverage >= 0.97, (item["word"], coverage)
        assert len(body) >= len(source_bytes.decode("utf-8")) * 0.70
        print(f"{item['word']}: {len(doc.paragraphs)} paragraphs, {len(doc.tables)} tables, "
              f"{coverage:.1%} unique-token coverage")


if __name__ == "__main__":
    main()
