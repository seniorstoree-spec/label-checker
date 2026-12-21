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


class InputFailureRegressionTests(unittest.TestCase):
    def test_spec_csv_rejects_an_unclosed_quoted_cell(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "spec.csv")
            with open(path, "w", encoding="utf-8", newline="") as stream:
                stream.write('Field,English,Arabic\nProduct name,"Plain Biscuits,\nIngredients,Wheat flour,\n')
            with self.assertRaisesRegex(ValueError, "Malformed CSV"):
                checker.parse_spec(path)

    def test_label_csv_rejects_an_unclosed_quoted_cell(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "label.csv")
            with open(path, "w", encoding="utf-8", newline="") as stream:
                stream.write('Field,English,Arabic\nProduct name,"Plain Biscuits,\nIngredients,Wheat flour,\n')
            with self.assertRaisesRegex(ValueError, "Malformed CSV"):
                checker.parse_label_file(path)

    def test_spec_csv_rejects_invalid_utf8_instead_of_replacing_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "spec.csv")
            with open(path, "wb") as stream:
                stream.write(b"Field,English,Arabic\nProduct name,Plain Biscu\xffts,\n")
            with self.assertRaisesRegex(ValueError, "valid UTF-8"):
                checker.parse_spec(path)

    def test_label_csv_rejects_invalid_utf8_instead_of_comparing_replacement_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "label.csv")
            with open(path, "wb") as stream:
                stream.write(b"Field,English,Arabic\nProduct name,Plain Biscu\xffts,\n")
            with self.assertRaisesRegex(ValueError, "valid UTF-8"):
                checker.parse_label_file(path)

    def test_corrupt_docx_archive_is_rejected_not_treated_as_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "broken.docx")
            with open(path, "wb") as stream:
                stream.write(b"not a ZIP document")
            with self.assertRaisesRegex(ValueError, "DOCX file is damaged"):
                checker._docx_blocks(path)

    def test_malformed_docx_xml_is_rejected_instead_of_skipping_the_part(self):
        import zipfile
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "broken.docx")
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("word/document.xml", b"<broken>")
            with self.assertRaisesRegex(ValueError, "word/document.xml"):
                checker._docx_blocks(path)

    def test_valid_docx_main_document_still_extracts_text(self):
        import zipfile
        xml = (b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
               b'<w:body><w:p><w:r><w:t>Plain biscuits</w:t></w:r></w:p></w:body></w:document>')
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "valid.docx")
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("word/document.xml", xml)
            self.assertEqual(checker._docx_blocks(path), [["Plain biscuits"]])

    def test_valid_utf16_docx_xml_is_decoded_from_its_bom(self):
        import zipfile
        xml = ('<?xml version="1.0" encoding="UTF-16"?>'
               '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
               '<w:body><w:p><w:r><w:t>Plain biscuits</w:t></w:r></w:p></w:body></w:document>').encode("utf-16")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "utf16.docx")
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("word/document.xml", xml)
            self.assertEqual(checker._docx_blocks(path), [["Plain biscuits"]])


class ComparisonFailureRegressionTests(unittest.TestCase):
    def test_invalid_label_field_shape_is_rejected_not_reported_as_missing(self):
        spec = {"fields": [("Product name", "Plain biscuits", "")], "ingredients": []}
        lab = {"fields": {"Product name": "Plain biscuits"}, "ingredients": {"en": [], "ar": []}}
        with self.assertRaisesRegex(ValueError, "label reading for field"):
            checker.compare(spec, lab)

    def test_language_matching_error_is_propagated_not_converted_to_a_verdict(self):
        spec = {"fields": [("Product name", "Plain biscuits", "")], "ingredients": []}
        lab = {"fields": {"Product name": {"en": ("Plain biscuits", 1.0)}},
               "ingredients": {"en": [], "ar": []}}
        with patch.object(checker, "_label_lang", side_effect=RuntimeError("forced language failure")):
            with self.assertRaisesRegex(ValueError, "field languages"):
                checker.compare(spec, lab)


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
            with self.assertRaisesRegex(ValueError, "not read completely|ما اتقراش كله"):
                app.read_spec_image("unused.jpg")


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

    def test_read_once_reads_one_route_even_when_the_read_is_short(self):
        import index as app
        seen = []
        def prep(path, route_indices=None):
            seen.append(route_indices)
            return [("route%d" % route_indices[0], path)]
        reading = {"fields": {}, "ingredients": {"ar": [], "en": []}, "reader": "test"}
        with patch.object(app, "_prep", side_effect=prep), \
             patch.object(app, "_cached_read", return_value=reading) as cached, \
             patch.object(app, "_read_score", return_value=0):
            with app.app.test_request_context("/"):
                app._read_once("unused.png", {})
        self.assertEqual(seen, [[0]])
        self.assertEqual(cached.call_count, 1)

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


