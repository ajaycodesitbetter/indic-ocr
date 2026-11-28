import io
import json
import stat
import warnings
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest
from PIL import Image

from indic_ocr.cli import main
from indic_ocr.dataset import MAX_IMAGE_BYTES, MAX_PIXELS
from indic_ocr.eval import aksharas, evaluate, normalize


def test_akshara_normalization():
    assert aksharas(normalize(" क्ष\tक़  क्\u200dष क्\u200cष ")) == [
        "क्ष", " ", "क़", " ", "क्ष", " ", "क्\u200c", "ष",
    ]
    assert normalize("क़") == normalize("क़")
    assert normalize("। १") != normalize("| 1")


def test_corpus_counts_empty_hypotheses_and_insertions():
    result = evaluate([
        {"reference": "क्ष राम", "hypothesis": "क राम"},
        {"reference": "का", "hypothesis": None},
        {"reference": "", "hypothesis": "अ"},
    ])
    assert result["pages"] == 3
    assert result["failed_pages"] == 1
    assert result["metrics"]["cer"]["edits"] == 5
    assert result["metrics"]["wer"]["edits"] == 3
    assert result["metrics"]["akshara_cer"] == {"edits": 3, "reference_tokens": 5, "rate": 0.6}
    assert evaluate([{"reference": "", "hypothesis": "अ"}])["metrics"]["cer"]["rate"] is None


def test_eval_cli(tmp_path, capsys):
    path = tmp_path / "manifest.jsonl"
    path.write_text('{"reference":"हिन्दी", "hypothesis":"हिन्दी"}\n', encoding="utf-8")
    assert main(["eval", str(path)]) == 0
    assert '"edits": 0' in capsys.readouterr().out


REFERENCES = ["a b c", "abcde", "ab cd", "abcde", "é नम"] + ["राम घर आया"] * 15
ATTRIBUTION = {
    "title": "Synthetic pages", "creators": ["Test author"],
    "source": "Local test fixture", "license": "CC-BY-4.0",
    "changes": "Synthetic transcription", "notices": "Test notice",
}


@pytest.fixture
def corpus(tmp_path):
    archive = tmp_path / "pages.zip"
    mapping = tmp_path / "mapping.json"
    dataset = tmp_path / "dataset"
    pages = [
        {"id": f"p{i:02}", "image_member": f"scans/p{i:02}.jpg",
         "reference_member": f"text/p{i:02}.txt"}
        for i in reversed(range(20))
    ]
    content = {"attribution": ATTRIBUTION.copy(), "pages": pages}
    buffer = io.BytesIO()
    with Image.new("L", (8, 8)) as image:
        image.save(buffer, format="JPEG")
    members = {"unmapped.txt": b"ignored"}
    for page in pages:
        index = int(page["id"][1:])
        members[page["image_member"]] = buffer.getvalue()
        reference = "  é\r\n\t नम  \n" if index == 4 else REFERENCES[index] + "\n"
        members[page["reference_member"]] = reference.encode("utf-8")

    def prepare(*, duplicate=False, corrupt=False, invalid_json=False):
        mapping.write_text("{" if invalid_json else json.dumps(content), encoding="utf-8")
        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as zipped:
            for name, data in members.items():
                zipped.writestr(name, data)
            if duplicate:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", UserWarning)
                    zipped.writestr("text/p00.txt", b"duplicate")
            if corrupt:
                entry = ZipInfo("scans/bad-crc.jpg")
                zipped.writestr(entry, buffer.getvalue())
        if corrupt:
            with archive.open("r+b") as stream:
                stream.seek(entry.header_offset + 30 + len(entry.filename))
                stream.write(b"X")
        return invoke(["prepare-eval", str(archive), "--mapping", str(mapping), "--out", str(dataset)])

    return prepare, dataset, content, members


def invoke(args):
    try:
        return main(args)
    except SystemExit as exc:
        return exc.code


def test_prepare_preserves_lines_and_attribution(corpus, capsys):
    prepare, dataset, _, members = corpus
    assert prepare() == 0
    assert capsys.readouterr().err == ""
    manifest = json.loads((dataset / "manifest.json").read_text())
    assert manifest["attribution"] == ATTRIBUTION
    assert len(manifest["pages"]) == 20
    assert {"id": "p04", "image": "images/p04.jpg", "reference": "references/p04.txt"} in manifest["pages"]
    assert (dataset / "references/p04.txt").read_bytes() == members["text/p04.txt"]
    assert sorted(path.name for path in dataset.iterdir()) == ["images", "manifest.json", "references"]
    assert prepare() != 0
    assert (dataset / "references/p04.txt").read_bytes() == members["text/p04.txt"]


