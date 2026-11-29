import json
from pathlib import Path

from indic_ocr import store


def make_output(tmp_path, text, passed=True, name="out"):
    out = tmp_path / name
    out.mkdir()
    sel = {"engine": "tesseract", "tier": 1, "gate": {"passed": passed}}
    page = {"page": 1, "width": 10, "height": 10, "text": text,
            "lines": [{"text": text, "box": [0, 0, 5, 5], "conf": 90.0, "engine": "tesseract", "tier": 1}],
            "regions": [{"selected": sel}]}
    (out / "page-0001.json").write_text(json.dumps(page, ensure_ascii=False), encoding="utf-8")
    return out


def test_import_search_and_selection(tmp_path):
    src = tmp_path / "doc.png"
    src.write_bytes(b"x")
    db = store.connect(tmp_path / "t.db")
    store.import_run(db, src, make_output(tmp_path, "भारत देश", passed=False, name="a"))
    assert store.selected_pages(db)[0][5] == 1  # needs review
    store.import_run(db, src, make_output(tmp_path, "भारत एक देश", name="b"))
    rows = store.selected_pages(db)
    assert len(rows) == 1 and rows[0][5] == 0 and rows[0][6] == "भारत एक देश"
    assert store.search(db, "एक")
    assert not store.search(db, "देश है")  # phrase not present
    assert db.execute("SELECT count(*) FROM documents").fetchone()[0] == 1
    assert db.execute("SELECT count(*) FROM pages").fetchone()[0] == 2


def test_normalise_strips_joiners():
    assert store.normalise("क\u200dष") == "कष"


def test_export_jsonl(tmp_path):
    src = tmp_path / "d.png"
    src.write_bytes(b"y")
    db = store.connect(tmp_path / "t.db")
    store.import_run(db, src, make_output(tmp_path, "hello"))
    out = tmp_path / "o.jsonl"
    store.export_jsonl(db, out)
    assert json.loads(out.read_text())["text"] == "hello"
