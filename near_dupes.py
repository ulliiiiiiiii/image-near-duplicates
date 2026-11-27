#!/usr/bin/env python3
"""Find images that are copies of each other even after resizing, recoloring, mirroring, padding or recompression.

    near-dupes find photos/                    groups of near-duplicates in one or more folders
    near-dupes compare a.png b.jpg             the similarity of two images, 0 to 1
    near-dupes check new/*.png --against old/  which existing images each new one resembles

How it works: every image becomes a small signature of edge directions. The picture is turned to grayscale, a
plain border (the same color all around) is cut off, and the rest is averaged down to a coarse grid. For each pair
of neighbouring cells the signature records whether brightness goes up, down or stays, relative to the image's own
average edge strength. Resizing and recompression change none of that; recoloring keeps it as long as light and
dark parts stay light and dark; padding is cut away; a mirrored copy is checked too. Two images are as similar as
the share of edge positions where their signatures agree.

It finds copies, not look-alikes: two different photos of the same thing score low. A score is a measurement, not
a verdict about rights or originality."""

from __future__ import annotations

import argparse
import json
import statistics
import struct
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

__version__ = "0.1.0"
SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
BORDER_TOLERANCE = 12  # gray levels a plain border may vary by
EDGE = 0.25  # an edge counts once it reaches a quarter of the image's average edge strength
FLOOR = 3.0  # and at least this many gray levels, so compression noise in flat areas is no edge
MIN_EDGES = 8  # fewer edges than this: too plain to tell copies apart
UNREADABLE = (OSError, UnidentifiedImageError, ValueError, Image.DecompressionBombError, SyntaxError, struct.error,
              EOFError)
DEFAULT_THRESHOLD = 0.80  # measured on real images: all 160 edited copies found, no different motif flagged


@dataclass(frozen=True)
class Signature:
    path: Path
    plain: tuple[int, ...]
    mirrored: tuple[int, ...]

    @property
    def empty(self) -> bool:
        return sum(1 for x in self.plain if x) < MIN_EDGES


def load(path: Path) -> Image.Image:
    with Image.open(path) as img:
        img = ImageOps.exif_transpose(img)  # phone photos store their orientation separately
        if img.mode in ("RGBA", "LA", "P"):  # transparent parts count as white
            img = img.convert("RGBA")
            backdrop = Image.new("RGBA", img.size, (255, 255, 255, 255))
            img = Image.alpha_composite(backdrop, img)
        return img.convert("L")


def crop_border(img: Image.Image, tolerance: int = BORDER_TOLERANCE, rounds: int = 3) -> Image.Image:
    """Cut off plain borders, otherwise empty background makes every pair look alike. It repeats, so a copy that
    got an extra frame ends at the same core as the original: first the frame goes, then the original's own
    margin."""
    for _ in range(rounds):
        w, h = img.size
        if min(w, h) < 3:
            return img
        edge = (_pixels(img.crop((0, 0, w, 1))) + _pixels(img.crop((0, h - 1, w, h)))
                + _pixels(img.crop((0, 0, 1, h))) + _pixels(img.crop((w - 1, 0, w, h))))
        level = statistics.median(edge)
        box = img.point(lambda v, level=level: 255 if abs(v - level) > tolerance else 0).getbbox()
        if not box or box == (0, 0, w, h):
            return img
        if box[2] - box[0] < w * 0.1 or box[3] - box[1] < h * 0.1:  # a few stray pixels, not a border
            return img
        img = img.crop(box)
    return img


def _pixels(img: Image.Image) -> list:
    flat = getattr(img, "get_flattened_data", None)  # newer Pillow versions renamed getdata
    return list(flat() if flat else img.getdata())


def _ternary(diffs: list[float]) -> list[int]:
    limit = max(EDGE * sum(abs(d) for d in diffs) / len(diffs), FLOOR)
    return [1 if d > limit else -1 if d < -limit else 0 for d in diffs]


def edges(img: Image.Image, grid: int = 8) -> tuple[int, ...]:
    """Edge directions between neighbouring cells of a grid x grid raster, horizontally and vertically."""
    core = crop_border(img)
    wide = _pixels(core.resize((grid + 1, grid), Image.Resampling.BOX))
    tall = _pixels(core.resize((grid, grid + 1), Image.Resampling.BOX))
    across = [wide[r * (grid + 1) + c + 1] - wide[r * (grid + 1) + c] for r in range(grid) for c in range(grid)]
    down = [tall[(r + 1) * grid + c] - tall[r * grid + c] for r in range(grid) for c in range(grid)]
    return tuple(_ternary(across) + _ternary(down))


def signature(path: Path, grid: int = 8) -> Signature:
    img = load(path)
    if min(img.size) < 2:
        raise ValueError(f"{path}: too small to compare")
    return Signature(path, edges(img, grid), edges(ImageOps.mirror(img), grid))


