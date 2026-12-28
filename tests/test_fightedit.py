"""Renderer checks using only generated shapes, colours and test tones."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw

from tools.fightedit import caption, pick_look, probe, render


class AutoEditTest(unittest.TestCase):
    def test_lowercase_domain_stays_exactly_one_line(self):
        # Check the actual glyph strings handed to Pillow, including the outline.
        draw = ImageDraw.ImageDraw.text
        with patch.object(ImageDraw.ImageDraw, "text", autospec=True, side_effect=draw) as paint:
            layer = caption("makeanime.app")
            self.assertEqual({call.args[2] for call in paint.call_args_list}, {"makeanime.app"})
            self.assertIsNotNone(layer.getbbox())
            self.assertAlmostEqual(layer.width / 1080, .80, delta=.025)
            paint.reset_mock()
            caption("Wait for it")
            self.assertEqual({call.args[2] for call in paint.call_args_list}, {"WAIT FOR IT"})

    def test_brand_is_straight_white_with_black_outline(self):
        pixels = np.asarray(caption("makeanime.app"))
        np.testing.assert_array_equal(pixels, np.asarray(caption(" MakeAnime.App ")))
        white = (pixels == (255, 255, 255, 255)).all(axis=2)
        black = (pixels == (0, 0, 0, 255)).all(axis=2)
        self.assertGreater(white.sum(), 10000)
        self.assertGreater(black.sum(), 5000)
        # The first m and last p start level even though the p descends lower.
        left, right = white[:, :100], white[:, -100:]
        self.assertAlmostEqual(np.where(left)[0].min(), np.where(right)[0].min(), delta=3)

    def test_thumbnail_drives_colour_and_rotation(self):
        with tempfile.TemporaryDirectory() as directory:
            thumb = Path(directory) / "thumb.webp"
            for colour, pair in [
                ("#999999", ("noir", "bleach")),
                ("#ff0000", ("blood", "teal")),
                ("#0000ff", ("neon", "cold")),
                ("#00ffff", ("toxic", "teal")),  # Green wins ties with blue.
                ("#ff00ff", ("teal", "gold")),  # Red wins ties with blue.
            ]:
                with self.subTest(colour=colour):
                    Image.new("RGB", (48, 72), colour).save(thumb, lossless=True)
                    self.assertEqual(tuple(pick_look(None, 1, n, thumb) for n in [0, 1]), pair)

    def test_wrap_caption_and_bound_long_words(self):
        single = caption("FINAL ROUND")
        wrapped = caption("Who wins this?")
        self.assertGreater(wrapped.height, single.height)
        long = caption("A" * 200)
        self.assertLessEqual(long.width, 1037)
        self.assertLessEqual(long.height, 538)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg and ffprobe")
class RenderTest(unittest.TestCase):
    @staticmethod
    def frame(path):
        rgb = subprocess.check_output([
            "ffmpeg", "-v", "error", "-i", str(path), "-frames:v", "1",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ])
        return np.frombuffer(rgb, np.uint8).reshape(1920, 1080, 3)

    def test_brand_clears_actual_picture_by_48_pixels_after_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            src, out = [Path(directory) / name for name in ("src.mp4", "out.mp4")]
            subprocess.run([
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=gray:s=320x240:r=30:d=0.2",
                "-c:v", "libx264", str(src),
            ], check=True)
            # The 4:3 picture becomes 16:9 after a crop. Detect its actual top
            # at the left edge and the last row of the black caption outline.
            for cleanup, top in [(None, 554), ("crop=iw:180:0:12", 656)]:
                with self.subTest(cleanup=cleanup):
                    render(src, out, look="bleach", text="makeanime.app", cleanup=cleanup)
                    gray = self.frame(out)[:, :, 1]
                    first = np.flatnonzero(gray[:, 20] > 100)[0]
                    self.assertAlmostEqual(first, top, delta=2)
                    bottom = np.where(gray[:first] < 12)[0].max() + 1
                    self.assertAlmostEqual(first - bottom, 48, delta=2)

    def test_original_audio_over_looped_mp3_at_sixty_percent(self):
        def samples(path):
            audio = subprocess.check_output([
                "ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1",
                "-ar", "48000", "-f", "f32le", "-",
            ])
            return np.frombuffer(audio, dtype="<f4")

        with tempfile.TemporaryDirectory() as directory:
            src, track, out = [Path(directory) / name for name in ("in.mp4", "track.mp3", "out.mp4")]
            # Distinct test frequencies let us measure each signal after encoding.
            # The added track starts out louder and is shorter than the clip.
            subprocess.run([
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=180x320:r=30:d=1.6",
                "-f", "lavfi", "-i", "sine=f=1000:r=48000:d=1.6", "-ac", "2",
                "-c:v", "libx264", "-c:a", "aac", str(src),
            ], check=True)
            subprocess.run([
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=2200:r=48000:d=0.6,volume=3",
                "-ac", "2", "-b:a", "160k", str(track),
            ], check=True)
            render(src, out, look="bleach", text="makeanime.app", song=track)
            y, x = np.where(self.frame(out).min(axis=2) > 230)
            self.assertAlmostEqual((x.max() + x.min()) / 2, 1080 * .5, delta=3)
            self.assertAlmostEqual((y.max() + y.min()) / 2, 1920 * .115, delta=3)
            original, mixed = samples(src), samples(out)
            video_duration = probe(out)[2]
            self.assertAlmostEqual(video_duration, 1.6, delta=1/30)
            self.assertAlmostEqual(len(mixed) / 48000, video_duration, delta=1/30)
            # Check 100 ms windows before and after the MP3 loops, outside the fades.
            # At 48 kHz, each 4,800-sample FFT bin covers 10 Hz.
            for start in (12000, 40800):
                with self.subTest(start=start):
                    reference = abs(np.fft.rfft(original[start:start + 4800])[100])
                    spectrum = abs(np.fft.rfft(mixed[start:start + 4800]))
                    self.assertGreater(reference, 10)
                    self.assertAlmostEqual(spectrum[100] / reference, 1, delta=.1)
                    # LUFS matching weights the higher frequency more strongly.
                    self.assertGreater(spectrum[220] / spectrum[100], .41)
                    self.assertLess(spectrum[220] / spectrum[100], .68)

    def test_fit_flip_caption_and_silence(self):
        with tempfile.TemporaryDirectory() as directory:
            source, normal, mirrored, thumb = [
                Path(directory) / name for name in ("src.mp4", "a.mp4", "b.mp4", "thumb.png")
            ]
            # A square clip with thin coloured stripes at its edges. Cropping
            # to fill a vertical frame would remove both stripes.
            subprocess.run([
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                "color=c=black:s=320x320:d=0.4:r=30,"
                "drawbox=x=0:y=0:w=40:h=320:color=red:t=fill,"
                "drawbox=x=280:y=0:w=40:h=320:color=blue:t=fill",
                "-f", "lavfi", "-i", "anullsrc=d=0.4", "-c:v", "libx264", "-c:a", "aac", str(source),
            ], check=True)
            Image.new("RGB", (120, 60), "#ff0000").save(thumb)
            options = dict(text="It's 50%: [GO];", thumbnail=thumb, n=1)
            render(source, normal, **options)
            # A cleanup applied on the source's left must move to the right in the export.
            result = render(source, mirrored, **options, flip=True, silent=True,
                            cleanup="drawbox=x=60:y=180:w=35:h=40:color=white:t=fill")
            self.assertEqual(result["look"], "teal")
            self.assertTrue(probe(normal)[3])
            self.assertEqual(probe(mirrored), (1080, 1920, .4, False))
            before, after = self.frame(normal), self.frame(mirrored)
            self.assertGreater(before[960, 50, 0], 180)
            self.assertGreater(after[960, 50, 2], 180)
            self.assertGreater(after[960, 1030, 0], 180)
            self.assertGreater(after[1100, 810].min(), 180)
            self.assertLess(after[1100, 270].max(), 80)

            def yellow(frame):
                r, g, b = frame[:410].transpose(2, 0, 1)
                return (r > 190) & (g > 150) & (b < 80)

            # The caption must stay in the same orientation after mirroring.
            a, b = yellow(before), yellow(after)
            self.assertGreater(a.sum(), 5000)
            self.assertLess((a ^ b).sum(), .05 * a.sum())


if __name__ == "__main__":
    unittest.main()
