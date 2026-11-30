# image-near-duplicates

Find images that are copies of each other, even after they were resized, recolored, mirrored, framed or saved as a
low-quality JPEG. One Python file; its only dependency is Pillow.

```sh
pipx install git+https://github.com/ulliiiiiiiii/image-near-duplicates
near-dupes find photos/                     # groups of near-duplicates in one or more folders
near-dupes compare a.png b.jpg              # how similar two images are, 0 to 1
near-dupes check new/*.png --against old/   # which existing images each new one resembles (exit code 1 if any)
```

Typical uses: cleaning up a photo folder, checking that an image you are about to use is not a copy of one in
your archive, or finding the same picture uploaded twice under different names.

## How it works

Every image becomes a small signature of edge directions:

1. Turn it into grayscale and cut off plain borders, repeatedly, so a copy with an extra frame ends at the same
   core as the original. Transparent parts count as white, and phone photos are turned upright first.
2. Average the rest down to a coarse grid (8 x 8 by default).
3. For each pair of neighbouring cells, record whether brightness goes up, down or stays the same, relative to
   the image's own average edge strength and at least 3 gray levels.

Resizing and compression change little of this. Recoloring keeps it as long as dark parts stay dark and light parts
stay light. Two images are as similar as the share of edge positions where their signatures agree, and a mirrored
copy is checked as well.

It finds copies, not look-alikes: two different photos of the same mountain score low. A score is a measurement,
not a verdict about rights or originality.

## Measured on real images

32 real images of different motifs (stills from 32 different videos), each with five edited copies: half size,
color channels swapped, mirrored, scaled down with a white frame, JPEG at quality 25.

| | lowest | median |
|---|---|---|
| copies, 160 pairs | 0.830 | 0.964 |
| different images, 496 pairs | | 0.355 (99 % below 0.48) |

At the default threshold of 0.80, all 160 copies were found. Among the 496 pairs of different images, one pair
scored 0.947, and on a second look it was a real duplicate: the same picture stored in two places. The recolored
copies scored lowest, 0.83 and above. This is a small sample and the threshold was chosen on it, so check a few
results on your own images before you rely on it; `compare` shows the score of any pair.

## Options

| Option | Default | Meaning |
|---|---|---|
| `--threshold` | `0.80` | similarity that counts as a copy |
| `--grid` | `8` | raster size of the signature |
| `--json` | | machine-readable output |

The options come before the command: `near-dupes --threshold 0.9 find photos/`.

Images that cannot be read and images too plain to compare (fewer than 8 edges) are skipped with a note on stderr.
A path that does not exist stops the run with exit code 2, so `check` in a script never passes by accident. Of an
animated GIF the first frame counts. `find` compares every pair: about ten seconds for a thousand images, plus the
time to load them.

## Development

```sh
pip install -e ".[dev]"
pytest
ruff check .
```

The tests draw their pictures with Pillow, so they need no image files.

## License

MIT
