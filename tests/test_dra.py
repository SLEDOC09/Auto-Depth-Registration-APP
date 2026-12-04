import unittest

from depthreg.dra import DepthPoint, DraFile, LogSection, ScaleRect, dumps, loads
from depthreg.names import parse_image_name


class DraFormatTest(unittest.TestCase):
    def test_round_trip_matches_neuralog_layout(self):
        dra = DraFile(
            uwi="15051001770000",
            well_name="LUE1B",
            units="F",
            scale_rect=ScaleRect(left=0, top=560, right=1699, bottom=790),
            sections=[
                LogSection(
                    image_name="15051001770000_LUE1B_Laterolog_MainPass_2in_1_2.tif",
                    description="Laterolog",
                    inches_per_100ft=2,
                    top_depth=3200,
                    base_depth=3300,
                    left=0,
                    top=800,
                    right=1699,
                    bottom=1200,
                    points=[
                        DepthPoint(3200, 150, 800),
                        DepthPoint(3300, 151, 1200),
                    ],
                )
            ],
        )
        text = dumps(dra)
        self.assertEqual(
            text,
            "\r\n".join(
                [
                    "FILE,1.0,F,DEPTHREG",
                    'WELL,"15051001770000","LUE1B",,',
                    'LOG,"15051001770000_LUE1B_Laterolog_MainPass_2in_1_2.tif","Laterolog","2"/100\'",3200.000000,0,800,3300.000000,1699,1200',
                    "CURV,0,560,1699,790",
                    "DPTH, 3200.000000, 150, 800",
                    "DPTH, 3300.000000, 151, 1200",
                    "",
                ]
            ),
        )
        parsed = loads(text)
        self.assertEqual(parsed.uwi, "15051001770000")
        self.assertEqual(parsed.well_name, "LUE1B")
        self.assertEqual(parsed.sections[0].inches_per_100ft, 2)
        self.assertEqual(parsed.sections[0].points[1].y, 1200)
        self.assertEqual(parsed.scale_rect.bottom, 790)
        self.assertEqual(dumps(parsed), text)

    def test_filename_hints(self):
        info = parse_image_name(
            "15051001770000_LUE1B_Laterolog_MainPass_2in_1_2.tif"
        )
        self.assertEqual(info.uwi, "15051001770000")
        self.assertEqual(info.well_name, "LUE1B")
        self.assertEqual(info.log_type, "Laterolog")
        self.assertEqual(info.pass_name, "MainPass")
        self.assertEqual(info.inches_per_100ft, 2)
        self.assertEqual(info.page, 1)
        self.assertEqual(info.page_count, 2)


if __name__ == "__main__":
    unittest.main()
