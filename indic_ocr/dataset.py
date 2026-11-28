"""Prepare and validate the local, manifest-backed evaluation corpus."""

from dataclasses import dataclass
import json
from pathlib import Path, PurePosixPath
import re
import stat
from tempfile import TemporaryDirectory
import zipfile
import zlib

from PIL import Image

from .eval import MAX_TEXT_BYTES, normalize_corpus, read_utf8
from .pdf import MAX_PIXELS

PAGE_COUNT = 20
MAX_IMAGE_BYTES = 32 * 1024 * 1024
COPY_CHUNK = 64 * 1024
PORTABLE_ID = re.compile(r"[A-Za-z0-9_-]+")
WINDOWS_DEVICES = re.compile(r"CON|PRN|AUX|NUL|(?:COM|LPT)[0-9]", re.IGNORECASE)


@dataclass(frozen=True)
class EvaluationPage:
    id: str
    image: Path
    reference: Path


@dataclass(frozen=True)
class EvaluationDataset:
    pages: list[EvaluationPage]
    attribution: dict


def _json_document(path: Path) -> tuple[dict, list[dict]]:
    try:
        document = json.loads(read_utf8(path))
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ValueError(f"{path}: invalid JSON: {exc}") from exc
    if not isinstance(document, dict):
        raise ValueError(f"{path}: expected a JSON object")
    attribution = document.get("attribution")
    if not isinstance(attribution, dict):
        raise ValueError(f"{path}: attribution must be an object")
    for key in ("title", "source"):
        if not _nonempty_string(attribution.get(key)):
            raise ValueError(f"{path}: attribution requires a nonempty {key}")
    creators = attribution.get("creators")
    if not isinstance(creators, list) or not creators or not all(map(_nonempty_string, creators)):
        raise ValueError(f"{path}: attribution requires a nonempty creators array of names")
    if attribution.get("license") != "CC-BY-4.0":
        raise ValueError(f"{path}: attribution license must be CC-BY-4.0")
    for key in ("notices", "changes"):
        if key in attribution and not isinstance(attribution[key], str):
            raise ValueError(f"{path}: attribution {key} must be a string")

    pages = document.get("pages")
    if not isinstance(pages, list) or len(pages) != PAGE_COUNT:
        raise ValueError(f"{path}: expected exactly {PAGE_COUNT} page entries")
    seen = {}
    for index, page in enumerate(pages, 1):
        page_id = page.get("id") if isinstance(page, dict) else None
        if (not isinstance(page_id, str) or not PORTABLE_ID.fullmatch(page_id)
                or len(page_id) > 240 or WINDOWS_DEVICES.fullmatch(page_id)):
            raise ValueError(f"{path}: page entry {index} has invalid id {page_id!r}")
        key = page_id.lower()
        if key in seen:
            raise ValueError(f"{path}: conflicting page ids {seen[key]!r} and {page_id!r}")
        seen[key] = page_id
    return attribution, pages


