"""Regression coverage for extraction and comparison bugs; run with python3 test_regressions.py."""
import os
import tempfile
import unittest

import checker


class ExtractionRegressionTests(unittest.TestCase):
    def test_excel_spec_sheet_beats_longer_notes_sheet(self):
        import openpyxl
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "spec.xlsx")
            wb = openpyxl.Workbook()
            notes = wb.active
            notes.title = "Instructions"
            for i in range(12):
                notes.append(["Instruction %d" % i, "unrelated note", ""])
            spec = wb.create_sheet("Product spec")
            spec.append(["Field", "English", "Arabic"])
            spec.append(["Net weight", "500 g", "500 جم"])
            spec.append(["Ingredients", "Wheat flour", "دقيق القمح"])
            wb.save(path)

            result = checker.parse_spec(path)
            self.assertEqual(result["fields"], [("Net weight", "500 g", "500 جم")])
            self.assertEqual(result["ingredients"], [{"en": "Wheat flour", "ar": "دقيق القمح"}])

    def test_distinct_weight_fields_are_not_collapsed(self):
        spec = {
            "fields": [("Net weight", "500 g", ""), ("Gross weight", "700 g", "")],
            "ingredients": [],
        }
        label = {
            "fields": {
                "Net weight": {"en": ("500 g", 0.99)},
                "Gross weight": {"en": ("700 g", 0.99)},
            },
            "ingredients": {"en": [], "ar": []},
        }
        rows = checker.compare(spec, label)
        seen = {(r["field"], r["label"], r["status"]) for r in rows}
        self.assertIn(("Net weight", "500 g", "Match"), seen)
        self.assertIn(("Gross weight", "700 g", "Match"), seen)

    def test_compare_does_not_store_document_languages_globally(self):
        label = {"fields": {"Origin": {"en": ("Made in Egypt", 0.99)}},
                 "ingredients": {"en": [], "ar": []}}
        spec = {"fields": [("Origin", "Made in Egypt", "")], "ingredients": []}
        checker.compare(spec, label)
        self.assertNotIn("_DOC_LANGS", checker.__dict__)


class ImageRegressionTests(unittest.TestCase):
    def test_same_image_comparison_uses_temporary_inputs(self):
        from PIL import Image, ImageDraw
        import index as app
        with tempfile.TemporaryDirectory() as tmp:
            original = os.path.join(tmp, "original.png")
            jpeg = os.path.join(tmp, "reencoded.jpg")
            changed = os.path.join(tmp, "changed.png")
            image = Image.new("RGB", (320, 180), "white")
            draw = ImageDraw.Draw(image)
            draw.rectangle((20, 20, 300, 160), outline="black", width=4)
            draw.text((38, 50), "LOT 0416 500 g", fill="black")
            image.save(original)
            image.save(jpeg, quality=90)
            altered = image.copy()
            ImageDraw.Draw(altered).rectangle((180, 48, 200, 62), fill="white")
            ImageDraw.Draw(altered).text((180, 50), "600", fill="black")
            altered.save(changed)

            self.assertTrue(app._same_picture(original, jpeg))
            self.assertFalse(app._same_picture(original, changed))


if __name__ == "__main__":
    unittest.main(verbosity=2)