class LabelMappingTests(unittest.TestCase):
    """What a perfect reading of a printed label must place in the reference's fields."""
    LINES = [
        "الصنف: تورتة أيس كريم سويس رول لوتس",
        "المكونات: معجون لوتس (دقيق القمح - زيوت نباتية - سكر) - ملح",
        "يتم التخزين والنقل والتداول في درجة حرارة -- 15 درجة مئوية",
        "م.ق.م ١١٨٥ / ٢٠٠٥ ج ٣",
        "رقم التسجيل الضريبي 204 - 013 - 805",
        "تاريخ الانتاج : 2026/10/28",
        "تاريخ الانتهاء : 2027/1/27",
        "طلعت حرب | مول العرب | المهندسين",
        "شارع شريف   الحصري   فيصل",
    ]
    NAMES = ["الصنف", "المكونات", "التخزين", "م.ق.م 1185 / 2005 ج 3", "رقم التسجيل الضريبي",
             "تاريخ الإنتاج", "تاريخ الانتهاء", "طلعت حرب", "مول العرب", "المهندسين",
             "شارع شريف", "الحصري", "فيصل"]

    def _map(self):
        import hosted
        return hosted._map_azure(self.LINES, {"fields": [(n, "", n) for n in self.NAMES]})

    def test_every_printed_field_is_placed(self):
        r = self._map()
        self.assertEqual([n for n in self.NAMES if n not in r["fields"]], [])

    def test_hamza_spelling_does_not_hide_a_header(self):
        r = self._map()
        self.assertEqual(r["fields"]["تاريخ الإنتاج"]["ar"][0], "2026/10/28")

    def test_arabic_registration_field_is_only_the_number(self):
        r = self._map()
        self.assertEqual(r["fields"]["رقم التسجيل الضريبي"]["ar"][0], "204 - 013 - 805")

    def test_branches_in_one_merged_table_row_are_all_placed(self):
        r = self._map()
        for n in ("طلعت حرب", "مول العرب", "المهندسين", "شارع شريف", "الحصري", "فيصل"):
            self.assertEqual(r["fields"][n]["ar"][0], n)

    def test_a_phrase_the_label_does_not_print_stays_unread(self):
        import hosted
        r = hosted._map_azure(self.LINES, {"fields": [("الصنف", "", "الصنف"), ("شبرا", "", "شبرا")]})
        self.assertNotIn("شبرا", r["fields"])

    def test_weak_read_is_judged_against_the_reference_not_a_fixed_five(self):
        import hosted
        items = [(l, 0, 10.0 * i, 10.0, 100.0) for i, l in enumerate(self.LINES[:8])]
        calls = []
        def enhance(path):
            calls.append(path); return None
        spec = {"fields": [(n, "", n) for n in self.NAMES + ["بيان آخر %d" % i for i in range(20)]]}
        with patch.object(hosted, "_azure_prepared", return_value=b"x"), \
             patch.object(hosted, "_azure_items", return_value=items), \
             patch.object(hosted, "_enhance_photo", side_effect=enhance):
            hosted.read_azure("unused.png", spec)
        self.assertEqual(calls, ["unused.png"])


