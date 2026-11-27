import json

import pytest
from PIL import Image, ImageOps

import near_dupes as nd


def motif(path, black="#3b0a0a", white="#ffe8cc", extent=(-2.0, -1.2, 0.8, 1.2)):
    """A detailed, reproducible picture: a part of the Mandelbrot set, in two colors."""
    gray = Image.effect_mandelbrot((320, 240), extent, 60)
    ImageOps.colorize(gray, black=black, white=white).save(path)
    return path


@pytest.fixture
def pics(tmp_path):
    original = motif(tmp_path / "original.png")
    img = Image.open(original).convert("RGB")
    img.resize((160, 120)).save(tmp_path / "small.jpg", quality=40)
    ImageOps.mirror(img).save(tmp_path / "mirrored.png")
    ImageOps.expand(img, border=60, fill="white").save(tmp_path / "padded.png")
    motif(tmp_path / "recolored.png", black="#0b2545", white="#e0fbfc")  # dark stays dark, light stays light
    motif(tmp_path / "other.png", extent=(-0.75, 0.05, -0.65, 0.15))
    Image.new("RGB", (100, 100), "#808080").save(tmp_path / "plain.png")
    return tmp_path


def test_copies_score_high_and_other_motifs_low(pics):
    base = nd.signature(pics / "original.png")
    for name in ("small.jpg", "mirrored.png", "padded.png", "recolored.png"):
        assert nd.similarity(base, nd.signature(pics / name)) >= nd.DEFAULT_THRESHOLD, name
    assert nd.similarity(base, nd.signature(pics / "other.png")) < 0.5
    assert nd.similarity(base, base) == 1.0


def test_find_groups_and_skips_plain_images(pics, capsys):
    assert nd.main(["--json", "find", str(pics)]) == 0
    captured = capsys.readouterr()
    groups = json.loads(captured.out)
    assert len(groups) == 1
    assert sorted(m["path"].rsplit("/", 1)[1] for m in groups[0]) == [
        "mirrored.png", "original.png", "padded.png", "recolored.png", "small.jpg"]
    assert "plain.png: too plain to compare" in captured.err


def test_check_against_existing_images(pics, tmp_path, capsys):
    new = motif(tmp_path / "new.png", black="#1b4332", white="#f8f9fa")
    unrelated = motif(tmp_path / "unrelated.png", extent=(0.25, -0.1, 0.45, 0.1))
    assert nd.main(["check", str(new), "--against", str(pics / "original.png")]) == 1  # a match: exit 1
    assert "original.png (" in capsys.readouterr().out
    assert nd.main(["check", str(unrelated), "--against", str(pics / "original.png")]) == 0
    assert "no match" in capsys.readouterr().out


def test_compare_and_transparency(pics, tmp_path, capsys):
    rgba = Image.open(pics / "original.png").convert("RGBA")
    rgba.putalpha(255)
    rgba.save(tmp_path / "alpha.png")
    assert nd.main(["--json", "compare", str(pics / "original.png"), str(tmp_path / "alpha.png")]) == 0
    assert json.loads(capsys.readouterr().out)["similarity"] == 1.0
    (tmp_path / "broken.png").write_bytes(b"not an image")
    assert nd.main(["compare", str(pics / "original.png"), str(tmp_path / "broken.png")]) == 2


def test_the_mirrored_signature_is_what_finds_mirrored_copies(pics):
    base, mirrored = nd.signature(pics / "original.png"), nd.signature(pics / "mirrored.png")
    assert nd.agreement(base.plain, mirrored.plain) < nd.DEFAULT_THRESHOLD
    assert nd.similarity(base, mirrored) == 1.0


def test_missing_paths_and_broken_files(pics, tmp_path, capsys):
    assert nd.main(["check", str(pics / "original.png"), "--against", str(tmp_path / "typo")]) == 2
    assert nd.main(["find", str(tmp_path / "nothing-here")]) == 2
    (pics / "truncated.png").write_bytes((pics / "original.png").read_bytes()[:200])
    assert nd.main(["find", str(pics)]) == 0
    assert "skipped" in capsys.readouterr().err
    assert nd.main(["compare", str(pics / "plain.png"), str(pics / "plain.png")]) == 2


def test_a_stray_pixel_is_not_a_border():
    img = Image.new("L", (100, 100), 255)
    img.putpixel((50, 50), 0)
    assert nd.crop_border(img).size == (100, 100)


def test_border_crop_keeps_images_without_a_plain_border():
    img = Image.radial_gradient("L").resize((64, 64))
    assert nd.crop_border(img).size == (64, 64)
    framed = ImageOps.expand(Image.new("L", (10, 10), 0), border=5, fill=255)
    assert nd.crop_border(framed).size == (10, 10)
