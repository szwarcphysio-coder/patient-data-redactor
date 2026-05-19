#!/usr/bin/env python3
import json
import re
import sys
from pathlib import Path

import fitz

PATTERNS = {
    "PESEL": r"(?<!\d)\d{2}(?:0[1-9]|1[0-2]|2[1-9]|3[0-2])(?:0[1-9]|[12]\d|3[01])\d{5}(?!\d)",
    "NIP": r"(?<!\d)\d{3}[- ]?\d{3}[- ]?\d{2}[- ]?\d{2}(?!\d)",
    "telefon": r"(?<!\d)(\+48[\s-]?)?\d{3}[\s-]?\d{3}[\s-]?\d{3}(?!\d)",
    "email": r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b",
    "kod_pocztowy": r"(?<!\d)\d{2}-\d{3}(?!\d)",
}


def emit(event):
    sys.stdout.write(json.dumps(event, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def build_regex(extra_phrases):
    compiled = [(name, re.compile(pat, re.IGNORECASE)) for name, pat in PATTERNS.items()]
    for phrase in extra_phrases:
        phrase = phrase.strip()
        if phrase:
            compiled.append(("custom", re.compile(re.escape(phrase), re.IGNORECASE)))
    return compiled


def redact_pdf(src, dst, patterns, preview):
    doc = fitz.open(str(src))
    hits = {}
    for page in doc:
        full_text = page.get_text()
        for name, pattern in patterns:
            for m in pattern.finditer(full_text):
                matched = m.group()
                areas = page.search_for(matched, quads=False)
                for rect in areas:
                    hits.setdefault(name, []).append(matched)
                    if not preview:
                        page.add_redact_annot(rect, fill=(0, 0, 0))
        if not preview:
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE)
    if not preview:
        doc.save(str(dst), garbage=4, deflate=True)
    doc.close()
    return hits


def main():
    payload = json.loads(sys.stdin.read())
    folder = Path(payload["folder"])
    phrases = payload.get("phrases", [])
    preview = bool(payload.get("preview", True))

    if not folder.is_dir():
        emit({"type": "error", "message": f"Nie ma takiego folderu: {folder}"})
        return

    patterns = build_regex(phrases)
    files = sorted(folder.glob("*.pdf"))
    files = [f for f in files if not f.stem.endswith("_redacted")]

    emit({"type": "start", "mode": "preview" if preview else "redact", "count": len(files)})

    if not files:
        emit({"type": "done"})
        return

    redacted_dir = folder / "redacted"
    if not preview:
        redacted_dir.mkdir(exist_ok=True)

    for src in files:
        dst = redacted_dir / f"{src.stem}_redacted.pdf"
        try:
            hits = redact_pdf(src, dst, patterns, preview)
            summary = {cat: {"count": len(vals), "samples": list(dict.fromkeys(vals))[:3]}
                       for cat, vals in hits.items()}
            emit({
                "type": "file",
                "name": src.name,
                "hits": summary,
                "output": dst.name if not preview else None,
            })
        except Exception as e:
            emit({"type": "file_error", "name": src.name, "error": str(e)})

    emit({"type": "done"})


if __name__ == "__main__":
    main()
