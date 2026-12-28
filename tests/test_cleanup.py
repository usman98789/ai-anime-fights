"""Source cleanup must happen on original pixels and only in identified regions."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import numpy as np

from tools.cleanup import _lines, _timed_filters, reviewed, source_cleanup
from tools.fightedit import FONT


class TextCleanupTest(unittest.TestCase):
    def test_reviewed_layout_scales_and_rejects_aspect_change(self):
        self.assertEqual(reviewed("igDhWVxQeBsP0", 1440, 1080), "crop=iw:844:0:80")
        self.assertEqual(reviewed("igDhWVxQeBsP0", 720, 540), "crop=iw:422:0:40")
        self.assertIsNone(reviewed("igDhWVxQeBsP0", 1080, 1920))
        self.assertEqual(reviewed("igDhWCeUliKQR", 960, 540).count("delogo="), 2)

    def test_confidence_and_grouping(self):
        rows = ("level\tblock_num\tpar_num\tline_num\tleft\ttop\twidth\theight\tconf\ttext\n"
                "5\t1\t1\t1\t20\t80\t60\t20\t92\tHello\n"
                "5\t1\t1\t1\t90\t80\t70\t20\t85\tworld\n"
                "5\t1\t1\t2\t100\t50\t60\t12\t31\tnoise\n")
        self.assertEqual(list(_lines(rows, 512, 320)), [(20, 80, 160, 100)])

    def test_timed_masks_stop_and_are_bounded(self):
        box = [(0, 60, 54, 80)]
        filters = _timed_filters([[], box, [], box, [], [], [], box], .5, 240, 160, .5)
        self.assertEqual(filters.count("delogo=x=2:y=110:w=116:h=48"), 2)
        self.assertIn("between(t,0.325,2.175)", filters)
        self.assertEqual(_timed_filters([[], []], .5, 800, 400, 1), "")

    @unittest.skipUnless(all(shutil.which(exe) for exe in ("ffmpeg", "ffprobe", "tesseract")),
                         "requires Tesseract and FFmpeg")
    def test_real_caption_is_removed_without_touching_the_rest(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "source.mp4"
            # The small corner marker is part of the picture, outside the text.
            subprocess.run([
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=640x360:d=1:r=8",
                "-vf", "drawbox=x=12:y=12:w=16:h=16:c=white:t=fill,"
                f"drawtext=fontfile='{FONT}':text='FINAL ROUND':fontcolor=white:fontsize=42:x=110:y=280",
                "-c:v", "libx264", str(path)
            ], check=True)
            filters = source_cleanup(path, "new")
            self.assertIn("delogo=", filters)
            frame = subprocess.check_output([
                "ffmpeg", "-v", "error", "-i", str(path), "-vf", filters,
                "-frames:v", "1", "-pix_fmt", "gray", "-f", "rawvideo", "-",
            ])
            pixels = np.frombuffer(frame, np.uint8).reshape(360, 640)
            self.assertGreater(pixels[20, 20], 230)
            self.assertLess(pixels[260:].max(), 40)
