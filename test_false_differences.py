"""The four false-difference classes reported on 2026-12-20, and the cases that must still come out different.

Run with: python3 test_false_differences.py
"""
import unittest

import anyfields
import hosted
import index
import langkit


SPEC = {"fields": [
    ("product name", "", "سكر بودرة فائق النعومة"),
    ("shelf life", "", "عامان من تاريخ الإنتاج المطبوع على العبوة الوزن الصافى: ٢٥ جرام مضاف نشا بحد أقصى ٥٪ بالوزن"),
    ("registration no", "", "٨٠٥ -٦١٣ - ٢٦٤"),
    ("storage", "", "(يحفظ في مكان بارد جاف بعيدا عن أشعة الشمس المباشرة) الشركة غير مسئولة عن سوء التخزين والتداول)"),
    ("origin", "", "مصر م .ق . م ٢٠٠٥/١٩٠٣ تعبئة شركة العبد للإستثمار والتصنيع وتجارة الحلوى"),
], "ingredients": []}

LAB_TEXT = "\n".join([
    "سكر بودرة فائق النعومة",
    "الصلاحية : عامان من تاريخ الإنتاج المطبوع على العبوة",
    "الوزن الصافى: ٢٥ جرام مضاف نشا بحد أقصى ٥٪ بالوزن",
    "رقم التسجيل الضريبي ٨٠٥-٦١٣ = ٢٦٤",
    "(يحفظ في مكان بارد جاف بعيدا عن أشعة الشمس المباشرة)",
    "الشركة غير مسئولة عن سوء التخزين والتداول)",
    "sugar15 gm. . [14].pdf 1 21/10/2025",
    "3113 PM",
    "صنع فى مصر م .ق.م ١٩٠٣ / ٢٠٠٥",
    "تعبئة شركة العبد للإستسمار والتصنيع وتجارة الحلوى",
    "(المنطقة الصناعية - الشرابية) - (المنطقة الصناعية - أبو رواش) - القاهرة",
])

LAB = {"fields": {
    "shelf life": {"en": (None, 0), "ar": ("عامان من تاريخ الإنتاج المطبوع على العبوة", 0.95)},
    "registration no": {"en": (None, 0), "ar": ("رقم التسجيل الضريبي ٨٠٥-٦١٣ = ٢٦٤", 0.95)},
    "storage": {"en": (None, 0), "ar": ("(يحفظ في مكان بارد جاف بعيدا عن أشعة الشمس المباشرة)", 0.95)},
    "origin": {"en": (None, 0), "ar": ("صنع فى مصر م .ق.م ١٩٠٣ / ٢٠٠٥", 0.95)},
}, "text": LAB_TEXT}


def rows_for(pairs):
    return [dict(field=f, lang="ar", spec=s, label=l, status="Different", note="", fix="")
            for f, s, l in pairs]


