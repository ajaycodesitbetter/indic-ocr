"""PDFium native extraction, scan regions and legacy mapping heuristics."""

from contextlib import closing
from ctypes import c_int
from dataclasses import dataclass
from math import ceil, isfinite
import re
from typing import Optional

from pypdfium2 import PdfiumError
import pypdfium2.raw as raw

from .engines import Box, Line
from .quality import area, classify, intersection

DPI = 300
MAX_PIXELS = 24_000_000


@dataclass(frozen=True)
class Region:
    box: Box
    status: str = "empty"
    lines: tuple[Line, ...] = ()
    reason: Optional[str] = None
    kind: str = "page"


@dataclass(frozen=True)
class PDFPage:
    index: int
    display_dimensions: tuple[float, float]
    rotation: int
    scale: float
    frame: Box
    regions: tuple[Region, ...]
    inspection_error: Optional[str] = None

    @property
    def native_text(self) -> str:
        return "\n".join(line.text for region in self.regions for line in region.lines)

    @property
    def region_bounds(self) -> tuple[Box, ...]:
        return tuple(region.box for region in self.regions)

    @property
    def dpi(self) -> float:
        return self.scale * 72

    @classmethod
    def inspect(cls, page, index: int):
        dimensions = page.get_size()
        scale, frame = raster_geometry(dimensions)
        rotation = page.get_rotation()
        try:
            regions = tuple(page_regions(page, frame))
        except (PdfiumError, ValueError, RuntimeError, UnicodeError, OverflowError) as exc:
            return cls(index, dimensions, rotation, scale, frame, (),
                       str(exc) or type(exc).__name__)
        return cls(index, dimensions, rotation, scale, frame, regions)


def raster_geometry(dimensions: tuple[float, float]) -> tuple[float, Box]:
    if not all(isfinite(length) and length > 0 for length in dimensions):
        raise ValueError("invalid PDF page dimensions")

    width, height = dimensions

    def frame_at(scale):
        return (0, 0, ceil(width * scale), ceil(height * scale))

    nominal = DPI / 72
    frame = frame_at(nominal)
    if area(frame) <= MAX_PIXELS:
        return nominal, frame

    # Start with an upper bound that also handles very long, narrow pages.
    lower = 0.0
    upper = min(nominal, MAX_PIXELS / max(dimensions))
    for _ in range(48):
        scale = (lower + upper) / 2
        if area(frame_at(scale)) <= MAX_PIXELS:
            lower = scale
        else:
            upper = scale
    return lower, frame_at(lower)


def page_regions(page, frame: Box) -> list[Region]:
    _, _, width, height = frame

    def pixels(bounds, container=None):
        left, bottom, right, top = bounds
        corners = []
        for x, y in ((left, bottom), (left, top), (right, bottom), (right, top)):
            parent = container
            while parent is not None:
                x, y = parent.get_matrix().on_point(x, y)
                parent = parent.container
            px, py = c_int(), c_int()
            if not raw.FPDF_PageToDevice(page, 0, 0, width, height, 0, x, y, px, py):
                raise ValueError("cannot map PDF coordinates to pixels")
            corners.append((px.value, py.value))
        xs, ys = zip(*corners)
        return intersection((min(xs), min(ys), max(xs), max(ys)), frame)

    regions = []
    image_boxes = set()
    legacy_boxes = []
    with closing(page.get_textpage()) as textpage:
        for obj in page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE, raw.FPDF_PAGEOBJ_TEXT]):
            if obj.type == raw.FPDF_PAGEOBJ_IMAGE:
                box = pixels(obj.get_bounds(), obj.container)
                if area(box):
                    image_boxes.add(box)
                continue
            font = obj.get_font().get_base_name().lower()
            if re.search(r"kruti[ _-]*dev|dev[ _-]*lys|chanakya", font):
                legacy_boxes.append(pixels(obj.get_bounds(), obj.container))
        for index in range(textpage.count_rects()):
            bounds = textpage.get_rect(index)
            box = pixels(bounds)
            if not area(box):
                continue
            text = textpage.get_text_bounded(*bounds, errors="replace").strip()
            legacy = any(area(intersection(box, other)) > 0 for other in legacy_boxes)
            status, reason = classify(text, legacy)
            lines = tuple(Line(line.strip(), box) for line in text.splitlines() if line.strip())
            regions.append(Region(box, status, lines, reason, "text"))

    regions.extend(Region(box, kind="image") for box in image_boxes)
    return sorted(regions, key=lambda region: (region.box[1], region.box[0], region.kind, region.box))
