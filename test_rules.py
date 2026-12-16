"""The gate for the comparison rules. Run it before any change to checker.py ships:

    python3 test_rules.py

Two halves. The controls: pairs that must differ and pairs that must match, including every numeric case
where punctuation sitting between digits would otherwise pass a wrong label. The replay: a real stored
reading of a real label, judged under the rule version pinned here, with the verdict of every line pinned.
A rule change that flips one of them fails here, and RULE_VERSION has to be bumped on purpose.
"""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import checker as c

EXPECT_RULE_VERSION = "r5"
if EXPECT_RULE_VERSION != c.RULE_VERSION:
    print("RULE VERSION MISMATCH: this gate expects " + EXPECT_RULE_VERSION + ", checker.py says " + c.RULE_VERSION + ". Confirm the new verdicts, then update EXPECT_RULE_VERSION here.")
    sys.exit(1)

READING = json.loads(r"""{
  "Storage information": {
    "en": {
      "text": "It should be stored in a well-ventilated area and away from direct sun light.",
      "conf": 0.98
    },
    "ar": {
      "text": "Il doit être stocké dans un endroit bien ventilé et à l'abri de la lumière directe du soleil.",
      "conf": 0.98
    }
  },
  "Manufacturer": {
    "en": {
      "text": "Al-Abd Company for Investment, Manufacturing and Trading of Sweets Industrial Zone LLC Al Sharabia - Soap factory - Cairo tax registration number: 805 - 613 - 264.",
      "conf": 0.95
    },
    "ar": {
      "text": "Soc iété Al-Abd pour l'investissement, la fabrication et le commerce de bonbons Zone Industrielle LLC - Al-Sharabia - Fabrique de savon - Numéro d'enregistrement fiscal du Caire: 805 - 613 - 264.",
      "conf": 0.95
    }
  },
  "Ingredients": {
    "en": {
      "text": "Wheat flour, powdered sugar, natural cow's butter, vegetable fat, eggs, milk, baking powder (E500), vanilla, cornstarch, water.",
      "conf": 0.98
    },
    "ar": {
      "text": "Farine de blé, sucre en poudre, beurre naturel de vache, graisse végétale, œufs lait, levure chimique (E500), vanille, fécule de maïs, eau.",
      "conf": 0.98
    }
  }
}""")
SAVED = r"""Ingrédients : Farine de blé, sucre en poudre, beurre naturel de vache, graisse végétale, œufs, lait, levure chimique (E500), vanille, fécule de maïs, eau.
Ingredients: Wheat flour, powdered sugar, natural cow's butter, vegetable fat, eggs, milk, baking powder (E500), vanilla, cornstarch, water.

Information de stockage : Il doit être stocké dans un endroit bien ventilé et à l’abri de la lumière directe du soleil. 
Storage information: It should be stored in a well-ventilated area and away from direct sunlight. 

Fabriqué en Égypte. / Made in Egypt.  BC 0416 – 01/2018 

Société Al-Abd pour l'investissement, la fabrication et le commerce de bonbons Zone industrielle LLC - Al-Sharabia - Fabrique de savon - Numéro d'enregistrement fiscal du Caire: 805 - 613 – 264.
Valable 12 mois à compter de la date de production indiquée sur l'emballage 
Al-Abd Company for Investment, Manufacturing and Trading of Sweets Industrial Zone LLC - Al-Sharabia - Soap factory - Cairo tax registration number: 805 - 613 – 264.
Valid for 12 months from the production date indicated on the packaging

72 pièces / 72 pieces

Exclusivité de / Exclusivity of : Noura inc and Noura USA LLC.
"""
SHORT = r"""Ingrédients : Farine de blé, sucre en poudre, beurre naturel de vache, graisse végétale, œufs, lait, levure chimique (E500), vanille, fécule de maïs, eau.
Ingredients: Wheat flour, powdered sugar, natural cow's butter, vegetable fat, eggs, milk, baking powder (E500), vanilla, cornstarch, water.

Information de stockage : Il doit être stocké dans un endroit bien ventilé et à l'abri de la lumière directe du soleil.
Storage information: It should be stored in a well-ventilated area and away from direct sunlight.

Fabriqué en Égypte. / Made in Egypt.  BC 0416 – 01/2018

Société Al-Abd pour l'investissement, la fabrication et le commerce de bonbons Zone industrielle LLC - Al-Sharabia - Fabrique de savon - Numéro d'enregistrement fiscal du Caire: 805 - 613 – 264.
Valable 12 mois à compter de la date de production indiquée sur l'emballage
Al-Abd Company for Investment, Manufacturing and Trading of Sweets Industrial Zone LLC - Al-Sharabia - Soap factory - Cairo tax registration number: 805 - 613 –
"""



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