class FalseDifferenceTests(unittest.TestCase):
    def test_same_sentences_in_the_other_order_are_not_a_difference(self):
        a = "يحفظ في مكان بارد جاف بعيدا عن أشعة الشمس المباشرة"
        b = "الشركة غير مسئولة عن سوء التخزين والتداول)"
        spec = {"fields": [("storage", "", a + " " + b)], "ingredients": []}
        lab = {"fields": {"storage": {"en": (None, 0), "ar": (b + " " + a, .95)}},
               "text": a + "\n" + b}
        rows = rows_for([("storage", a + " " + b, b + " " + a)])
        out = anyfields.reconcile(rows, spec, lab)
        self.assertEqual(out[0]["status"], "Match")

    def test_one_line_on_the_reference_and_two_on_the_label_is_not_a_difference(self):
        rows = rows_for([("shelf life",
                          "عامان من تاريخ الإنتاج المطبوع على العبوة الوزن الصافى: ٢٥ جرام مضاف نشا بحد أقصى ٥٪ بالوزن",
                          "عامان من تاريخ الإنتاج المطبوع على العبوة")])
        out = anyfields.reconcile(rows, SPEC, LAB)
        self.assertEqual(out[0]["status"], "Match")

    def test_a_field_cut_from_the_other_line_is_not_a_difference(self):
        rows = rows_for([("storage",
                          "(يحفظ في مكان بارد جاف بعيدا عن أشعة الشمس المباشرة) الشركة غير مسئولة عن سوء التخزين والتداول)",
                          "(يحفظ في مكان بارد جاف بعيدا عن أشعة الشمس المباشرة)")])
        out = anyfields.reconcile(rows, SPEC, LAB)
        self.assertEqual(out[0]["status"], "Match")

    def test_hamza_and_alef_maksura_alone_are_never_a_difference(self):
        rows = rows_for([("shelf life", "عامان من تاريخ الإنتاج المطبوع على العبوة",
                          "عامان من تاريخ الانتاج المطبوع علي العبوة")])
        index._mark_rows(rows)
        self.assertEqual(rows[0].get("hlc_ref"), None)
        self.assertEqual(rows[0].get("hlc_lab"), None)

    def test_the_print_stamp_is_not_spec_data(self):
        lines = ["سكر بودرة فائق النعومة", "الصلاحية: عامان من تاريخ الإنتاج المطبوع على العبوة",
                 "Bagar25 gn.pdf 1 03/11/2026 2:59 FM", "(يحفظ في مكان بارد جاف بعيدا عن أشعة الشمس المباشرة)"]
        rows = hosted.spec_rows_from_block(lines)
        for r in rows:
            for cell in (r.get("en") or "", r.get("ar") or ""):
                self.assertNotIn(".pdf", cell)
                self.assertNotIn("03/11/2026", cell)
        self.assertTrue(hosted.is_artwork_stamp("sugar15 gm. . [14].pdf 1 21/10/2025"))
        self.assertTrue(hosted.is_artwork_stamp("3113 PM"))
        self.assertFalse(hosted.is_artwork_stamp("صنع فى مصر م .ق.م ١٩٠٣ / ٢٠٠٥"))

    def test_a_real_number_difference_stays_a_difference(self):
        spec = {"fields": [("net weight", "900 g", "٩٠٠ جرام")], "ingredients": []}
        lab = {"fields": {"net weight": {"en": ("1 kg", .9), "ar": ("١ كجم", .9)}}, "text": "الوزن الصافي ١ كجم"}
        rows = rows_for([("net weight", "٩٠٠ جرام", "١ كجم")])
        out = anyfields.reconcile(rows, spec, lab)
        self.assertEqual(out[0]["status"], "Different")

    def test_a_missing_storage_instruction_stays_a_difference(self):
        spec = {"fields": [("storage", "", "يحفظ في الثلاجة")], "ingredients": []}
        lab = {"fields": {"storage": {"en": (None, 0), "ar": ("يحفظ في مكان بارد جاف", .9)}},
               "text": "يحفظ في مكان بارد جاف"}
        rows = rows_for([("storage", "يحفظ في الثلاجة", "يحفظ في مكان بارد جاف")])
        out = anyfields.reconcile(rows, spec, lab)
        self.assertEqual(out[0]["status"], "Different")

    def test_a_missing_word_is_never_covered_by_another_short_word(self):
        # the label lost the word بارد from its storage line; "بحد" from another line is one letter away and
        # must never stand in for it, or a real loss would read as a match
        spec = {"fields": [("storage", "", "(يحفظ في مكان بارد جاف بعيدا عن أشعة الشمس المباشرة)")], "ingredients": []}
        lab = {"fields": {"storage": {"en": (None, 0), "ar": ("(يحفظ في مكان جاف بعيدا عن أشعة الشمس المباشرة)", .9)}},
               "text": "(يحفظ في مكان جاف بعيدا عن أشعة الشمس المباشرة)\nالوزن الصافى: ٢٥ جرام مضاف نشا بحد أقصى ٥٪ بالوزن"}
        rows = rows_for([("storage", "(يحفظ في مكان بارد جاف بعيدا عن أشعة الشمس المباشرة)",
                          "(يحفظ في مكان جاف بعيدا عن أشعة الشمس المباشرة)")])
        out = anyfields.reconcile(rows, spec, lab)
        self.assertEqual(out[0]["status"], "Different")

    def test_english_strictness_is_untouched(self):
        spec = {"fields": [("ingredients", "Sugar, salt", "")], "ingredients": []}
        lab = {"fields": {"ingredients": {"en": ("Sugar salt", .9), "ar": (None, 0)}}, "text": "Sugar salt"}
        rows = rows_for([("ingredients", "Sugar, salt", "Sugar salt")])
        out = anyfields.reconcile(rows, spec, lab)
        self.assertEqual(out[0]["status"], "Different")

    def test_a_word_read_two_ways_is_a_spelling_note_not_a_difference(self):
        spec = {"fields": [("origin", "", "تعبئة شركة العبد للإستثمار والتصنيع")], "ingredients": []}
        lab = {"fields": {"origin": {"en": (None, 0), "ar": ("تعبئة شركة العبد للإستسمار والتصنيع", .9)}},
               "text": "تعبئة شركة العبد للإستسمار والتصنيع"}
        rows = rows_for([("origin", "تعبئة شركة العبد للإستثمار والتصنيع", "تعبئة شركة العبد للإستسمار والتصنيع")])
        out = anyfields.reconcile(rows, spec, lab)
        self.assertIn(out[0]["status"], ("Match", "Spelling"))


