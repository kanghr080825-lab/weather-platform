"""Index blue pressure-line markings on the fixed 901 × 757 KMA chart layout."""

import argparse
import json
import re
from pathlib import Path

import numpy as np
from PIL import Image


STAMP = re.compile(r"(?:kim_)?sfc3_anlden_pa4_(\d{10})\.(?:gif|png|jpe?g)", re.I)
# Equal-sized chart windows, west and east of Korea, and over the northern Sea of Japan.
REGIONS = ((385, 338, 465, 418), (575, 338, 655, 418), (600, 252, 680, 332))


def measure(path):
    with Image.open(path) as image:
        if image.size == (956, 757) and path.stem.endswith("2024052721"):
            # This original includes a 55 px margin to the left of the standard plate.
            image = image.crop((55, 0, 956, 757))
        if image.size != (901, 757):
            return None
        pixels = np.asarray(image.convert("RGB"))
    values = []
    for x1, y1, x2, y2 in REGIONS:
        red, green, blue = pixels[y1:y2, x1:x2].transpose(2, 0, 1)
        markings = (blue >= 135) & (red <= 110) & (green <= 110)
        values.append(round(float(markings.mean()) * 100, 1))
    return values


def build(source, output):
    index = {}
    for path in sorted(source.rglob("*")):
        match = STAMP.fullmatch(path.name)
        if match and path.is_file():
            values = measure(path)
            if values is not None:
                index[match[1]] = values
    output.write_text(json.dumps(index, separators=(",", ":")) + "\n", encoding="utf-8")
    return len(index)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(f"Indexed {build(args.source, args.output):,} charts.")
