"""Clean lettering in source coordinates before creating either video layer."""
import csv
from io import StringIO
import math
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from .fightedit import probe


def reviewed(key, w, h):
    """Verified layouts in the dashboard. Scale with the download resolution."""
    if key == "igDhWVxQeBsP0" and abs(w / h - 4 / 3) < .01:
        # The subtitle sits immediately above the bottom title. A constant
        # crop avoids both a blurred stripe and a framing jump during speech.
        top = 2 * math.ceil(40 * h / 1080)
        bottom = 2 * math.ceil(78 * h / 1080)
        return f"crop=iw:{h-top-bottom}:0:{top}"
    if key == "igDhWCeUliKQR" and abs(w / h - 16 / 9) < .01:
        # Fill only the two corner tags so the action stays at full height.
        return ",".join(_fill(round(x*w/1920), round(y*h/1080),
                              round(width*w/1920), round(height*h/1080))
                        for x, y, width, height in [(16, 16, 74, 74), (1678, 1004, 208, 50)])
    return None


def _fill(x, y, w, h):
    return f"delogo=x={x}:y={y}:w={w}:h={h}"


def _lines(tsv, width, height):
    """Group Tesseract words, rejecting small shapes and oversized scene regions."""
    groups = {}
    for row in csv.DictReader(StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        if row["level"] != "5" or not row["text"] or float(row["conf"]) < 35:
            continue
        x, y, w, h = (int(row[k]) for k in ("left", "top", "width", "height"))
        if not (6 <= h <= height * .16 and w >= 3):
            continue
        key = row["block_num"], row["par_num"], row["line_num"]
        groups.setdefault(key, []).append((x, y, x+w, y+h, float(row["conf"]), row["text"]))
    for words in groups.values():
        left, top, right, bottom, scores, texts = zip(*words)
        x, y, r, b = min(left), min(top), max(right), max(bottom)
        characters = sum(c.isalnum() for word in texts for c in word)
        if (characters >= 3 and max(scores) >= 80 and sum(scores)/len(words) >= 63
                and r-x >= 1.2*(b-y) and (r-x)*(b-y) <= width*height*.12):
            yield x, y, r, b


def _timed_filters(samples, step, width, height, scale):
    """Join adjacent detections with nearly identical edges, allowing one OCR miss."""
    tracks = []
    for i, boxes in enumerate(samples):
        for box in boxes:
            tolerance = max(4, (box[3]-box[1]) * .5)
            for track in reversed(tracks):
                old = track[0]
                if i-track[2] <= 2 and max(abs(a-b) for a, b in zip(box, old)) < tolerance:
                    track[0] = (min(old[0], box[0]), min(old[1], box[1]),
                                max(old[2], box[2]), max(old[3], box[3]))
                    track[2] = i
                    break
            else:
                tracks.append([box, i, i])

    filters = []
    for (x, y, r, b), first, last in tracks:
        pad = max(3, (b-y)*.24)
        left, top = max(2, int((x-pad)/scale)), max(2, int((y-pad)/scale))
        right = min(width-2, math.ceil((r+pad)/scale))
        bottom = min(height-2, math.ceil((b+pad)/scale))
        if right-left < 4 or bottom-top < 4:
            continue
        # Include a little time on each side to catch fades between samples.
        start, stop = max(0, (first-.35)*step), (last+1.35)*step
        filters.append(_fill(left, top, right-left, bottom-top)
                       + f":enable='between(t,{start:.3f},{stop:.3f})'")
    return ",".join(filters)


def source_cleanup(path, key):
    """Return only filters derived locally from numeric dimensions and times."""
    w, h, seconds, _ = probe(path)
    known = reviewed(key, w, h)
    if known is not None:
        return known
    # Bound both temporary disk usage and OCR work even for long sources.
    scale = min(1, 1080 / max(w, h))
    width, height = round(w*scale), round(h*scale)
    step = max(.5, seconds/120)
    with TemporaryDirectory() as tmp:
        subprocess.run([
            "ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-an",
            "-vf", f"fps=1/{step:.6f},scale={width}:{height},format=gray",
            "-frames:v", "120", str(Path(tmp) / "%03d.pgm"),
        ], check=True)
        samples = []
        for frame in sorted(Path(tmp).glob("*.pgm")):
            result = subprocess.run([
                "tesseract", str(frame), "stdout", "-l", "eng", "--psm", "11", "tsv",
            ], capture_output=True, text=True, encoding="utf-8", check=True,
                env=dict(os.environ, OMP_THREAD_LIMIT="1"), timeout=20)
            samples.append(list(_lines(result.stdout, width, height)))
    return _timed_filters(samples, step, w, h, scale)