class LanguageTests(unittest.TestCase):
    LAB_LINES = [
        "سكر بودرة فائق النعومة",
        "الصلاحية : عامان من تاريخ الإنتاج المطبوع على العبوة",
        "sugar15 gm. . [14].pdf 1 21/10/2025",
        "3113 PM",
        "CALL US",
        "17111",
        "@BabdpatisserieEgypt",
        "صنع فى مصر م .ق.م ١٩٠٣ / ٢٠٠٥",
    ]

    def test_latin_fragments_do_not_make_an_arabic_label_english(self):
        import langkit
        self.assertEqual(langkit.doc_lang(self.LAB_LINES), "ar")
        self.assertGreater(langkit.doc_langs(self.LAB_LINES)["ar"], langkit.doc_langs(self.LAB_LINES).get("en", 0))

    def test_a_pure_arabic_and_a_pure_french_document_share_no_language(self):
        import langkit
        ar = langkit.doc_langs(["سكر بودرة فائق النعومة", "الصلاحية: عامان من تاريخ الإنتاج", "صنع فى مصر"])
        fr = langkit.doc_langs(["Sucre glace extra fin", "Ingredients: sucre", "Fabrique en Egypte", "Valable 24 mois"])
        self.assertFalse(set(ar) & set(fr))

    def test_the_sugar_pair_compares_and_does_not_refuse(self):
        # the exact two documents he compared: both Arabic, one with Latin fragments inside it
        import io, os, re, sys
        os.environ.setdefault("DATA_BACKEND", "memory")
        from index import app
        c = app.test_client()
        # both sides as text: the same check the app runs on two readings, without a reader call
        import anyfields, checker
        spec = {"fields": [("storage", "", "(يحفظ في مكان بارد جاف بعيدا عن أشعة الشمس المباشرة)")], "ingredients": []}
        lab = {"fields": {"storage": {"en": (None, 0), "ar": ("(يحفظ في مكان بارد جاف بعيدا عن أشعة الشمس المباشرة)", .9)}},
               "text": "\n".join(self.LAB_LINES)}
        rows = anyfields.finalize(rows_for([("storage", spec["fields"][0][2], lab["fields"]["storage"]["ar"][0])]), spec, lab)
        self.assertNotEqual(rows[0]["status"], "Languages")


if __name__ == "__main__":
    unittest.main(verbosity=2)
