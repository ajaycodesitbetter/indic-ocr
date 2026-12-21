"""The HTTP service: same pages as the CLI, behind upload limits."""

import io

from PIL import Image, ImageDraw, ImageFont
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("multipart")

from fastapi.testclient import TestClient  # noqa: E402

from indic_ocr.service import create_app  # noqa: E402


def _page(text: str = "Hello world", size=(1200, 300)) -> Image.Image:
    image = Image.new("L", size, "white")
    font = ImageFont.load_default(size=72)
    ImageDraw.Draw(image).text((40, 100), text, fill="black", font=font)
    return image


def _png(text: str = "Hello world") -> bytes:
    buffer = io.BytesIO()
    _page(text).save(buffer, format="PNG")
    return buffer.getvalue()


def _tiff(frames: int = 3) -> bytes:
    buffer = io.BytesIO()
    images = [_page(f"Page {number}") for number in range(frames)]
    images[0].save(buffer, format="TIFF", save_all=True, append_images=images[1:])
    return buffer.getvalue()


@pytest.fixture(scope="module")
def client():
    return TestClient(create_app())


def test_health_reports_the_engine(client):
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["tesseract"]["installed"] is True
    assert "eng" in body["tesseract"]["languages"]
    assert body["limits"]["max_pages"] == 20


def test_form_is_served(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "multipart/form-data" in response.text


def test_image_upload_returns_page_text(client):
    response = client.post("/ocr", files={"file": ("page.png", _png(), "image/png")},
                           data={"lang": "eng"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["page_count"] == 1
    assert body["truncated"] is False
    page = body["pages"][0]
    assert page["page"] == 1
    assert "hello" in page["text"].lower()
    assert page["engines"] == ["tesseract"]


def test_page_limit_truncates_a_multi_page_upload(client):
    response = client.post("/ocr", files={"file": ("scan.tiff", _tiff(3), "image/tiff")},
                           data={"lang": "eng", "page_limit": "2"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["page_count"] == 2
    assert body["truncated"] is True
    assert [page["page"] for page in body["pages"]] == [1, 2]


def test_markdown_output(client):
    response = client.post("/ocr", files={"file": ("page.png", _png(), "image/png")},
                           data={"lang": "eng", "output": "markdown"})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/markdown")
    assert "# page.png" in response.text
    assert "## Page 1" in response.text


def test_unsupported_file_type_is_refused(client):
    response = client.post("/ocr", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert response.status_code == 400
    assert "unsupported file type" in response.json()["detail"]


def test_empty_upload_is_refused(client):
    response = client.post("/ocr", files={"file": ("page.png", b"", "image/png")})
    assert response.status_code == 400


def test_upload_limit_is_enforced():
    small = TestClient(create_app(max_upload_bytes=512))
    response = small.post("/ocr", files={"file": ("page.png", _png(), "image/png")})
    assert response.status_code == 413


def test_page_limit_cannot_exceed_the_server_cap(client):
    response = client.post("/ocr", files={"file": ("page.png", _png(), "image/png")},
                           data={"page_limit": "500"})
    assert response.status_code == 422
    assert "capped at 20" in response.json()["detail"]


def test_bad_language_and_output_are_refused(client):
    for data in ({"lang": "fra"}, {"output": "xml"}, {"min_confidence": "120"}):
        response = client.post("/ocr", files={"file": ("page.png", _png(), "image/png")},
                               data=data)
        assert response.status_code == 422, data


def test_a_broken_pdf_is_a_client_error(client):
    response = client.post("/ocr", files={"file": ("broken.pdf", b"%PDF-1.4 not a pdf",
                                                   "application/pdf")})
    assert response.status_code == 422
    assert "cannot read" in response.json()["detail"]


def test_limits_must_be_positive():
    for bad in ({"max_upload_bytes": 0}, {"max_pages": 0}, {"max_upload_bytes": -1}):
        with pytest.raises(ValueError):
            create_app(**bad)


def test_the_form_shows_the_configured_limits():
    tight = TestClient(create_app(max_upload_bytes=2 * 1024 * 1024, max_pages=3))
    page = tight.get("/").text
    assert "Page limit: 3" in page
    assert "Upload limit: 2.0 MB" in page
