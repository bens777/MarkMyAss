"""WebP C2PA removal, and phone photos that must stay upright after cleaning."""

import io

import pytest
from PIL import Image, ImageOps

from ghostmark.cleaner import clean_file
from ghostmark.detectors import c2pa
from ghostmark.formats import webp
from ghostmark.independent_verify import categorize_tag
from ghostmark.inspector import inspect_file
from ghostmark.models import MetadataOrigin, Status


def _photo() -> Image.Image:
    img = Image.new("RGB", (60, 40), "white")
    img.paste("red", (0, 0, 30, 20))
    return img


def test_webp_c2pa_chunk_is_detected_and_removed(tmp_path):
    buf = io.BytesIO()
    _photo().save(buf, "WEBP", lossless=True)
    chunks = [*webp.parse_chunks(buf.getvalue()), webp.Chunk(b"C2PA", b"jumb c2pa manifest!")]
    src, out = tmp_path / "a.webp", tmp_path / "b.webp"
    src.write_bytes(webp.rebuild(chunks))
    assert c2pa.detect(src).status is Status.FOUND
    result = clean_file(src, output_path=out)
    assert next(a for a in result.actions if a.detector == "c2pa").removed
    assert c2pa.detect(out).status is Status.NOT_FOUND
    assert b"C2PA" not in out.read_bytes()
    assert Image.open(out).convert("RGB").tobytes() == _photo().tobytes()


@pytest.mark.parametrize("ext", ["jpg", "png", "webp"])
@pytest.mark.parametrize("value", [1, 3, 6, 8])
def test_photo_stays_upright_without_other_exif(tmp_path, ext, value):
    exif = Image.Exif()
    exif[0x0112], exif[0x010F], exif[0x0131] = value, "SecretPhone", "SecretEditor"
    src, out = tmp_path / f"a.{ext}", tmp_path / f"b.{ext}"
    _photo().save(src, exif=exif)
    clean_file(src, output_path=out)
    assert b"Secret" not in out.read_bytes()
    before, after = (ImageOps.exif_transpose(Image.open(p)).convert("RGB") for p in (src, out))
    assert before.size == after.size and before.tobytes() == after.tobytes()
    report = inspect_file(out)
    assert all(d.status is not Status.FOUND for d in report.detections)
    again = tmp_path / f"c.{ext}"
    clean_file(out, output_path=again)
    assert again.read_bytes() == out.read_bytes()


def test_orientation_is_structural_for_exiftool():
    assert categorize_tag("IFD0:Orientation") is MetadataOrigin.STRUCTURAL
    assert categorize_tag("IFD0:Make") is MetadataOrigin.EMBEDDED_METADATA
