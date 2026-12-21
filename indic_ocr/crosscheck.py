"""A second engine on the CPU, used to check the first one.

Tesseract and a PaddleOCR Devanagari recognizer make different mistakes on the same line, so the
pages they disagree on are the pages worth looking at. On a 24-page public Hindi set, agreement below
0.85 caught all seven pages at a character error rate of 0.2 or worse and flagged no clean page.

The recognizer needs two files that are not in this repository because they are binaries: the ONNX
model and its configuration, both from PaddleOCR's PP-OCRv5 Devanagari mobile model.

    pip install onnxruntime pyyaml
    mkdir -p crosscheck-model && cd crosscheck-model
    curl -LO https://huggingface.co/PaddlePaddle/devanagari_PP-OCRv5_mobile_rec_onnx/resolve/main/inference.onnx
    curl -LO https://huggingface.co/PaddlePaddle/devanagari_PP-OCRv5_mobile_rec_onnx/resolve/main/inference.yml

Then `indic-ocr run page.jpg --out out --crosscheck-model crosscheck-model`. The model is Apache-2.0,
the same licence as PaddleOCR.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
from PIL import Image

from .engines import Line
from .eval import distance, normalize

DEFAULT_THRESHOLD = 0.85
MODEL_FILE = "inference.onnx"
CONFIG_FILE = "inference.yml"


class CrosscheckUnavailable(RuntimeError):
    """The second engine cannot run on this host."""


@dataclass(frozen=True)
class Agreement:
    agreement: float
    flagged: bool
    model_text: str


def agreement(first: str, second: str) -> float:
    """1.0 when two readings are identical, 0.0 when one has nothing in common with the other."""
    left, right = normalize(first), normalize(second)
    if not left and not right:
        return 1.0
    longest = max(len(left), len(right))
    return 1.0 - distance(left, right) / longest


class DevanagariRecognizer:
    """PP-OCRv5's Devanagari recognizer, run on the CPU through onnxruntime."""

    def __init__(self, model_dir: Path):
        model_dir = Path(model_dir)
        model, config = model_dir / MODEL_FILE, model_dir / CONFIG_FILE
        for path in (model, config):
            if not path.is_file():
                raise CrosscheckUnavailable(
                    f"{path} is missing; see the module docstring for the two download commands")
        try:
            import onnxruntime
            import yaml
        except ImportError as exc:  # pragma: no cover - depends on the host
            raise CrosscheckUnavailable(
                "the crosscheck extra is not installed (python -m pip install 'indic-ocr[crosscheck]')"
            ) from exc
        settings = yaml.safe_load(config.read_text(encoding="utf-8"))
        try:
            characters = settings["PostProcess"]["character_dict"]
        except (KeyError, TypeError) as exc:
            raise CrosscheckUnavailable(f"{config} has no PostProcess.character_dict") from exc
        # PaddleOCR's CTCLabelDecode is blank, the dictionary, then a space.
        self.labels = ["blank", *characters, " "]
        self.session = onnxruntime.InferenceSession(str(model), providers=["CPUExecutionProvider"])
        self.input_name = self.session.get_inputs()[0].name

    def _tensor(self, crop: Image.Image, height: int = 48) -> np.ndarray:
        width, crop_height = crop.size
        # Keep the line's own aspect ratio: a full book line is far wider than the model's 320 px
        # training width, and squeezing it to fit costs most of the characters.
        resized = crop.resize((max(1, round(height * width / crop_height)), height), Image.BILINEAR)
        array = np.asarray(resized.convert("RGB"), dtype=np.float32) / 255.0
        array = (array - 0.5) / 0.5
        return array.transpose(2, 0, 1)[None]

    def read_line(self, crop: Image.Image) -> str:
        logits = self.session.run(None, {self.input_name: self._tensor(crop)})[0]
        indices = logits[0].argmax(axis=1)
        out, previous = [], -1
        for index in indices:
            if index != previous and index != 0:
                out.append(self.labels[index] if index < len(self.labels) else "")
            previous = index
        return "".join(out)

    def read_page(self, page: Image.Image, lines: list[Line]) -> str:
        parts = []
        for line in lines:
            if not line.box:
                continue
            crop = page.crop(line.box)
            if crop.width < 4 or crop.height < 4:
                continue
            parts.append(self.read_line(crop))
        return "\n".join(parts)


def check_page(page: Image.Image, lines: list[Line], recognizer: DevanagariRecognizer,
               threshold: float = DEFAULT_THRESHOLD) -> Agreement:
    """Read the page again with the second engine and report how far the two readings agree."""
    first = "\n".join(line.text for line in lines)
    second = recognizer.read_page(page, lines)
    score = agreement(first, second)
    return Agreement(round(score, 3), score < threshold, second)