def test_prepare_records_hindi_eval_attribution(corpus):
    prepare, dataset, mapping, _ = corpus
    mapping["attribution"].update(
        title="Hindi eval20",
        creators=["Merkel-Hilf", "Peshcherova"],
        source="https://doi.org/10.11588/data/EGOKEI",
        license="CC-BY-4.0",
    )
    assert prepare() == 0
    attribution = json.loads((dataset / "manifest.json").read_text(encoding="utf-8"))["attribution"]
    assert attribution["creators"] == ["Merkel-Hilf", "Peshcherova"]
    assert attribution["source"] == "https://doi.org/10.11588/data/EGOKEI"
    assert attribution["license"] == "CC-BY-4.0"


@pytest.mark.parametrize("case, diagnostic", [
    ("short", "20"), ("attribution", "license"), ("malformed", "image_member"),
    ("unsafe-id", "../bad"), ("unsafe-member", "../bad.txt"), ("symlink", "text/p00.txt"),
    ("id-collision", "P18"), ("reused-member", "p18.txt"), ("missing-member", "absent.txt"),
    ("duplicate", "p00.txt"), ("crc", "bad-crc.jpg"), ("image", "p00.jpg"),
    ("reference", "p00.txt"), ("blank", "p00.txt"), ("oversize", "p00.txt"),
])
def test_invalid_archive_leaves_output_unpublished(corpus, capsys, case, diagnostic):
    prepare, dataset, mapping, members = corpus
    pages = mapping["pages"]
    if case == "short":
        pages.pop()
    elif case == "attribution":
        mapping["attribution"]["license"] = "unknown"
    elif case == "malformed":
        pages[0].pop("image_member")
    elif case == "unsafe-id":
        pages[0]["id"] = "../bad"
    elif case == "unsafe-member":
        pages[-1]["reference_member"] = "../bad.txt"
        members["../bad.txt"] = b"abc"
    elif case == "symlink":
        del members["text/p00.txt"]
        link = ZipInfo("text/p00.txt")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        members[link] = b"target"
    elif case == "id-collision":
        pages[0]["id"] = "P18"
    elif case == "reused-member":
        pages[0]["reference_member"] = pages[1]["reference_member"]
    elif case == "missing-member":
        pages[-1]["reference_member"] = "absent.txt"
    elif case == "crc":
        pages[-1]["image_member"] = "scans/bad-crc.jpg"
    elif case == "image":
        members["scans/p00.jpg"] = b"plain text"
    elif case == "reference":
        members["text/p00.txt"] = b"\xff"
    elif case == "blank":
        members["text/p00.txt"] = " \u200c\u200d\t".encode()
    elif case == "oversize":
        members["text/p00.txt"] = b"a" * (1024 * 1024 + 1)
    assert prepare(duplicate=case == "duplicate", corrupt=case == "crc") != 0
    result = capsys.readouterr()
    assert diagnostic in result.err
    assert not result.out
    assert not dataset.exists()


def test_prepare_rejects_invalid_mapping_json(corpus, capsys):
    prepare, dataset, _, _ = corpus
    assert prepare(invalid_json=True) != 0
    assert "mapping.json: invalid JSON" in capsys.readouterr().err
    assert not dataset.exists()


def test_prepare_rejects_oversize_decompressed_image(corpus, capsys):
    prepare, dataset, _, members = corpus
    name = "scans/p00.jpg"
    members[name] = members[name].ljust(MAX_IMAGE_BYTES + 1, b"\0")
    assert prepare() != 0
    assert f"{name}: exceeds the {MAX_IMAGE_BYTES}-byte extraction limit" in capsys.readouterr().err
    assert not dataset.exists()


