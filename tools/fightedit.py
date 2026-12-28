#!/usr/bin/env python3
"""Render one Auto edit. Run fightedit.py --help for options."""

import argparse
import json
import math
import re
from pathlib import Path
import subprocess
import tempfile

import numpy as np
from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT = 1080, 1920
FONT = Path(__file__).resolve().parent / "fonts" / "dela.ttf"
BRAND = "makeanime.app"
MUSIC_VOLUME = 60
FIT = (f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease:"
       "force_divisible_by=2,setsar=1")
LOOKS = {
 'teal':  "eq=contrast=1.24:saturation=1.3:brightness=0.02,colorbalance=rs=-0.06:bs=0.08:rh=0.05:bh=0.05",
 'cold':  "eq=contrast=1.3:saturation=0.7,colorbalance=bs=0.14:bh=0.18:rs=-0.05,vignette=PI/4.5",
 'blood': "eq=contrast=1.4:saturation=0.85,colorbalance=rm=0.18:rh=0.14:bm=-0.08,vignette=PI/4",
 'film':  "curves=preset=vintage,eq=saturation=0.82:contrast=1.06",
 'noir':  "hue=s=0,eq=contrast=1.4:brightness=0.05,vignette=PI/4",
 'neon':  "hue=h=-16,eq=contrast=1.33:saturation=1.6:brightness=0.03",
 'gold':  "eq=contrast=1.12:saturation=1.35:brightness=0.03,colorbalance=rh=0.14:gm=0.04:bs=-0.08",
 'bleach':"eq=contrast=1.4:saturation=0.4:brightness=0.08",
 'toxic': "hue=h=12,eq=contrast=1.38:saturation=0.9,colorbalance=gm=0.12:gs=0.1:bm=-0.05,vignette=PI/4.5",
}


def probe(path):
    info = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries",
        "stream=codec_type,width,height,duration:format=duration", "-of", "json", str(path),
    ]))
    streams = info.get("streams", [])
    video = next((s for s in streams if s["codec_type"] == "video"), None)
    if not video:
        raise ValueError(f"{path} has no video stream")
    duration = float(video.get("duration") or info.get("format", {}).get("duration") or 0)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError(f"{path} has no valid duration")
    return video["width"], video["height"], duration, any(s["codec_type"] == "audio" for s in streams)


def pick_look(path, dur, n=0, thumbnail=None):
    """Use the same image, colour buckets and rotation as auto.js pickLook."""
    if thumbnail and Path(thumbnail).is_file():
        with Image.open(thumbnail) as image:
            data = np.asarray(image.convert("RGB").resize((24, 30), Image.Resampling.BILINEAR))
    else:
        # Pipe a single frame to avoid collisions between concurrent edits.
        rgb = subprocess.check_output([
            "ffmpeg", "-v", "error", "-ss", str(min(2, dur / 3)), "-i", str(path),
            "-frames:v", "1", "-vf", "scale=24:30", "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
        ])
        if not rgb:
            return "teal"
        data = np.frombuffer(rgb, dtype=np.uint8)

    pixels = data.reshape(-1, 3).astype(float)
    r, g, b = pixels.T
    hi, lo = pixels.max(axis=1), pixels.min(axis=1)
    delta = hi - lo
    light = (r * .3 + g * .59 + b * .11).mean() / 255
    sat = (delta / np.maximum(hi, 1)).mean()
    total = delta.sum() or 1
    # argmax breaks ties in RGB order, matching the JavaScript if/else.
    dominant = pixels.argmax(axis=1)
    red = delta[(dominant == 0) & (g - lo < delta * .35)].sum()
    green = delta[dominant == 1].sum()
    cool = delta[dominant == 2].sum()
    if sat < .16:
        pair = ("noir", "bleach")
    elif red / total > .42:
        pair = ("blood", "teal") if light < .36 else ("teal", "gold")
    elif green / total > .4:
        pair = ("toxic", "teal")
    elif cool / total > .45:
        pair = ("neon", "cold") if light < .4 else ("cold", "teal")
    elif light > .55:
        pair = ("film", "gold")
    else:
        pair = ("teal", "gold")
    return pair[n % 2]


