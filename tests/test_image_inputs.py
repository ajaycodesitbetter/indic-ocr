"""Image inputs: odd sizes, colour modes, EXIF orientation and multi-frame files.

These lock the behaviour of the image branch of `cascade.pages`, which is easy to break
without noticing: a wrong mode conversion reads a blank page and a dropped EXIF rotation
reads a sideways one.
"""

from contextlib import closing

from PIL import Image, ImageDraw, ImageFont
import pytest

from indic_ocr.cascade import pages

FONT = ImageFont.load_default(size=48)
TEXT = "Hello 123"


def _texted(size=(600, 200), mode="L", background=None, fill=None):
    background = background or ("white" if mode != "RGBA" else (255, 255, 255, 255))
    fill = fill or ("black" if mode != "RGBA" else (0, 0, 0, 255))
    image = Image.new(mode, size, background)
    ImageDraw.Draw(image).text((20, 60), TEXT, fill=fill, font=FONT)
    return image


def _read(path, **kwargs):
    with closing(pages(path, lang="eng", **kwargs)) as stream:
        return list(stream)


@pytest.mark.parametrize("size", [(1, 1), (1, 1000), (1000, 1), (10, 10)])
def test_odd_sizes_do_not_crash_and_warn(tmp_path, size):
    path = tmp_path / "odd.png"
    Image.new("L", size, "white").save(path)
    result = _read(path)
    assert len(result) == 1
    assert result[0]["text"].strip() == ""
    assert result[0]["warnings"], "an empty page must say it found nothing"


@pytest.mark.parametrize("mode", ["L", "RGB", "RGBA", "P"])
def test_colour_modes_keep_the_text(tmp_path, mode):
    path = tmp_path / f"mode-{mode.replace(';', '_')}.png"
    image = _texted(mode="L")
    if mode == "P":
        image = image.convert("P")
    elif mode != "L":
        image = image.convert(mode)
    image.save(path)
    text = " ".join(page["text"] for page in _read(path)).lower()
    assert "hello" in text and "123" in text


def test_exif_orientation_six_is_read_upright(tmp_path):
    # A phone photo: the pixels are stored sideways and tag 6 says "rotate 90 clockwise".
    sideways = _texted((600, 200)).rotate(90, expand=True)
    exif = sideways.getexif()
    exif[274] = 6
    path = tmp_path / "phone.jpg"
    sideways.save(path, quality=95, exif=exif)
    result = _read(path)
    assert result[0]["width"] == 600 and result[0]["height"] == 200, "the tag must be applied"
    text = result[0]["text"].lower()
    assert "hello" in text and "123" in text


def test_multi_frame_tiff_returns_every_frame(tmp_path):
    frames = [_texted(), _texted()]
    ImageDraw.Draw(frames[1]).rectangle([0, 0, 599, 199], fill="white")
    ImageDraw.Draw(frames[1]).text((20, 60), "Second frame 456", fill="black", font=FONT)
    path = tmp_path / "scan.tif"
    frames[0].save(path, save_all=True, append_images=frames[1:])
    result = _read(path)
    assert [page["page"] for page in result] == [1, 2]
    assert "hello" in result[0]["text"].lower()
    assert "456" in result[1]["text"]