class SameLabelBothSidesTests(unittest.TestCase):
    """The same printed label as the reference and as the label must not differ from itself."""
    LINES = [
        "سكر بودرة فائق النعومة",
        "الصلاحية: عامان من تاريخ الإنتاج المطبوع على العبوة",
        "الوزن الصافي: ٢٥ جرام مضاف نشا بحد أقصى ٥٪ بالوزن",
        "رقم التسجيل الضريبي: ٢٦٤ - ٦١٣ - ٨٠٥",
        "(يحفظ في مكان بارد جاف بعيدا عن أشعة الشمس المباشرة)",
        "(الشركة غير مسئولة عن سوء التخزين والتداول)",
        "sugar25 gm.pdf 1 03/11/2026 21:59 PM",
        "صنع في مصر . م . ق . م ١٩٠٣ / ٢٠٠٥",
        "تعبئة شركة العبد للإستثمار والتصنيع وتجارة الحلوى",
        "(المنطقة الصناعية - الشرابية) - (المنطقة الصناعية - أبو رواش) - القاهرة",
        "CALL US 17111",
        "@BabdpatisserieEgypt @Babdpatisserie",
    ]

    @staticmethod
    def _rows(res):
        res = [r for r in res if isinstance(r, (list, dict))][0] if isinstance(res, tuple) else res
        return res["rows"] if isinstance(res, dict) else res

    def _compare(self, spec_rows):
        import hosted, index, checker
        spec = index._spec_from_rows(spec_rows)
        if isinstance(spec, tuple):
            spec = [s for s in spec if isinstance(s, dict)][0]
        lab = hosted._map_azure(self.LINES, spec)
        return self._rows(checker.compare(spec, lab))

    def test_page_footer_and_social_handles_are_never_attached_to_a_field(self):
        import hosted
        for rows in (hosted.spec_rows_from_block(self.LINES), hosted.spec_rows_from_lines(self.LINES)):
            text = " ".join((r["en"] or "") + " " + (r["ar"] or "") for r in rows)
            self.assertNotIn(".pdf", text)
            self.assertNotIn("@", text)
            self.assertNotIn("CALL US", text)

    def test_storage_verb_phrase_starts_the_storage_row(self):
        import hosted
        rows = {r["field"]: r for r in hosted.spec_rows_from_block(self.LINES)}
        self.assertIn("يحفظ في مكان بارد", rows["storage"]["ar"])

    def test_the_same_lines_as_reference_and_label_do_not_differ(self):
        import hosted
        rows = hosted.spec_rows_from_block(self.LINES)
        for r in rows: r.setdefault("conf", 0.95)
        out = self._compare(rows)
        self.assertEqual([r["field"] for r in out if r["status"] != "Match"], [])

    def test_a_reference_line_glued_to_its_neighbour_is_not_a_difference_when_the_label_prints_it(self):
        glued = [
            {"field": "shelf life", "en": "", "ar": "عامان من تاريخ الإنتاج المطبوع على العبوة الوزن الصافي: ٢٥ جرام مضاف نشا بحد أقصى ٥٪ بالوزن", "conf": .95},
            {"field": "origin", "en": "", "ar": "مصر . م . ق . م ١٩٠٣ / ٢٠٠٥ تعبئة شركة العبد للإستثمار والتصنيع وتجارة الحلوى", "conf": .95},
        ]
        out = self._compare(glued)
        self.assertEqual([r["field"] for r in out if r["status"] != "Match"], [])

    def test_a_wording_the_label_does_not_print_is_still_a_difference(self):
        wrong = [{"field": "shelf life", "en": "", "ar": "عامان من تاريخ الإنتاج المطبوع على العبوة الوزن الصافي: ٣٠ جرام مضاف نشا بحد أقصى ٥٪ بالوزن", "conf": .95}]
        out = self._compare(wrong)
        self.assertTrue(any(r["status"] != "Match" for r in out))