def caption(text):
    """Rasterize the label once. Caption data never enters a filter expression."""
    px = round(WIDTH * .09)
    try:
        font = ImageFont.truetype(str(FONT), px)
    except OSError:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", px)
    lines = []
    words = text[:200].strip()
    if words.lower() == BRAND:
        words = BRAND
        # Match the browser's straight, outlined brand label. Crop to the ink
        # bounds so the overlay centres the visible letters, including descenders.
        px = min(px, round(px * WIDTH * .80 / font.getlength(words)))
        font = font.font_variant(size=px)
        image = Image.new("RGBA", (WIDTH, px * 2))
        ImageDraw.Draw(image).text((WIDTH / 2, px), words, font=font, anchor="mm",
                                   fill="#ffffff", stroke_width=round(px * .08), stroke_fill="#000000")
        return image.crop(image.getbbox())
    # Keep domains in their original case so the brand is displayed exactly.
    if re.fullmatch(r"[\w-]+(?:\.[\w-]+)+", words):
        if font.getlength(words) > WIDTH * .90:
            px = max(12, int(px * WIDTH * .90 / font.getlength(words)))
            font = font.font_variant(size=px)
    else:
        words = words.upper()
    for paragraph in words.splitlines():
        line = ""
        for word in paragraph.split():
            if line and font.getlength(line + " " + word) > WIDTH * .92:
                lines.append(line)
                line = ""
            if line:
                line += " "
            for ch in word:
                if line and font.getlength(line + ch) > WIDTH * .92:
                    lines.append(line)
                    line = ""
                line += ch
        if line:
            lines.append(line)
    if not lines:
        raise ValueError("Empty caption")

    spacing = round(px * 1.18)
    height = spacing * len(lines) + px
    width = WIDTH + round(.14 * height) + px
    image = Image.new("RGBA", (width, height))
    draw = ImageDraw.Draw(image)
    # Match the offset shadow, white border, yellow fill and slant in studio.js.
    for offset_x, offset_y, stroke, edge, fill in [
        (.05, .06, .17, "#0f0e11", "#0f0e11"),
        (0, 0, .085, "#ffffff", "#ffd60a"),
    ]:
        for i, line in enumerate(lines):
            draw.text((width / 2 + offset_x * px, (i + .5) * spacing + px / 2 + offset_y * px),
                      line, font=font, anchor="mm", fill=fill,
                      stroke_width=round(px * stroke), stroke_fill=edge)
    image = image.transform(image.size, Image.Transform.AFFINE,
                            (1, .14, -.07 * height, .07, 1, -.035 * width),
                            resample=Image.Resampling.BICUBIC)
    image = image.crop(image.getbbox())
    image.thumbnail((round(WIDTH * .96), round(HEIGHT * .28)), Image.Resampling.LANCZOS)
    return image


def song_start(path):
    """Pick the strongest 20-second stretch of a local track in quarter-second steps."""
    raw = subprocess.check_output([
        "ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", "11025", "-f", "f32le", "-",
    ])
    samples = np.frombuffer(raw, np.float32)
    hop = 11025 // 4
    if len(samples) < hop * 8:
        return 0.0
    energy = np.array([np.sqrt(np.mean(samples[i:i + hop] ** 2))
                       for i in range(0, len(samples) - hop, hop)])
    power = energy + 1.5 * np.maximum(0, np.diff(energy, prepend=energy[:1]))
    scores = np.convolve(power, np.ones(min(80, len(power))), mode="valid")
    return int(scores.argmax()) / 4.0


def loudness(path, *, start=0, duration=None):
    """Measure an audio segment in LUFS without reading video frames."""
    args = ["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-ss", str(start)]
    if duration:
        args.extend(["-t", str(duration)])
    result = subprocess.run(args + [
        "-i", str(path), "-map", "0:a:0", "-vn", "-af", "ebur128=framelog=verbose",
        "-f", "null", "-"
    ], capture_output=True, text=True, check=True)
    measured = re.findall(r"I:\s+(-?[0-9.]+) LUFS", result.stderr)
    if not measured:
        raise ValueError("Could not measure audio level")
    return float(measured[-1])