def test_prepare_rejects_image_over_pixel_limit(corpus, capsys):
    prepare, dataset, _, members = corpus
    buffer = io.BytesIO()
    with Image.new("L", (5000, MAX_PIXELS // 5000 + 1)) as image:
        image.save(buffer, format="JPEG")
    members["scans/p00.jpg"] = buffer.getvalue()
    assert prepare() != 0
    assert f"p00.jpg: invalid image: image exceeds the {MAX_PIXELS}-pixel limit" in capsys.readouterr().err
    assert not dataset.exists()


@pytest.fixture
def scoring(corpus, tmp_path):
    prepare, dataset, _, _ = corpus

    def setup():
        assert prepare() == 0
        predictions = tmp_path / "predictions"
        predictions.mkdir()
        for index, reference in enumerate(REFERENCES):
            (predictions / f"p{index:02}.txt").write_text(reference, encoding="utf-8")
        return dataset, predictions

    return setup


def score(dataset, predictions):
    return invoke(["eval", str(dataset), "--predictions", str(predictions)])


@pytest.mark.parametrize("case, diagnostic", [
    ("json", "manifest.json"), ("missing", "p00.txt"), ("escape", "../p00.txt"),
    ("symlink", "p00.txt"), ("collision", "P18"), ("blank", "p00.txt"), ("image", "p00.jpg"),
])
def test_invalid_prepared_dataset(scoring, capsys, case, diagnostic):
    dataset, predictions = scoring()
    path = dataset / "manifest.json"
    manifest = json.loads(path.read_text())
    reference = dataset / "references/p00.txt"
    if case == "json":
        path.write_text("{")
    elif case == "missing":
        reference.unlink()
    elif case == "escape":
        manifest["pages"][-1]["reference"] = "../p00.txt"
    elif case == "symlink":
        reference.unlink()
        reference.symlink_to(predictions / "p00.txt")
    elif case == "collision":
        manifest["pages"][0]["id"] = "P18"
    elif case == "blank":
        reference.write_text("  ")
    elif case == "image":
        (dataset / "images/p00.jpg").unlink()
    if case != "json":
        path.write_text(json.dumps(manifest))
    assert score(dataset, predictions) != 0
    result = capsys.readouterr()
    assert diagnostic in result.err
    assert not result.out


def test_directory_exact_and_normalization(scoring, capsys):
    dataset, predictions = scoring()
    (predictions / "p04.txt").write_text(" e\u200c\u200d\u0301\r\n नम ", encoding="utf-8")
    assert score(dataset, predictions) == 0
    result = capsys.readouterr()
    assert not result.err
    report = json.loads(result.out)
    assert report["pages"] == 20
    assert report["cer"] == report["wer"] == 0
    assert [row["id"] for row in report["per_page"]] == [f"p{i:02}" for i in range(20)]
    assert all(row["cer"] == row["wer"] == 0 and not row["missing"]
               and not row["suspected_truncation"] for row in report["per_page"])


def test_directory_edges(scoring, capsys):
    dataset, predictions = scoring()
    (predictions / "p00.txt").unlink()
    (predictions / "p01.txt").write_text("")
    (predictions / "p02.txt").write_text("ab")
    (predictions / "p03.txt").write_text("abcd")
    (predictions / "extra.txt").write_bytes(b"\xff")
    assert score(dataset, predictions) == 0
    rows = json.loads(capsys.readouterr().out)["per_page"]
    assert len(rows) == 20
    assert rows[0] == {
        "id": "p00", "cer": 1, "wer": 1, "character_edits": 5, "word_edits": 3,
        "reference_characters": 5, "reference_words": 3,
        "missing": True, "suspected_truncation": False,
    }
    assert [(row["missing"], row["suspected_truncation"]) for row in rows[1:4]] == [
        (False, True), (False, True), (False, False),
    ]


def test_directory_weighted_insertions(scoring, capsys):
    dataset, predictions = scoring()
    (predictions / "p01.txt").write_text("abXcde")
    assert score(dataset, predictions) == 0
    report = json.loads(capsys.readouterr().out)
    row = report["per_page"][1]
    assert row["character_edits"] == row["word_edits"] == 1
    assert (row["cer"], row["wer"], report["cer"], report["wer"]) == (1 / 5, 1, 1 / 174, 1 / 54)


def test_directory_flags_prediction_just_below_truncation_threshold(corpus, scoring, capsys):
    _, _, _, members = corpus
    members["text/p00.txt"] = b"a" * 100
    dataset, predictions = scoring()
    (predictions / "p00.txt").write_text("a" * 79, encoding="utf-8")
    assert score(dataset, predictions) == 0
    row = json.loads(capsys.readouterr().out)["per_page"][0]
    assert row["reference_characters"] == 100
    assert row["character_edits"] == 21
    assert row["suspected_truncation"] is True


@pytest.mark.parametrize("invalid_utf8", [False, True])
def test_prediction_errors(scoring, capsys, invalid_utf8):
    dataset, predictions = scoring()
    path = predictions / "p00.txt" if invalid_utf8 else predictions / "absent"
    if invalid_utf8:
        path.write_bytes(b"\xff")
    assert score(dataset, predictions if invalid_utf8 else path) != 0
    result = capsys.readouterr()
    assert str(path) in result.err
    assert not result.out


def test_legacy_cli_keeps_zwnj_and_akshara_metrics(tmp_path, capsys):
    path = tmp_path / "legacy.jsonl"
    path.write_text(json.dumps({"reference": "क्\u200cष", "hypothesis": "क्ष"}), encoding="utf-8")
    assert main(["eval", str(path)]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "pages": 1, "failed_pages": 0, "metrics": {
            "cer": {"edits": 1, "reference_tokens": 4, "rate": 0.25},
            "wer": {"edits": 1, "reference_tokens": 1, "rate": 1.0},
            "akshara_cer": {"edits": 2, "reference_tokens": 2, "rate": 1.0},
        },
    }
