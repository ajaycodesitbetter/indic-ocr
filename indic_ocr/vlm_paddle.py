"""PaddleOCR-VL 1.6 as the Tier 2 model. Needs the optional `vlm` extra and a GPU."""

from typing import Optional

from PIL import Image

from .engines import Line, TierUnavailable, VLMTier

MODEL_ID = "PaddlePaddle/PaddleOCR-VL-1.6"
PROMPT = "OCR:"


class PaddleOCRVL(VLMTier):
    """Runs PaddleOCR-VL 1.6 through transformers 5. One page region at a time.

    Settings follow the 20-page Hindi run that scored CER 0.379: float16, sdpa
    attention, use_cache=True (the model's generation config turns the cache off),
    greedy decoding, 1024 new tokens, and pages shrunk to 2400 px on the long side.
    The model returns plain text, so lines carry no boxes.
    """

    def __init__(self, model_id: str = MODEL_ID, max_new_tokens: int = 1024, max_side: int = 2400):
        self.model_id = model_id
        self.max_new_tokens = max_new_tokens
        self.max_side = max_side
        self._model = None
        self._processor = None
        self._torch = None
        self.truncated = False

    def prepare(self) -> None:
        if self._model is not None:
            return
        try:
            import torch
            import transformers
            from transformers import AutoModelForImageTextToText, AutoProcessor
        except ImportError as exc:
            raise TierUnavailable("VLM tier needs the optional extra: pip install 'indic-ocr[vlm]'") from exc
        if int(transformers.__version__.split(".")[0]) < 5:
            raise TierUnavailable(f"PaddleOCR-VL 1.6 needs transformers 5 or newer, found {transformers.__version__}")
        if not torch.cuda.is_available():
            raise TierUnavailable("PaddleOCR-VL 1.6 needs a CUDA GPU; none is available")
        self._torch = torch
        self._processor = AutoProcessor.from_pretrained(self.model_id)
        self._model = AutoModelForImageTextToText.from_pretrained(
            self.model_id, torch_dtype=torch.float16, attn_implementation="sdpa"
        ).to("cuda").eval()

    def recognize(self, image: Image.Image, dpi: int, origin: tuple[int, int]) -> list[Line]:
        self.prepare()
        torch = self._torch
        with image.convert("RGB") as rgb:
            rgb.thumbnail((self.max_side, self.max_side))
            messages = [{"role": "user", "content": [{"type": "image", "image": rgb},
                                                     {"type": "text", "text": PROMPT}]}]
            inputs = self._processor.apply_chat_template(
                messages, add_generation_prompt=True, tokenize=True, return_dict=True, return_tensors="pt"
            ).to(self._model.device)
        with torch.no_grad():
            output = self._model.generate(**inputs, max_new_tokens=self.max_new_tokens,
                                          do_sample=False, use_cache=True)
        new = output[:, inputs["input_ids"].shape[-1]:]
        self.truncated = new.shape[1] >= self.max_new_tokens
        text = self._processor.batch_decode(new, skip_special_tokens=True)[0]
        return [Line(line.strip()) for line in text.splitlines() if line.strip()]
