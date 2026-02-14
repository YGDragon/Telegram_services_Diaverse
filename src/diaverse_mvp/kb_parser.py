from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List


@dataclass(frozen=True)
class KBSection:
    slug: str
    title: str
    content: str


_H2 = re.compile(r"^##\s+(?P<title>.+?)\s*$", re.MULTILINE)


def _slugify(title: str) -> str:
    # Simple, deterministic slug (ASCII-safe is not required for Postgres UNIQUE text).
    slug = title.strip().lower()
    slug = re.sub(r"\s+", "-", slug)
    slug = re.sub(r"[^a-z0-9а-яё\-]+", "", slug, flags=re.IGNORECASE)
    slug = re.sub(r"-{2,}", "-", slug).strip("-")
    return slug or "section"


def parse_kb_markdown(md: str) -> List[KBSection]:
    matches = list(_H2.finditer(md))
    sections: List[KBSection] = []
    for i, m in enumerate(matches):
        title = m.group("title").strip()
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(md)
        content = md[start:end].strip()
        sections.append(KBSection(slug=_slugify(title), title=title, content=content))
    return sections