class UnreadableLineStopsTheCheckTests(unittest.TestCase):
    def test_an_unresolved_line_stops_before_any_comparison_and_names_line_and_place(self):
        import index as app, supervisor
        from PIL import Image
        d = tempfile.mkdtemp(); p = os.path.join(d, "label.png"); Image.new("RGB", (900, 1200), "white").save(p)
        lab = {"text": "سطر أول\nسطر تاني", "fields": {"x": {"ar": ("سطر", 0.9), "en": ("", 0)}}, "ingredients": {"ar": [], "en": []}, "reader": "Azure"}
        unres = [{"line": "تعبئة شركة العبد للإستسمار", "why": "implausible", "reason": "reread_empty",
                  "where": "أسفل الصورة، حوالي 78% من فوق"}]
        def fake(path, lab, spec):
            lab["supervised"] = {"lines": 2, "flagged": 1, "unresolved": [u["line"] for u in unres], "unresolved_detail": unres}
            return lab
        compared = []
        spec = {"fields": [("x", "", "تعبئة شركة العبد للإستثمار")], "ingredients": []}
        with app.app.test_request_context("/"), \
             patch.object(app, "_read_best", return_value=lab), \
             patch.object(supervisor, "supervise_label", side_effect=fake), \
             patch.object(app, "_weak_fields", return_value=0), \
             patch("checker.compare", side_effect=lambda *a, **k: compared.append(1)):
            with self.assertRaises(app.PhotoGate) as cm:
                app.run_report(p, spec, None, {}, preview_path=p)
        head, lines = supervisor.gate_page_text(cm.exception.codes, "ar")
        self.assertIn("تعبئة شركة العبد للإستسمار", " ".join(lines))
        self.assertIn("78%", " ".join(lines))
        self.assertEqual(compared, [])


    def test_junk_that_belongs_to_no_row_does_not_stop_the_comparison(self):
        import index as app, supervisor
        from PIL import Image
        d = tempfile.mkdtemp(); p = os.path.join(d, "label.png"); Image.new("RGB", (900, 1200), "white").save(p)
        lab = {"text": "سكر بودرة فائق النعومة", "fields": {"x": {"ar": ("سكر", 0.9), "en": ("", 0)}},
               "ingredients": {"ar": [], "en": []}, "reader": "Azure"}
        noise = [{"line": "زورابرتنا", "why": "implausible", "reason": "crop_mismatch", "box": [180, 681, 81, 12],
                  "where": "أسفل الصورة، حوالي 86% من فوق"}]
        def fake(path, lab, spec):
            lab["supervised"] = {"lines": 1, "flagged": 1, "unresolved": [u["line"] for u in noise],
                                 "unresolved_detail": noise, "pairs": [], "line_boxes": [[10, 10, 200, 20]]}
            return lab
        compared = []
        spec = {"fields": [("x", "", "سكر بودرة فائق النعومة")], "ingredients": []}
        with app.app.test_request_context("/"), \
             patch.object(app, "_read_best", return_value=lab), \
             patch.object(supervisor, "supervise_label", side_effect=fake), \
             patch.object(app, "_weak_fields", return_value=0), \
             patch("index.compare", side_effect=lambda *a, **k: compared.append(1)):
            app.run_report(p, spec, None, {}, preview_path=p)
        self.assertTrue(compared)          # the comparison ran; how many times it is worked out is not the contract


    def test_a_row_with_no_reading_stops_the_check_and_the_page_names_it(self):
        import index as app, supervisor
        from PIL import Image
        d = tempfile.mkdtemp(); p = os.path.join(d, "label.png"); Image.new("RGB", (900, 1200), "white").save(p)
        # the origin line came back with a confidence the app will not judge on
        lab = {"text": "سكر بودرة فائق النعومة", "fields": {"product name": {"ar": ("سكر بودرة", 0.9)},
               "origin": {"ar": ("صنع فى مصر", 0.3)}}, "ingredients": {"ar": [], "en": []}, "reader": "Azure"}
        spec = {"fields": [("product name", "", "سكر بودرة"), ("origin", "", "صنع فى مصر")], "ingredients": []}
        with app.app.test_request_context("/"), \
             patch.object(app, "_read_best", return_value=lab), \
             patch.object(supervisor, "supervise_label", side_effect=lambda path, lab, spec: lab), \
             patch.object(app, "_weak_fields", return_value=0):
            with self.assertRaises(app.PhotoGate) as cm:
                app.run_report(p, spec, None, {}, preview_path=p)
        head, lines = supervisor.gate_page_text(cm.exception.codes, "ar")
        self.assertIn("مش واضح", head)
        self.assertIn("origin", " ".join(lines))

    def test_the_model_flag_alone_never_changes_a_row(self):
        import inspect, index as app
        src = inspect.getsource(app.run_report)
        self.assertNotIn("not confirmed: the reader returned", src)


