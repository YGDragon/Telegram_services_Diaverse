from __future__ import annotations

import sys
from pathlib import Path

from .. import db, settings
from ..kb_parser import parse_kb_markdown


def main() -> int:
    kb_path = Path(settings.KB_SOURCE_PATH)
    if not kb_path.exists():
        print(f"KB file not found: {kb_path}", file=sys.stderr)
        return 2

    db.init_db()

    md = kb_path.read_text(encoding="utf-8")
    sections = parse_kb_markdown(md)
    payload = [{"slug": s.slug, "title": s.title, "content": s.content} for s in sections]
    n = db.upsert_kb_sections(payload)
    print(f"KB rebuild done. Upserted sections: {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