# ---- replay: one real stored reading, every verdict pinned ----
def r(text, conf=0.97): return (text, conf)
first_fields = {k: {"en": r(v["en"]["text"], v["en"]["conf"]), "ar": r(v["ar"]["text"], v["ar"]["conf"])} for k, v in READING.items()}
first_fields["Product name"] = {"en": r("Plain Biscuits 1Kg"), "ar": r(None, 0)}
first_fields["Storage information"]["en"] = r("It should be stored in a well--ventilated area and away from direct sun ght.")
first_fields["Origin"] = {"en": r("Made in Egypt."), "ar": r("Fabrique en Egypte.")}
first_fields["Printed code"] = {"en": r("BC 0416 - 01/2018"), "ar": r(None, 0)}
first_fields["Shelf Life"] = {"en": r("Val d for 12 months from the production date indicated on the packaging"),
                             "ar": r("Valable 12 mois a compter de la date de production indiquee sur l'emballage")}
first_fields["Pieces per box"] = {"en": r("72 pieces"), "ar": r("72 pieces")}
first_fields["Exclusivity"] = {"en": r("Exclusivite de / Exclusivity of : Noura inc and Noura USA LLC."), "ar": r(None, 0)}
first = {"fields": first_fields}
second = json.loads(json.dumps(first_fields))
second["Storage information"]["ar"] = r("Il doit etre stocke dans un endroit bien ventile et a l'abri de la lumiere directe du soleil.")
second["Manufacturer"]["ar"] = r("Societe Al-Abd pour l'investissement, la fabrication et le commerce de bonbons Zone Industrielle LLC - Al-Sharabia - Fabrique de savon - Numero d'enregistrement fiscal du Caire: 805 - 613 - 264.")
second["Manufacturer"]["en"] = r("Al-Abd Company for Investment, Manufacturing and Trading of Sweets Industrial Zone LLC Al Sharabia - Soap factory -- Cairo tax registration number: 805 - 613 - 264.")
second["Shelf Life"]["en"] = r("Valid for 12 months from the production date indicated on the packaging")
other = [{"fields": second}]

EXPECT = {
 ("Product name","en"):"Missing", ("Ingredients","fr"):"Different", ("Ingredients","en"):"Match",
 ("Storage information","fr"):"Review", ("Storage information","en"):"Review",
 ("Origin","fr"):"Match", ("Origin","en"):"Match",
 ("Printed code","en"):"Match",
 ("Manufacturer","fr"):"Review", ("Manufacturer","en"):"Match",
 ("Shelf Life","fr"):"Match", ("Shelf Life","en"):"Match",
 ("Pieces per box","fr"):"Match", ("Pieces per box","en"):"Match", ("Exclusivity","en"):"Match"}

tmp = tempfile.mkdtemp()
for name, body_text in (("saved.txt", SAVED),):
    open(os.path.join(tmp, name), "w", encoding="utf-8").write(body_text)
for name in ("saved.txt",):
    spec = c.parse_spec(os.path.join(tmp, name))
    got = {(row["field"], row["lang"]): row["status"] for row in c.compare_plain_photo(spec, first, other)}
    for key, want in EXPECT.items():
        if got.get(key) != want:
            bad.append("REPLAY (" + name + ") " + str(key) + ": expected " + want + ", got " + str(got.get(key)))

for line in bad:
    print("FAIL:", line)
print("rules gate:", "PASS" if not bad else "FAIL (" + str(len(bad)) + ")")
sys.exit(1 if bad else 0)