def foreground_top(path, cleanup):
    """Measure the actual fitted picture, including rotation and cleanup crops."""
    # Use the same FFmpeg chain as the foreground instead of guessing crop math.
    filters = f"{cleanup},{FIT}" if cleanup else FIT
    info = subprocess.check_output([
        "ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:v:0",
        "-vf", filters, "-frames:v", "1", "-f", "framecrc", "-",
    ], text=True)
    dims = re.search(r"^#dimensions\s+0:\s*\d+x(\d+)", info, re.MULTILINE)
    if not dims:
        raise ValueError("Could not determine the fitted picture height.")
    # The yuv420p overlay rounds its vertical position down to an even pixel.
    return 2 * ((HEIGHT - int(dims.group(1))) // 4)


def render(inp, out, *, look="auto", text="", flip=False, n=0, thumbnail=None,
           silent=False, song=None, musicvol=MUSIC_VOLUME, clipvol=100, cleanup=None):
    """Render one video. cleanup is a trusted, locally constructed FFmpeg filter chain."""
    w, h, dur, has_audio = probe(inp)
    if look not in LOOKS:
        look = pick_look(inp, dur, n, thumbnail)

    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(inp)]
    # Flip before splitting. Fit even square and slightly wide videos without
    # losing their sides. Blur at low resolution like the browser renderer.
    # Cleanup coordinates and timestamps belong to the original source.
    transform = (cleanup + "," if cleanup else "") + "fps=30," + ("hflip," if flip else "")
    filters = [
        f"[0:v:0]{transform}split=2[a][b]",
        "[a]scale=68:120:force_original_aspect_ratio=increase,crop=68:120,"
        "gblur=sigma=2,eq=contrast=0.45:brightness=-0.275:saturation=0.45,"
        "scale=1080:1920,setsar=1[bg]",
        f"[b]{FIT}[fg]",
        f"[bg][fg]overlay=(W-w)/2:(H-h)/2,{LOOKS[look]}[look]",
    ]
    audio = None
    if song and not silent:
        start = song_start(song)
        cmd += ["-stream_loop", "-1", "-ss", f"{start:.2f}", "-i", str(song)]
        # Set one gain for the whole song to preserve the dynamics of speech and hits.
        # At the default 60%, the music sits about 4.4 dB below the source.
        gain = musicvol / 100
        if has_audio and clipvol > 0:
            delta = loudness(inp, duration=dur) - loudness(song, start=start, duration=dur)
            gain *= 10 ** (max(-24, min(12, delta)) / 20)
        fade = min(.65, dur / 4)
        fmt = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"
        filters.append(f"[1:a:0]{fmt},volume={gain:.6f},afade=t=in:d={min(.12,fade):.3f},"
                       f"afade=t=out:st={dur-fade:.3f}:d={fade:.3f}[music]")
        audio = "[music]"
        if has_audio and clipvol > 0:
            filters += [
                f"[0:a:0]{fmt},volume={clipvol/100:.4f}[clip]",
                "[clip][music]amix=inputs=2:duration=longest:normalize=0,"
                "alimiter=limit=0.85:level=false:latency=true[aout]",
            ]
            audio = "[aout]"
    elif has_audio and not silent:
        audio = "0:a:0"

    with tempfile.TemporaryDirectory() as tmp:
        video = "[look]"
        if text.strip():
            layer = Path(tmp) / "caption.png"
            label = caption(text)
            label.save(layer)
            idx = 2 if song and not silent else 1
            cmd += ["-i", str(layer)]
            if text.strip().lower() == BRAND:
                y = max(round(HEIGHT * .115 - label.height / 2),
                        foreground_top(inp, cleanup) - 48 - label.height)
            else:
                y = round(HEIGHT * .17 - label.height / 2)
            filters.append(f"[look][{idx}:v:0]overlay=(W-w)/2:{y}[txt]")
            video = "[txt]"
        cmd += ["-filter_complex", ";".join(filters), "-map", video]
        if audio:
            cmd += ["-map", audio, "-c:a", "aac", "-b:a", "192k"]
        else:
            cmd += ["-an"]
        cmd += ["-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
                "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)]
        subprocess.run(cmd, check=True)
    return {"look": look, "land": w / h > 1.1, "dur": round(dur, 2), "out": str(out)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inp")
    parser.add_argument("out")
    parser.add_argument("--look", default="auto", help="auto or " + ", ".join(LOOKS))
    parser.add_argument("--text", default="")
    parser.add_argument("--song")
    parser.add_argument("--musicvol", type=float, default=MUSIC_VOLUME)
    parser.add_argument("--clipvol", type=float, default=100)
    parser.add_argument("--flip", action="store_true", help="Flip video left to right before captioning")
    parser.add_argument("--n", type=int, default=0, help="Dashboard clip index for look rotation")
    parser.add_argument("--thumbnail", help="Choose Auto edit colours from this dashboard thumbnail")
    parser.add_argument("--silent", action="store_true", help="Omit all audio, including any supplied song")
    print(json.dumps(render(**vars(parser.parse_args()))))


if __name__ == "__main__":
    main()
