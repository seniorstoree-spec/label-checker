"""Negative and positive controls for the comparison rules. Run on every change to checker.py.
If any of these flips, stop: a real difference became a match, or a harmless one became a difference."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import checker as c

MUST_DIFFER = [
    ("BC 0416 – 01/2018", "EC 0416 – 01/2018", "one letter of the product code"),
    ("805 - 613 - 264", "805 - 613 - 284", "a different digit"),
    ("805 - 613 - 284", "805 - 613 - 2840", "a digit added"),
    ("beurre naturel de vache", "beurre naturel de vache et huile", "a word added"),
    ("Farine de blé, sucre en poudre", "Farine de blé", "a word missing"),
    ("72 pieces", "75 pieces", "a different count"),
]
MUST_MATCH = [
    ("Numéro d'enregistrement fiscal du Caire", "Número d'enregistrement fiscal du Caire", "accent moved"),
    ("Fabriqué en Égypte.", "Fabrique en Egypte.", "accents dropped"),
    ("Il doit être stocké à l'abri de la lumière", "Il doit etre stocke a l'abri de la lumiere", "accents dropped"),
    ("805 - 613 - 284", "805-613-284", "spacing around hyphens"),
    ("Zone industrielle LLC", "Zone industriell LLC", "a word lost its last letter"),
    ("graisse végétale, œufs, lait", "graisse vegetale, oeufs, lait", "ligature and accents"),
]

bad = []
for a, b, why in MUST_DIFFER:
    k, note = c._value_cmp(a, b)
    if k == "same":
        bad.append("MATCHED but must differ (%s): %r vs %r" % (why, a, b))
for a, b, why in MUST_MATCH:
    k, note = c._value_cmp(a, b)
    if k != "same" or note:
        bad.append("NOT a plain match (%s): %r vs %r -> %r / %r" % (why, a, b, k, note))

# the separator rule: a comma that keeps two ingredients apart is a difference, never spelling noise
sep = c._separator_only_diff("graisse végétale, œufs, lait, levure", "graisse végétale, œufs lait, levure")
if sep != (3, 2):
    bad.append("separator difference not detected: %r" % (sep,))
if c._separator_only_diff("graisse vegetale, oeufs", "graisse végétale, œufs") is not None:
    bad.append("separator rule fired on an accent-only difference")


# The typographic rule: a dash or a quote written another way is not a difference; a mark sitting
# between digits is a value, never noise. These four are the ones that would pass a wrong label.
TYPO_SAME = [
    ("BC 0416 \u2013 01/2018", "BC 0416 - 01/2018", "an en dash written as a hyphen"),
    ("805 \u2013 613 \u2013 264", "805 - 613 - 264", "en dashes in the tax number"),
    ("Zone LLC \u2013 Al-Sharabia", "Zone LLC - Al-Sharabia", "a dash in the address"),
    ("l\u2019abri de la lumi\u00e8re", "l'abri de la lumi\u00e8re", "a curly apostrophe"),
]
TYPO_DIFFER = [
    ("0.5", "05", "a decimal point dropped: a different value"),
    ("1.5", "15", "a decimal point dropped: a different value"),
    ("1,000", "1000", "a thousands comma dropped: a different value"),
    ("50%", "50", "a percent sign dropped: a different value"),
    ("805-613-264", "805613264", "a dash between digits dropped: a different number"),
    ("1-2", "12", "a dash between digits dropped: a different value"),
]
for a, b, why in TYPO_SAME:
    if not c._typo_only_same(a, b):
        bad.append("typographic difference not folded (%s): %r vs %r" % (why, a, b))
for a, b, why in TYPO_DIFFER:
    if c._typo_only_same(a, b):
        bad.append("TREATED AS TYPOGRAPHIC but must differ (%s): %r vs %r" % (why, a, b))

def _status(sv, lv):
    spec = {"fields": [("Pieces per box", sv, "")], "ingredients": []}
    first = {"fields": {"Pieces per box": {"en": (lv, 0.99), "ar": (None, 0)}}}
    return c.compare_plain_photo(spec, first)[0]["status"]

for a, b, why in TYPO_DIFFER:
    st = _status(a, b)
    if st == "Match":
        bad.append("MATCHED end to end but must differ (%s): %r vs %r" % (why, a, b))
for a, b, why in TYPO_SAME:
    st = _status(a, b)
    if st != "Match":
        bad.append("not a match end to end (%s): %r vs %r -> %s" % (why, a, b, st))

for line in bad:
    print("FAIL:", line)
print("controls:", "PASS" if not bad else "FAIL (%d)" % len(bad))
sys.exit(1 if bad else 0)
