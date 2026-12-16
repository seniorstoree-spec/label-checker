"""Regression coverage for extraction and comparison bugs; run with python3 test_regressions.py."""
import os
import tempfile
import unittest
from unittest.mock import patch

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


class OcrCompletenessTests(unittest.TestCase):
    def test_g_read_adds_region_rows_only_when_both_reads_agree(self):
        from PIL import Image
        import anyfields

        def result(*names):
            return {"fields": [{"name": name, "value": "value-" + name, "canon": "other"}
                               for name in names]}

        replies = [result("base"), result("base"),
                   result("agreed", "single"), result("agreed"),
                   result(), result()]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "label.png")
            Image.new("RGB", (100, 100), "white").save(path)
            with patch.object(anyfields, "_ask", side_effect=replies), \
                 patch.object(anyfields, "_crop", return_value=object()), \
                 patch.object(anyfields, "_full_box", return_value=(0, 0, 100, 100)), \
                 patch.object(anyfields, "judge_g", side_effect=lambda rows: rows):
                rows = anyfields.g_read(path)
        names = {row["name"] for row in rows}
        self.assertIn("base", names)
        self.assertIn("agreed", names)
        self.assertNotIn("single", names)

    def test_spec_reader_rejects_pagination_that_stops_making_progress(self):
        import index as app
        repeated = [{"field": "Row 1", "en": "value", "ar": "", "conf": 1.0}]
        with app.app.test_request_context("/check"), \
             patch.object(app, "spec_cached", return_value=(None, 0)), \
             patch.object(app, "read_spec_pass", return_value=(repeated, True, 20)):
            with self.assertRaisesRegex(ValueError, "stopped making progress|تعذرت متابعة"):
                app.read_spec_image("unused.jpg")

    def test_photo_fallback_uses_table_reader_only_when_it_recovers_more_rows(self):
        import index as app
        current = {"fields": [("Row %d" % i, "v", "") for i in range(2)], "ingredients": []}
        table = {"fields": [("Row %d" % i, "v", "") for i in range(9)], "ingredients": []}
        recovered = [{"field": "Row %d" % i, "en": "v", "ar": ""} for i in range(9)]
        with patch.object(app, "read_spec_image", return_value=(table, recovered)):
            spec, rows = app._spec_photo_fallback("spec.jpg", current)
        self.assertIs(spec, table)
        self.assertEqual(rows, recovered)


class ImageRegressionTests(unittest.TestCase):
    def test_prep_builds_only_the_requested_route(self):
        from PIL import Image
        import index as app
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "sample.png")
            Image.new("RGB", (80, 120), "white").save(path)
            routes = app._prep(path, [1])
            self.assertEqual([name for name, _ in routes], ["as-is"])
            self.assertFalse(os.path.exists(os.path.join(tmp, "sample_r1.jpg")))

    def test_read_once_prepares_fallback_only_when_first_read_is_short(self):
        import index as app
        for scores, expected_routes in (([999], [[0]]), ([0, 0], [[0], [1]])):
            seen = []
            def prep(path, route_indices):
                seen.append(route_indices)
                return [("route%d" % route_indices[0], path)]
            reading = {"fields": {}, "ingredients": {"ar": [], "en": []}, "reader": "test"}
            with patch.object(app, "_prep", side_effect=prep), \
                 patch.object(app, "_cached_read", return_value=reading), \
                 patch.object(app, "_read_score", side_effect=scores):
                with app.app.test_request_context("/"):
                    app._read_once("unused.png", {})
            self.assertEqual(seen, expected_routes)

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
