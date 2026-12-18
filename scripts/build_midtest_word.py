"""Convert retained core Markdown deliverables into readable Word copies.

Run with the bundled document Python runtime. The immutable HKGAI snapshots
remain the source of truth; the generated DOCX files are presentation copies.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads((ROOT / "config" / "midtest_demo.json").read_text(encoding="utf-8"))
SNAPSHOTS = ROOT / "artifacts" / "final_real_acceptance"
OUTPUT = ROOT / "demo_results" / "word"
SOURCES = {
    "1-1": [("artifacts/USAGE.md", "Meeting Room Booking User Guide")],
    "1-2": [("artifacts/dashboard_guide.md", "Room Usage Dashboard Guide")],
    "2-1": [("artifacts/hkust_ai_news_report.md", "HKUST AI News Report")],
    "2-2": [("artifacts/ai_writing_detector_factcheck.md", "AI Writing Detector Fact Check")],
    "3-1": [
        ("artifacts/allocation_proposal.md", "Investment Allocation Proposal"),
        ("artifacts/client_introduction.md", "Investment Client Introduction"),
        ("artifacts/risk_assessment.md", "Investment Risk Assessment"),
        ("artifacts/us_market_research_brief.md", "US Market Research Brief"),
    ],
}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def clean_inline(value: str) -> str:
    value = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", value)
    value = re.sub(r"(?<!\w)(?:\*\*|__)(.*?)(?:\*\*|__)", r"\1", value)
    value = re.sub(r"(?<!\w)[*_]([^*_]+)[*_]", r"\1", value)
    value = value.replace("`", "")
    return value.strip()


def set_cell_shading(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shade = OxmlElement("w:shd")
    shade.set(qn("w:fill"), fill)
    tc_pr.append(shade)


def add_table(doc: Document, lines: list[str]) -> None:
    rows = [[clean_inline(part) for part in line.strip().strip("|").split("|")]
            for line in lines]
    rows = [row for row in rows if not all(re.fullmatch(r"\s*:?-{2,}:?\s*", c)
                                            for c in row)]
    if not rows:
        return
    columns = max(len(row) for row in rows)
    table = doc.add_table(rows=len(rows), cols=columns)
    table.style = "Table Grid"
    table.autofit = True
    for i, row in enumerate(rows):
        for j in range(columns):
            cell = table.cell(i, j)
            cell.text = row[j] if j < len(row) else ""
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            if i == 0:
                set_cell_shading(cell, "DCE8F3")
            for para in cell.paragraphs:
                para.paragraph_format.space_after = Pt(2)
                for run in para.runs:
                    run.font.size = Pt(8.5)
                    if i == 0:
                        run.bold = True
    doc.add_paragraph().paragraph_format.space_after = Pt(0)


def convert(text: str, title: str) -> Document:
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.top_margin = section.bottom_margin = Cm(2)
    section.left_margin = section.right_margin = Cm(2.1)
    styles = doc.styles
    normal = styles["Normal"]
    normal.font.name = "Aptos"
    normal.font.size = Pt(10)
    normal.font.color.rgb = RGBColor(25, 35, 45)
    normal.paragraph_format.space_after = Pt(6)
    for key, size in (("Title", 19), ("Heading 1", 14), ("Heading 2", 12), ("Heading 3", 10.5)):
        style = styles[key]
        style.font.name = "Aptos Display"
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = RGBColor(0, 0, 0)
        style.paragraph_format.space_before = Pt(13)
        style.paragraph_format.space_after = Pt(6)
        style.paragraph_format.keep_with_next = True
    doc.add_paragraph(title, style="Title")
    doc.core_properties.title = title
    lines = text.splitlines()
    in_code = False
    i = 0
    while i < len(lines):
        raw = lines[i]
        line = raw.strip()
        if line.startswith("```") or line.startswith("~~~"):
            in_code = not in_code
            i += 1
            continue
        if in_code:
            para = doc.add_paragraph()
            para.paragraph_format.space_after = Pt(0)
            run = para.add_run(raw or " ")
            run.font.name = "Consolas"
            run.font.size = Pt(8.5)
            i += 1
            continue
        if not line or re.fullmatch(r"[-*_]{3,}", line):
            i += 1
            continue
        if line.startswith("|"):
            group = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                group.append(lines[i])
                i += 1
            add_table(doc, group)
            continue
        heading = re.match(r"^(#{1,6})\s+(.+)$", line)
        if heading:
            content = clean_inline(heading.group(2))
            if content.casefold() != title.casefold():
                doc.add_paragraph(content, style=f"Heading {min(len(heading.group(1)), 3)}")
            i += 1
            continue
        bullet = re.match(r"^[-*+]\s+(.+)$", line)
        numbered = re.match(r"^\d+[.)]\s+(.+)$", line)
        if bullet or numbered:
            doc.add_paragraph(clean_inline((bullet or numbered).group(1)),
                              style="List Bullet" if bullet else "List Number")
        elif line.startswith(">"):
            para = doc.add_paragraph(clean_inline(line.lstrip("> ")))
            para.paragraph_format.left_indent = Cm(0.5)
            for run in para.runs:
                run.italic = True
        else:
            doc.add_paragraph(clean_inline(raw))
        i += 1
    return doc


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    manifest = []
    for key, documents in SOURCES.items():
        snapshot = SNAPSHOTS / CONFIG[key]["snapshot"]
        index = json.loads((snapshot / "workspace_index.json").read_text(encoding="utf-8"))
        for source_name, title in documents:
            source = (snapshot / "workspace" / source_name).resolve()
            if not source.is_relative_to((snapshot / "workspace").resolve()):
                raise ValueError(source_name)
            content = source.read_bytes()
            expected = index["new_or_changed"][source_name]
            if sha(content) != expected:
                raise ValueError(f"Source changed: {key} {source_name}")
            output_name = f"s{key.replace('-', 't')}_{Path(source_name).stem}.docx"
            target = OUTPUT / output_name
            doc = convert(content.decode("utf-8"), title)
            doc.save(target)
            manifest.append({"case": key, "source": source_name, "source_sha256": expected,
                             "word": output_name, "word_sha256": sha(target.read_bytes()),
                             "title": title})
            print(f"{key} {source_name} -> {output_name} ({target.stat().st_size} bytes)")
    with (OUTPUT / "manifest.json").open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