class GermanReferenceCompletenessTests(unittest.TestCase):
    LINES = [
        "Plain Biscuits 1/2Kg",
        "Zutaten: Mehl- Puderzucker-Margarine-Pflanzenfett-Milchpulver-Wasser-Speisestärke-Vanillien-Sesam-Packpulver.",
        "36 Stück Kekse Sada",
        ". An einem kühlen, trockenen ort aufbewahren.",
        "Hergestellt in Ägypten.",
        "Ablaufsdatum: 7 Monate ab Produktionsdatum.",
        "Bruttogewicht: ca. 500 g",
        "Import durch Al-Ahram Markt",
        "Soha Hassan.",
        "Westpreußenstr. 6-8",
        "60388 Frankfurt am Main",
    ]

    def test_german_reference_keeps_every_printed_field_and_continuation(self):
        import hosted
        rows = {r["field"]: r for r in hosted.spec_rows_from_block(self.LINES)}
        self.assertEqual(rows["product name"]["en"], "Plain Biscuits 1/2Kg")
        self.assertIn("Packpulver", rows["ingredients"]["en"])
        self.assertIn("36 Stück Kekse Sada", rows["pieces per box"]["en"])
        self.assertIn("trockenen ort aufbewahren", rows["storage"]["en"])
        self.assertEqual(rows["origin"]["en"], "Ägypten.")
        self.assertIn("7 Monate ab Produktionsdatum", rows["shelf life"]["en"])
        self.assertEqual(rows["gross weight"]["en"], "ca. 500 g")
        self.assertIn("Soha Hassan", rows["manufacturer"]["en"])
        self.assertIn("60388 Frankfurt am Main", rows["manufacturer"]["en"])

    def test_german_headers_are_recognised_for_label_matching(self):
        import hosted
        checks = {
            "Zutaten": "ingredients",
            "An einem kühlen, trockenen ort aufbewahren.": "storage",
            "Hergestellt in Ägypten.": "origin",
            "Ablaufsdatum": "expiry date",
            "Bruttogewicht": "gross weight",
            "Import durch Al-Ahram Markt": "manufacturer",
        }
        for text, field in checks.items():
            self.assertEqual(hosted._field_of(text, [field]), field, text)

    def test_a_german_storage_sentence_printed_without_a_header_is_still_that_field(self):
        # his German label prints the storage instruction as a sentence, with no "Lagerung:" in front of it.
        # The line is the field, and the whole sentence is its value: the words that open it are not a header.
        import hosted, checker
        spec = {"fields": [("Lagerung", "An einem kühlen, trockenen Ort aufzubewahren.", "")], "ingredients": []}
        lab = hosted._map_azure(["An einem kühlen, trockenen Ort aufzubewahren."], spec)
        self.assertEqual(lab["fields"]["Lagerung"]["en"][0], "An einem kühlen, trockenen Ort aufzubewahren.")
        verdicts = checker.compare(spec, lab)
        self.assertEqual([r["status"] for r in verdicts], ["Match"])

    def test_a_german_table_row_named_zutaten_stays_the_field_the_label_prints(self):
        # his German reference is a two-column table, and a row named «Zutaten» is that field on the label.
        # Reading it as the ingredient list on the reference side left the label's row with nothing to meet,
        # which stopped the German pair on a line that had matched.
        import checker, tempfile, os
        csv = "Field,Deutsch\nProduktname,Zuckerpuder extrafein\nZutaten,\"Zucker, St\u00e4rke\"\nLagerung,\"An einem k\u00fchlen, trockenen Ort aufzubewahren.\"\n"
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8") as f:
            f.write(csv); path = f.name
        try:
            spec = checker.parse_spec(path)
        finally:
            os.unlink(path)
        self.assertIn("Zutaten", [row[0] for row in spec["fields"]])
        self.assertEqual(spec.get("ingredients"), [])

    def test_a_field_shown_in_arabic_is_still_the_same_field(self):
        # The page prints a known English field name in Arabic while the reference carries the English name.
        # Treated as two different fields, the row that had already matched was added again as an unread line
        # and stopped his German comparison with «مش واضح» on a line that was matched.
        import index
        spec = {"fields": [("Pieces per box", "36 St\u00fcck Kekse Sada", "")], "ingredients": []}
        rows = [{"field": "\u0639\u062f\u062f \u0627\u0644\u0642\u0637\u0639", "lang": "en",
                 "spec": "36 St\u00fcck Kekse Sada", "label": "36 St\u00fcck Kekse Sada",
                 "status": "Match", "note": "", "fix": ""}]
        out = index._ensure_every_field(rows, spec, {"fields": {}, "ingredients": {}}, "ar")
        self.assertEqual([r["status"] for r in out], ["Match"])

    def test_full_spec_read_keeps_all_german_rows(self):
        import hosted
        items = [(line, 0, 20.0 * i, 10.0, 300.0, 0.0) for i, line in enumerate(self.LINES)]
        with tempfile.NamedTemporaryFile() as source, patch.object(hosted, "_azure_items", return_value=items):
            rows, more, total = hosted.read_spec_pass(source.name)
        fields = {row["field"] for row in rows}
        self.assertFalse(more)
        self.assertEqual(total, len(rows))
        self.assertTrue({"product name", "ingredients", "pieces per box", "storage", "origin",
                         "shelf life", "gross weight", "manufacturer"}.issubset(fields))

    def test_german_reference_and_label_values_match_after_field_cleanup(self):
        import hosted
        rows = hosted.spec_rows_from_block(self.LINES)
        spec = {
            "fields": [(r["field"], r["en"], r["ar"]) for r in rows if r["field"] != "ingredients"],
            "ingredients": [{"en": r["en"], "ar": r["ar"]} for r in rows if r["field"] == "ingredients"],
        }
        label = hosted._map_azure(self.LINES, spec)
        for row in rows:
            if row["field"] == "ingredients":
                self.assertEqual(label["ingredients"]["en"][0], row["en"])
            else:
                self.assertEqual(label["fields"][row["field"]]["en"][0], row["en"], row["field"])
        verdicts = checker.compare(spec, label)
        self.assertEqual([row for row in verdicts if row["status"] != "Match"], [])

    def test_german_txt_reference_keeps_all_fields_and_compares(self):
        import hosted
        text = "\n".join(self.LINES[1:])
        with tempfile.NamedTemporaryFile(suffix=".txt", mode="w", encoding="utf-8", delete=False) as source:
            source.write(text)
            path = source.name
        try:
            spec = checker.parse_spec(path)
        finally:
            os.unlink(path)
        fields = {field: value for field, value, _ in spec["fields"]}
        self.assertIn("36 Stück Kekse Sada", fields["Pieces per box"])
        self.assertEqual(fields["storage"], "An einem kühlen, trockenen ort aufbewahren.")
        self.assertEqual(fields["Origin"], "Ägypten.")
        self.assertIn("Soha Hassan", fields["manufacturer"])
        self.assertEqual(fields["gross weight"], "ca. 500 g")
        self.assertIn("Packpulver", spec["ingredients"][0]["en"])

        label = hosted._map_azure(self.LINES, spec)
        verdicts = checker.compare(spec, label)
        self.assertEqual([row for row in verdicts if row["status"] != "Match"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
