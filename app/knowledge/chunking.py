"""Split the Markdown knowledge base into one chunk per numbered section.

Each guide uses numbered headings (## 4. Title, ### 4.2 Title). Every heading
that has its own text becomes one chunk, so an answer can cite "§4.2".
A heading with no text of its own (like "4. Troubleshooting Specific Issues",
which only holds 4.1 to 4.4) is skipped, and its title is kept as context for
the subsections below it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

HEADING = re.compile(r"^(#{1,3})\s+(.+?)\s*$")
NUMBERED = re.compile(r"^(\d+(?:\.\d+)*)\.?\s+(.+)$")


@dataclass
class Chunk:
    id: str
    doc_id: str
    doc_title: str
    section: str
    section_title: str
    parent_title: str
    body: str
    source_file: str

    @property
    def text(self) -> str:
        """The text Pinecone embeds and the agent reads: titles plus body."""
        heading = f"Section {self.section}: {self.section_title}"
        if self.parent_title:
            heading = f"{self.parent_title} > {heading}"
        return f"{self.doc_title}\n{heading}\n{self.body}"

    @property
    def citation(self) -> str:
        return f"{self.doc_title} §{self.section} ({self.section_title})"

    def to_record(self, text_field: str = "chunk_text") -> dict:
        return {
            "_id": self.id,
            text_field: self.text,
            "doc_id": self.doc_id,
            "doc_title": self.doc_title,
            "section": self.section,
            "section_title": self.section_title,
            "source_file": self.source_file,
        }


def short_title(h1: str) -> str:
    """'Comprehensive IT User Support Guide: WiFi & Network Troubleshooting'
    becomes 'WiFi & Network Troubleshooting'."""
    return h1.split(":", 1)[1].strip() if ":" in h1 else h1.strip()


def chunk_markdown(text: str, source_file: str) -> list[Chunk]:
    doc_id = Path(source_file).stem
    doc_title = doc_id
    chunks: list[Chunk] = []
    current: dict | None = None
    parents: dict[str, str] = {}  # top-level number -> title, e.g. "4" -> "Troubleshooting Specific Issues"

    def flush() -> None:
        if current is None:
            return
        body = "\n".join(current["lines"]).strip()
        body = re.sub(r"\n{3,}", "\n\n", body)
        if not body:
            return
        top = current["section"].split(".")[0]
        parent = parents.get(top, "") if "." in current["section"] else ""
        chunks.append(
            Chunk(
                id=f"{doc_id}-{current['section']}",
                doc_id=doc_id,
                doc_title=doc_title,
                section=current["section"],
                section_title=current["title"],
                parent_title=parent,
                body=body,
                source_file=Path(source_file).name,
            )
        )

    for raw in text.splitlines():
        line = raw.rstrip()
        m = HEADING.match(line)
        if m:
            level, title = len(m.group(1)), m.group(2)
            if level == 1:
                doc_title = short_title(title)
                continue
            n = NUMBERED.match(title)
            if n:
                flush()
                number, name = n.group(1), n.group(2).strip()
                if "." not in number:
                    parents[number] = name
                current = {"section": number, "title": name, "lines": []}
                continue
        if current is not None:
            current["lines"].append(line)
        # Text before the first numbered heading (title, source note) is skipped.

    flush()
    return chunks


def load_kb(kb_dir: Path) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted(Path(kb_dir).glob("*.md")):
        if path.name.lower() == "readme.md":
            continue
        chunks.extend(chunk_markdown(path.read_text(encoding="utf-8"), path.name))
    ids = [c.id for c in chunks]
    dupes = {i for i in ids if ids.count(i) > 1}
    if dupes:
        raise ValueError(f"Two sections share the same number: {sorted(dupes)}")
    return chunks
