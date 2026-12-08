"""Scan cleanup before Tesseract: uneven lighting and page skew."""

import cv2
import numpy as np
from PIL import Image

MAX_SKEW = 15.0
MIN_SKEW = 0.3
MIN_INK = 0.002          # fraction of dark pixels needed to trust an angle
UNEVEN = 0.06            # background spread (fraction of full scale) that triggers flattening


def _background(gray: np.ndarray) -> np.ndarray:
    """Slowly varying paper brightness, estimated on a small copy."""
    h, w = gray.shape
    scale = 400 / max(h, w)
    small = cv2.resize(gray, (max(1, int(w * scale)), max(1, int(h * scale))), interpolation=cv2.INTER_AREA)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))
    small = cv2.morphologyEx(small, cv2.MORPH_CLOSE, kernel)  # text is dark: closing removes it
    small = cv2.GaussianBlur(small, (0, 0), 6)
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_LINEAR).astype(np.float32)


def uneven_lighting(gray: np.ndarray) -> float:
    background = _background(gray)
    low, high = np.percentile(background, [5, 95])
    return float(high - low) / 255.0


def flatten_illumination(gray: np.ndarray) -> np.ndarray:
    """Divide out the paper brightness so shadows and gradients disappear."""
    background = np.maximum(_background(gray), 1.0)
    flat = gray.astype(np.float32) / background * 255.0
    return np.clip(flat, 0, 255).astype(np.uint8)


def _rotate(array: np.ndarray, degrees: float, fill: int = 255) -> np.ndarray:
    h, w = array.shape[:2]
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), degrees, 1.0)
    return cv2.warpAffine(array, matrix, (w, h), flags=cv2.INTER_CUBIC,
                          borderMode=cv2.BORDER_CONSTANT, borderValue=fill)


def estimate_skew(gray: np.ndarray) -> float:
    """Angle in degrees (PIL rotate convention: positive turns counter-clockwise) that straightens the text.

    Returns 0.0 when the page has too little ink or no clear line structure.
    """
    h, w = gray.shape
    scale = 1000 / max(h, w)
    small = cv2.resize(gray, (max(1, int(w * scale)), max(1, int(h * scale))), interpolation=cv2.INTER_AREA)
    _, ink = cv2.threshold(small, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    if ink.mean() / 255.0 < MIN_INK:
        return 0.0
    # Join letters into word blobs so each line becomes a strong horizontal ridge.
    ink = cv2.dilate(ink, cv2.getStructuringElement(cv2.MORPH_RECT, (7, 1)))

    def sharpness(angle: float) -> float:
        profile = _rotate(ink, angle, 0).sum(axis=1, dtype=np.float64)
        return float(np.sum(np.diff(profile) ** 2))

    angles = np.arange(-MAX_SKEW, MAX_SKEW + 0.01, 1.0)
    best = max(angles, key=sharpness)
    fine = np.arange(best - 1.0, best + 1.01, 0.1)
    best = max(fine, key=sharpness)
    if sharpness(best) < 1.15 * sharpness(0.0) and abs(best) > 0:
        return 0.0  # no clear gain over leaving the page alone
    return float(best) if abs(best) >= MIN_SKEW else 0.0


def clean_scan(image: Image.Image) -> Image.Image:
    """Flatten uneven lighting and straighten a skewed page; returns the input unchanged when neither is needed."""
    gray = np.asarray(image.convert("L"))
    changed = False
    if uneven_lighting(gray) >= UNEVEN:
        gray = flatten_illumination(gray)
        changed = True
    angle = estimate_skew(gray)
    if angle:
        gray = _rotate(gray, angle)
        changed = True
    return Image.fromarray(gray) if changed else image