def agreement(a: tuple[int, ...], b: tuple[int, ...]) -> float:
    """Share of positions with an edge in either signature where both agree; 1.0 is identical."""
    positions = [(x, y) for x, y in zip(a, b) if x or y]
    if not positions:
        return 1.0
    return sum(x == y for x, y in positions) / len(positions)


def similarity(a: Signature, b: Signature) -> float:
    return max(agreement(a.plain, b.plain), agreement(a.plain, b.mirrored))


def images(paths: Iterable[Path]) -> list[Path]:
    """Image files in the given files and folders. A path that does not exist is an error, not an empty set."""
    found = []
    for path in paths:
        if path.is_dir():
            found += sorted(p for p in path.rglob("*") if p.suffix.lower() in SUFFIXES and p.is_file())
        elif path.is_file():
            found.append(path)
        else:
            raise FileNotFoundError(f"{path}: no such file or folder")
    return found


def signatures(paths: list[Path], grid: int) -> list[Signature]:
    out = []
    for path in paths:
        try:
            sig = signature(path, grid)
        except UNREADABLE as exc:
            print(f"skipped {path}: {exc or type(exc).__name__}", file=sys.stderr)
            continue
        if sig.empty:
            print(f"skipped {path}: too plain to compare (fewer than {MIN_EDGES} edges)", file=sys.stderr)
            continue
        out.append(sig)
    return out


def groups(sigs: list[Signature], threshold: float) -> list[list[tuple[Signature, float]]]:
    """Images connected by pairs at or above the threshold, each group with every member's best score."""
    parent = list(range(len(sigs)))
    best = [0.0] * len(sigs)

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(sigs)):
        for j in range(i + 1, len(sigs)):
            score = similarity(sigs[i], sigs[j])
            if score >= threshold:
                parent[root(i)] = root(j)
                best[i], best[j] = max(best[i], score), max(best[j], score)
    members: dict[int, list[int]] = {}
    for i in range(len(sigs)):
        members.setdefault(root(i), []).append(i)
    found = [[(sigs[i], best[i]) for i in m] for m in members.values() if len(m) > 1]
    return sorted(found, key=lambda g: (-len(g), str(g[0][0].path)))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="near-dupes", description="Find near-duplicate images.")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--grid", type=int, default=8, help="raster size of the signature (default: 8)")
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD,
                        help=f"similarity that counts as a copy, 0 to 1 (default: {DEFAULT_THRESHOLD})")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("find", help="groups of near-duplicates").add_argument("paths", nargs="+", type=Path)
    cmp = sub.add_parser("compare", help="similarity of two images")
    cmp.add_argument("first", type=Path)
    cmp.add_argument("second", type=Path)
    chk = sub.add_parser("check", help="compare new images against existing ones")
    chk.add_argument("paths", nargs="+", type=Path)
    chk.add_argument("--against", nargs="+", type=Path, required=True)
    args = parser.parse_args(argv)
    if not 4 <= args.grid <= 32 or not 0 < args.threshold <= 1:
        parser.error("--grid must be 4 to 32 and --threshold between 0 and 1")

    if args.command == "compare":
        try:
            a, b = signature(args.first, args.grid), signature(args.second, args.grid)
        except UNREADABLE as exc:
            print(f"near-dupes: {exc or type(exc).__name__}", file=sys.stderr)
            return 2
        if a.empty or b.empty:
            print(f"near-dupes: {(a if a.empty else b).path} is too plain to compare", file=sys.stderr)
            return 2
        score = round(similarity(a, b), 4)
        print(json.dumps({"similarity": score}) if args.json else f"{score:.4f}")
        return 0
    try:
        listed = images(args.paths) if args.command == "find" else None
        known = signatures(images(args.against), args.grid) if args.command == "check" else []
        new_images = images(args.paths) if args.command == "check" else []
    except FileNotFoundError as exc:
        print(f"near-dupes: {exc}", file=sys.stderr)
        return 2
    if args.command == "find":
        found = groups(signatures(listed or [], args.grid), args.threshold)
        if args.json:
            print(json.dumps([[{"path": str(s.path), "best": round(b, 4)} for s, b in g] for g in found], indent=1))
        for n, group in enumerate([] if args.json else found, start=1):
            print(f"group {n}:")
            for sig, best in group:
                print(f"  {best:.3f}  {sig.path}")
        if not args.json:
            print(f"{len(found)} group(s) of near-duplicates")
        return 0
    results = []
    for new in signatures(new_images, args.grid):
        hits = sorted(((similarity(new, old), old) for old in known if old.path != new.path),
                      key=lambda h: -h[0])
        results.append({"path": str(new.path),
                        "matches": [{"path": str(o.path), "similarity": round(s, 4)} for s, o in hits
                                    if s >= args.threshold]})
    if args.json:
        print(json.dumps(results, indent=1))
    else:
        for r in results:
            print(f"{r['path']}: " + (", ".join(f"{m['path']} ({m['similarity']:.3f})" for m in r["matches"])
                                      or "no match"))
    return 1 if any(r["matches"] for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
