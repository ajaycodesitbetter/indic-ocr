"""SQLite storage for OCR runs: documents, per-run page results, lines and full-text search.

Each import is a run. Re-importing a run never overwrites earlier runs: pages are keyed by
(document, page, run) and the newest passing run is the "selected" result for search.
Raw text is stored as produced; the normalised copy (NFC, nukta composed, ZWJ/ZWNJ removed)
is stored beside it and is what the search index uses.
"""

import hashlib
import json
from pathlib import Path
import sqlite3
import time
import unicodedata as ud

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents(
  id INTEGER PRIMARY KEY, sha256 TEXT UNIQUE NOT NULL, name TEXT NOT NULL, added REAL NOT NULL);
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY, started REAL NOT NULL, engine_note TEXT, params TEXT);
CREATE TABLE IF NOT EXISTS pages(
  document_id INTEGER NOT NULL REFERENCES documents(id), page INTEGER NOT NULL,
  run_id INTEGER NOT NULL REFERENCES runs(id), width INTEGER, height INTEGER,
  tier INTEGER, engine TEXT, gate_passed INTEGER, needs_review INTEGER NOT NULL,
  raw_text TEXT NOT NULL, norm_text TEXT NOT NULL,
  PRIMARY KEY(document_id, page, run_id));
CREATE TABLE IF NOT EXISTS lines(
  document_id INTEGER NOT NULL, page INTEGER NOT NULL, run_id INTEGER NOT NULL, position INTEGER NOT NULL,
  text TEXT NOT NULL, x0 INTEGER, y0 INTEGER, x1 INTEGER, y1 INTEGER, conf REAL, engine TEXT, tier INTEGER,
  PRIMARY KEY(document_id, page, run_id, position));
CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(
  norm_text, document_id UNINDEXED, page UNINDEXED, run_id UNINDEXED, tokenize='unicode61');
"""


def normalise(text: str) -> str:
    text = ud.normalize("NFC", text.replace("\u200c", "").replace("\u200d", ""))
    return text


def connect(path) -> sqlite3.Connection:
    db = sqlite3.connect(str(path))
    db.executescript(SCHEMA)
    return db


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _page_flags(page: dict):
    regions = page.get("regions") or []
    selected = [r.get("selected") for r in regions if r.get("selected")]
    gate = [s.get("gate", {}).get("passed") for s in selected]
    routing = page.get("routing") or {}
    failed = routing.get("status") == "failed"
    passed = bool(selected) and all(g is not False for g in gate)
    tier = max((s.get("tier", 0) for s in selected), default=None)
    engine = ",".join(sorted({s.get("engine", "") for s in selected})) or None
    review = failed or not selected or not passed
    return tier, engine, (None if not selected else int(passed)), int(review)


def import_run(db, source: Path, output: Path, note: str = "") -> int:
    """Import page-NNNN.json files from one `indic-ocr run` output directory."""
    pages = sorted(output.glob("page-*.json"))
    if not pages:
        raise ValueError(f"{output}: no page-*.json files")
    sha = _sha256(source) if source.is_file() else hashlib.sha256(str(source).encode()).hexdigest()
    with db:
        db.execute("INSERT OR IGNORE INTO documents(sha256,name,added) VALUES(?,?,?)",
                   (sha, source.name, time.time()))
        doc_id = db.execute("SELECT id FROM documents WHERE sha256=?", (sha,)).fetchone()[0]
        run_id = db.execute("INSERT INTO runs(started,engine_note,params) VALUES(?,?,?)",
                            (time.time(), note, json.dumps({"output": output.name}))).lastrowid
        for path in pages:
            page = json.loads(path.read_text(encoding="utf-8"))
            tier, engine, passed, review = _page_flags(page)
            raw = page.get("text", "")
            norm = normalise(raw)
            db.execute("INSERT OR REPLACE INTO pages VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (doc_id, page["page"], run_id, page.get("width"), page.get("height"),
                        tier, engine, passed, review, raw, norm))
            for position, line in enumerate(page.get("lines", [])):
                box = line.get("box") or [None] * 4
                db.execute("INSERT OR REPLACE INTO lines VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                           (doc_id, page["page"], run_id, position, line["text"], *box,
                            line.get("conf"), line.get("engine"), line.get("tier")))
            db.execute("INSERT INTO search(norm_text,document_id,page,run_id) VALUES(?,?,?,?)",
                       (norm, doc_id, page["page"], run_id))
    return run_id


def selected_pages(db, document_id=None):
    """Newest run per page, preferring runs whose gate passed."""
    sql = """SELECT p.document_id, p.page, p.run_id, p.tier, p.engine, p.needs_review, p.raw_text
             FROM pages p WHERE p.run_id = (
               SELECT run_id FROM pages q WHERE q.document_id=p.document_id AND q.page=p.page
               ORDER BY q.needs_review ASC, q.run_id DESC LIMIT 1)"""
    args = ()
    if document_id is not None:
        sql += " AND p.document_id=?"
        args = (document_id,)
    return db.execute(sql + " ORDER BY p.document_id, p.page", args).fetchall()


def search(db, query: str, limit: int = 10):
    chosen = {(d, p, r) for d, p, r, *_ in selected_pages(db)}
    terms = normalise(query).replace('"', " ")
    rows = db.execute(
        "SELECT s.document_id, s.page, s.run_id, snippet(search,0,'[',']','...',12), d.name "
        "FROM search s JOIN documents d ON d.id=s.document_id WHERE search MATCH ? ORDER BY rank",
        ('"' + terms + '"',)).fetchall()
    return [r for r in rows if (r[0], r[1], r[2]) in chosen][:limit]


def export_jsonl(db, out):
    with Path(out).open("w", encoding="utf-8") as handle:
        for doc, page, run, tier, engine, review, raw in selected_pages(db):
            name = db.execute("SELECT name FROM documents WHERE id=?", (doc,)).fetchone()[0]
            handle.write(json.dumps({"document": name, "page": page, "run": run, "tier": tier,
                                     "engine": engine, "needs_review": bool(review),
                                     "text": raw}, ensure_ascii=False) + "\n")
