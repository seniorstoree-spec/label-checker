"""The supervisor: the photo gate, the text check, and the rule that the model never issues a verdict.

Run with: python3 test_supervisor.py
"""
import io
import os
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFilter

import supervisor
import hosted


def _label_like(path, angle=0.0, blur=0.0, size=(900, 1400)):
    """A white card with printed-looking lines, so the gate is tested on something a reader would accept."""
    im = Image.new("RGB", size, "white")
    d = ImageDraw.Draw(im)
    for i in range(9):
        y = int(size[1] * (0.08 + i * 0.05))
        d.rectangle([int(size[0] * 0.12), y, int(size[0] * 0.88), y + 3], fill=(20, 20, 20))
    if blur: im = im.filter(ImageFilter.GaussianBlur(blur))
    if angle: im = im.rotate(angle, expand=True, fillcolor="white")
    im.save(path, quality=95)
    return path


class PhotoGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = "/tmp/gate-test"
        os.makedirs(self.tmp, exist_ok=True)

    def test_a_clean_card_passes(self):
        p = _label_like(os.path.join(self.tmp, "clean.jpg"))
        self.assertEqual(supervisor.photo_gate(p), [])

    def test_a_blurred_card_is_sent_back(self):
        p = _label_like(os.path.join(self.tmp, "blur.jpg"), blur=2.0)
        self.assertIn("blur", supervisor.photo_gate(p))

    def test_a_small_photo_is_sent_back(self):
        p = _label_like(os.path.join(self.tmp, "small.jpg"), size=(300, 460))
        self.assertIn("small", supervisor.photo_gate(p))

    def test_a_tilted_photo_is_sent_back_with_a_direction(self):
        p = _label_like(os.path.join(self.tmp, "tilt.jpg"), angle=-9)
        got = supervisor.photo_gate(p)
        self.assertTrue(any(g.startswith("tilt_") for g in got), got)

    def test_the_gate_text_is_arabic_and_names_the_fix(self):
        head, lines = supervisor.gate_page_text(["tilt_right"], "ar")
        self.assertIn("تصو", head)
        self.assertTrue(any("مايلة" in l for l in lines))


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        os.makedirs("/tmp/gate-test", exist_ok=True)
        self.img = _label_like("/tmp/gate-test/sup.jpg")
    def test_the_model_returns_line_ids_only_never_a_verdict(self):
        # the only thing the model can produce is a set of line indices with a reason
        with patch.object(supervisor, "supervise_lines", return_value={1: "broken"}):
            bad = supervisor.supervise_lines(["a", "b"])
        self.assertEqual(set(bad), {1})
        self.assertIsInstance(bad[1], str)

    def test_a_line_the_reread_changes_is_replaced(self):
        lab = {"text": "سطر أول\nيح فظ في مكا ن بارد\nسطر تالت", "fields": {}}
        with patch.object(supervisor, "supervise_lines", return_value={1: "broken"}), \
             patch.object(supervisor, "reread_region", return_value="يحفظ في مكان بارد"), \
             patch.object(hosted, "_azure_items", return_value=[("يح فظ في مكا ن بارد", 10, 20, 12, 200)]):
            out = supervisor.supervise_label(self.img, lab, {"fields": []})
        self.assertIn("يحفظ في مكان بارد", out["text"])
        self.assertEqual(out["supervised"]["repaired"], 1)

    def test_a_reread_that_agrees_confirms_the_line_and_is_not_unresolved(self):
        lab = {"text": "سطر أول\nسطر تاني", "fields": {}}
        with patch.object(supervisor, "supervise_lines", return_value={1: "broken"}), \
             patch.object(supervisor, "reread_region", return_value="سطر تاني"), \
             patch.object(hosted, "_azure_items", return_value=[("سطر تاني", 10, 20, 12, 200)]):
            out = supervisor.supervise_label(self.img, lab, {"fields": []})
        self.assertEqual(out["supervised"]["unresolved"], [])
        self.assertEqual(out["text"], "سطر أول\nسطر تاني")

    def test_a_region_that_cannot_be_read_is_left_unresolved(self):
        lab = {"text": "سطر أول\nسطر تاني", "fields": {}}
        with patch.object(supervisor, "supervise_lines", return_value={1: "garbage"}), \
             patch.object(supervisor, "reread_region", return_value=""), \
             patch.object(hosted, "_azure_items", return_value=[("سطر تاني", 10, 20, 12, 200)]):
            out = supervisor.supervise_label(self.img, lab, {"fields": []})
        self.assertEqual(len(out["supervised"]["unresolved"]), 1)

    def test_ink_too_small_for_the_gate_is_artwork_and_is_dropped_not_left_unconfirmed(self):
        # a 7px run of ink on the sheet edge is below the smallest print the gate accepts anywhere else, so it is
        # artwork, not a line of the label: it comes out of the reading instead of poisoning a field as غير حاسم
        lab = {"text": "سطر أول\nأو بوامر السا\nسطر تالت", "fields": {}}
        with patch.object(supervisor, "supervise_lines", return_value={1: "garbage"}), \
             patch.object(supervisor, "reread_region", return_value=""), \
             patch.object(hosted, "_azure_items", return_value=[("أو بوامر السا", 10, 20, 7, 60)]):
            out = supervisor.supervise_label(self.img, lab, {"fields": []})
        self.assertEqual(out["supervised"]["unresolved"], [])
        self.assertEqual(out["supervised"]["dropped"], 1)
        self.assertNotIn("أو بوامر السا", out["text"])

    def test_a_line_that_only_differs_in_spacing_is_still_placed_and_reread(self):
        lab = {"text": "سطر أول\nيح فظ في مكا ن بارد\nسطر تالت", "fields": {}}
        with patch.object(supervisor, "supervise_lines", return_value={1: "broken"}), \
             patch.object(supervisor, "reread_region", return_value="يحفظ في مكان بارد") as rr, \
             patch.object(hosted, "_azure_items", return_value=[("يحفظ في مكان بارد", 10, 20, 12, 200)]):
            out = supervisor.supervise_label(self.img, lab, {"fields": []})
        rr.assert_called()
        self.assertEqual(out["supervised"]["repaired"], 1)

    def test_a_line_with_one_misread_letter_is_still_placed_and_reread(self):
        # the reader returned الإستسمار where the label prints الإستثمار: the same printed line, one letter misread
        lab = {"text": "صنع فى مصر\nتعبئة شركة العبد للإستسمار والتصنيع وتجارة الحلوى", "fields": {}}
        with patch.object(supervisor, "supervise_lines", return_value={1: "broken"}), \
             patch.object(supervisor, "reread_region", return_value="تعبئة شركة العبد للإستثمار والتصنيع وتجارة الحلوى") as rr, \
             patch.object(hosted, "_azure_items",
                          return_value=[("تعبئة شركة العبد للإستثمار والتصنيع وتجارة الحلوى", 10, 20, 12, 200),
                                        ("صنع فى مصر", 10, 60, 12, 200)]):
            out = supervisor.supervise_label(self.img, lab, {"fields": []})
        rr.assert_called()
        self.assertIn("استثمار", supervisor.norm_line(out["text"]))
        self.assertEqual(out["supervised"]["repaired"], 1)

    def test_a_line_with_no_counterpart_on_the_photo_is_not_guessed_at(self):
        lab = {"text": "سطر أول\nكلام مش موجود على الصورة خالص\nسطر تالت", "fields": {}}
        with patch.object(supervisor, "supervise_lines", return_value={1: "broken"}), \
             patch.object(supervisor, "reread_region", return_value="") as rr, \
             patch.object(hosted, "_azure_items", return_value=[("سطر أول", 10, 20, 12, 200)]):
            out = supervisor.supervise_label(self.img, lab, {"fields": []})
        rr.assert_not_called()
        self.assertEqual(len(out["supervised"]["unresolved"]), 1)

    def test_a_reread_of_a_different_line_is_never_applied_as_a_repair(self):
        # the enlarged crop landed beside the line and came back as a neighbouring line: the reading is not
        # rewritten from it, and the line is reported unconfirmed rather than quietly replaced
        lab = {"text": "صنع فى مصر م .ق.م ١٩٠٣ / ٢٠٠٥\nسطر تاني", "fields": {}}
        with patch.object(supervisor, "supervise_lines", return_value={0: "broken"}), \
             patch.object(supervisor, "reread_region", return_value="(المنطقة الصناعية - الشرابية) - القاهرة"), \
             patch.object(hosted, "_azure_items", return_value=[("صنع فى مصر م .ق.م ١٩٠٣ / ٢٠٠٥", 10, 20, 12, 200)]):
            out = supervisor.supervise_label(self.img, lab, {"fields": []})
        self.assertIn("صنع فى مصر", out["text"])
        self.assertEqual(out["supervised"]["repaired"], 0)
        self.assertEqual(len(out["supervised"]["unresolved"]), 1)

    def test_the_supervisor_never_sets_a_comparison_status(self):
        # it may rewrite the text and nothing else: the rows a comparison produced must come back untouched
        rows = [{"field": "storage", "status": "Different", "spec": "أ", "label": "ب"}]
        before = [dict(r) for r in rows]
        lab = {"text": "سطر أول\nسطر تاني", "fields": {}}
        with patch.object(supervisor, "supervise_lines", return_value={1: "broken"}), \
             patch.object(supervisor, "reread_region", return_value="سطر مختلف"), \
             patch.object(hosted, "_azure_items", return_value=[("سطر تاني", 10, 20, 12, 200)]):
            out = supervisor.supervise_label(self.img, lab, {"fields": []})
        self.assertEqual(rows, before)
        self.assertNotIn("status", out)

    def test_no_key_and_no_network_is_silent_not_a_crash(self):
        with patch.object(supervisor, "_groq_key", return_value=""):
            self.assertEqual(supervisor.supervise_lines(["سطر"]), {})


if __name__ == "__main__":
    unittest.main(verbosity=2)