def _nonempty_string(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _relative_name(name, context: str) -> PurePosixPath:
    if (not isinstance(name, str) or any(part in {"", ".", ".."} for part in name.split("/"))
            or any(char in "\\:" or ord(char) < 32 for char in name)):
        raise ValueError(f"{context}: unsafe path {name!r}")
    return PurePosixPath(name)


def _regular_file(path: Path, limit: int) -> None:
    metadata = path.lstat()
    if not stat.S_ISREG(metadata.st_mode):
        raise ValueError(f"{path}: expected a regular file")
    if metadata.st_size > limit:
        raise ValueError(f"{path}: exceeds the {limit}-byte limit")


def _validate_image(path: Path) -> None:
    _regular_file(path, MAX_IMAGE_BYTES)
    try:
        with Image.open(path) as image:
            if image.width * image.height > MAX_PIXELS:
                raise ValueError(f"image exceeds the {MAX_PIXELS}-pixel limit")
            if Image.registered_extensions().get(path.suffix.lower()) != image.format:
                raise ValueError("image format does not match its extension")
            image.verify()
        # Some formats, including JPEG, only detect truncated data during decoding.
        with Image.open(path) as image:
            image.load()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError(f"{path}: invalid image: {exc}") from exc


def _validate_reference(path: Path) -> None:
    _regular_file(path, MAX_TEXT_BYTES)
    if not normalize_corpus(read_utf8(path)):
        raise ValueError(f"{path}: reference is empty after normalization")


def load_dataset(root: Path) -> EvaluationDataset:
    manifest = root / "manifest.json"
    _regular_file(manifest, MAX_TEXT_BYTES)
    attribution, entries = _json_document(manifest)
    pages = []
    for entry in entries:
        page_id = entry["id"]
        image = _relative_name(entry.get("image"), f"{manifest}: {page_id} image")
        reference = _relative_name(entry.get("reference"), f"{manifest}: {page_id} reference")
        if image.parent != PurePosixPath("images") or image.stem != page_id or not image.suffix:
            raise ValueError(f"{manifest}: {page_id} has invalid image path {image}")
        if reference != PurePosixPath("references", f"{page_id}.txt"):
            raise ValueError(f"{manifest}: {page_id} has invalid reference path {reference}")
        for path in (image, reference):
            if (root / path.parent).is_symlink():
                raise ValueError(f"{root / path}: dataset subdirectory is a symlink")
        _validate_image(root / image)
        _validate_reference(root / reference)
        pages.append(EvaluationPage(page_id, root / image, root / reference))
    return EvaluationDataset(pages, attribution)


def _zip_entries(archive: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    entries = {}
    names = set()
    for entry in archive.infolist():
        name = entry.orig_filename
        _relative_name(name[:-1] if entry.is_dir() else name, str(archive.filename))
        key = name.rstrip("/").casefold()
        if key in names:
            raise ValueError(f"{archive.filename}: duplicate or case-colliding member {name!r}")
        if stat.S_ISLNK(entry.external_attr >> 16):
            raise ValueError(f"{archive.filename}: ZIP member {name!r} is a symlink")
        names.add(key)
        entries[name] = entry
    return entries


def _copy_member(archive: zipfile.ZipFile, entry: zipfile.ZipInfo, target: Path, limit: int) -> None:
    member = f"{archive.filename}: {entry.filename}"
    mode = stat.S_IFMT(entry.external_attr >> 16)
    if entry.is_dir() or mode not in (0, stat.S_IFREG) or entry.external_attr & 0x10:
        raise ValueError(f"{member}: expected a regular ZIP member")
    if entry.file_size > limit:
        raise ValueError(f"{member}: exceeds the {limit}-byte extraction limit")
    try:
        with archive.open(entry) as source, target.open("xb") as output:
            size = 0
            while chunk := source.read(COPY_CHUNK):
                size += len(chunk)
                if size > limit:
                    raise ValueError(f"{member}: exceeds the {limit}-byte extraction limit")
                output.write(chunk)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, zlib.error) as exc:
        raise ValueError(f"{member}: cannot extract ZIP member: {exc}") from exc


def _stage(archive: zipfile.ZipFile, mapping: Path, entries: list[dict], stage: Path) -> list[dict]:
    available = _zip_entries(archive)
    used = set()
    pages = []
    for entry in entries:
        page_id = entry["id"]
        page = {"id": page_id}
        for kind, directory, limit, validate in (
            ("image", "images", MAX_IMAGE_BYTES, _validate_image),
            ("reference", "references", MAX_TEXT_BYTES, _validate_reference),
        ):
            field = f"{kind}_member"
            name = entry.get(field)
            member = _relative_name(name, f"{mapping}: {page_id} {field}")
            if name in used or name not in available:
                raise ValueError(f"{mapping}: {page_id} {field} {name!r} is reused or absent from ZIP")
            used.add(name)
            suffix = member.suffix.lower() if kind == "image" else ".txt"
            if not suffix or not re.fullmatch(r"\.[a-z0-9]+", suffix):
                raise ValueError(f"{mapping}: {page_id} {field} {name!r} requires a usable extension")
            relative = f"{directory}/{page_id}{suffix}"
            target = stage / relative
            _copy_member(archive, available[name], target, limit)
            validate(target)
            page[kind] = relative
        pages.append(page)
    return pages


def prepare_dataset(archive_path: Path, mapping: Path, output: Path) -> None:
    if output.exists() or output.is_symlink():
        raise ValueError(f"{output}: dataset output must be a fresh path")
    attribution, entries = _json_document(mapping)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".prepare-eval-", dir=output.parent) as work:
        stage = Path(work) / "dataset"
        (stage / "references").mkdir(parents=True)
        (stage / "images").mkdir()
        try:
            with zipfile.ZipFile(archive_path) as archive:
                pages = _stage(archive, mapping, entries, stage)
        except (zipfile.BadZipFile, UnicodeError) as exc:
            raise ValueError(f"{archive_path}: invalid ZIP: {exc}") from exc
        manifest = stage / "manifest.json"
        manifest.write_text(
            json.dumps({"attribution": attribution, "pages": pages}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        _regular_file(manifest, MAX_TEXT_BYTES)
        if output.exists() or output.is_symlink():
            raise ValueError(f"{output}: dataset output must be a fresh path")
        stage.rename(output)
