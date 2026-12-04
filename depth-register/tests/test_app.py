import io
import unittest
import zipfile

from app import app
from depthreg.dra import loads


class AppTest(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_sample_log_becomes_a_dra(self):
        response = self.client.post("/api/sample")
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        page = body["pages"][0]
        depths = [int(round(point["depth"])) for point in page["points"]]
        self.assertEqual(depths, list(range(2400, 3201, 100)))
        self.assertIn('WELL,"15051001770000","LUE1B",,', page["dra"])
        parsed = loads(page["dra"])
        self.assertEqual(parsed.sections[0].inches_per_100ft, 2)
        self.assertEqual(len(parsed.sections[0].points), 9)

        edited = {
            "image_name": body["filename"],
            "download_name": "edited.dra",
            "uwi": page["uwi"],
            "well_name": page["well_name"],
            "log_type": "Laterolog",
            "inches_per_100ft": 2,
            "units": "F",
            "width": page["width"],
            "scale_rect": page["scale_rect"],
            "points": page["points"],
        }
        edited["points"][0]["depth"] = 2410
        download = self.client.post("/api/dra", json=edited)
        self.assertEqual(download.status_code, 200)
        text = download.data.decode("utf-8")
        self.assertIn("DPTH, 2410.000000,", text)
        self.assertTrue(text.endswith("\r\n"))

        packed = self.client.post("/api/zip", json={"files": [edited]})
        self.assertEqual(packed.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(packed.data)) as archive:
            self.assertEqual(archive.namelist(), ["edited.dra"])


if __name__ == "__main__":
    unittest.main()
