import unittest

from depthreg.register import dra_text, registration_for_frame
from depthreg.sample import render_sample_log, sample_depths


class RecognizeSampleLogTest(unittest.TestCase):
    def test_reads_depth_track_and_writes_dra(self):
        image = render_sample_log()
        image.save("/tmp/sample_laterolog.tif", compression="tiff_lzw", dpi=(200, 200))
        filename = "15051001770000_LUE1B_Laterolog_MainPass_2in_1_2.tif"
        dra, recognition, warnings = registration_for_frame(image, filename)
        found = [int(round(hit.depth)) for hit in recognition.hits]
        expected = sample_depths()
        self.assertEqual(found, expected, warnings)
        # Numbers are drawn on y = 640, 1040, 1440, ... at 4 px/ft.
        for index, hit in enumerate(recognition.hits):
            self.assertAlmostEqual(hit.y, 640 + index * 400, delta=4)
        self.assertIsNotNone(dra)
        text = dra_text(dra)
        self.assertIn("FILE,1.0,F,DEPTHREG", text)
        self.assertIn('WELL,"15051001770000","LUE1B",,', text)
        self.assertIn('"2"/100\'"', text)
        self.assertIn("Laterolog", text)
        self.assertNotIn("DPTH, 1000", text)
        self.assertNotIn("DPTH, 10.", text)
        self.assertEqual(text.count("DPTH,"), len(expected))


if __name__ == "__main__":
    unittest.main()
