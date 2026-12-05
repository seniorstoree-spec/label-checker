"""Matching rules for label vs spec.

Run: python3 test_matching.py   (no test framework needed)

A pure spelling/spacing difference may match green.
Anything that adds or removes a qualifier, an allergen, a number or an E-number changes what the
ingredient IS: it must come out as "Different" (a human look), never green and never a hard miss.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from checker import _value_cmp, _ing_match, compare

fails = []
def check(name, got, want):
    ok = got == want
    print(("PASS " if ok else "FAIL ") + name + "  -> " + str(got) + ("" if ok else "   (want " + str(want) + ")"))
    if not ok: fails.append(name)

def verdict(a, b):
    k, why = _value_cmp(a, b)
    return k

# ---- 1. pure spelling / spacing variants may match green ----
for a, b in [("فانيليا", "فانليا"), ("مستحلبات", "مستحلات"), ("دقيق القمح", "دقيق قمح"),
             ("Vanilla", "Vanilia"), ("سكر بودرة", "سكر بودره"), ("Glucose syrup", "Glucose  syrup")]:
    check("spelling variant matches: %r / %r" % (a, b), verdict(a, b), "same")

# ---- 2. a qualifier changes the ingredient: flag for review ----
for a, b in [("سمن", "سمن نباتي"), ("زبدة", "زبدة طبيعي"), ("Ghee", "Vegetable ghee"),
             ("Butter", "Butter oil"), ("لبن بودرة", "لبن بودرة منزوع الدسم"), ("سمن", "سمن حيواني")]:
    check("qualifier is not green: %r / %r" % (a, b), verdict(a, b), "material")

# ---- 3. negations ----
for a, b in [("سكر", "بدون سكر"), ("Sugar", "Sugar free"), ("جلوتين", "خالي من الجلوتين"),
             ("ملح", "غير مملح"), ("Salt", "No salt")]:
    check("negation is not green: %r / %r" % (a, b), verdict(a, b), "material")

# ---- 4. allergens added or removed ----
for a, b in [("Wheat, Milk, Soy", "Wheat, Milk, Soy, Egg"),
             ("Wheat, Milk, Soy, Egg", "Wheat, Milk, Soy"),
             ("القمح، الحليب، الصويا", "القمح، الحليب، الصويا، البيض"),
             ("Wheat, Milk", "Wheat, Milk, Sesame")]:
    check("allergen change is not green: %r / %r" % (a, b), verdict(a, b), "material")
check("label prefix is not a difference", verdict("Wheat, Milk", "Contains: Wheat, Milk"), "same")
check("arabic label prefix is not a difference", verdict("القمح، الحليب", "يحتوي على: القمح، الحليب"), "same")

# ---- 5. close E-numbers ----
for a, b in [("ملح ليمون (E330)", "ملح ليمون (E331)"), ("Citric acid (E330)", "Citric acid (E440)"),
             ("بيكنج (E440)", "بيكنج (E500)"), ("lecithin (E322)", "lecithin (E471)")]:
    check("close E-number is not green: %r / %r" % (a, b), verdict(a, b), "material")
check("same E-number written differently", verdict("ملح ليمون (E330)", "ملح ليمون (e 330)"), "same")

# ---- 6. numbers ----
check("number differs", verdict("100 جم", "900 جم"), "material")
check("net weight wording", verdict("100 جم", "صافي 100 جم"), "same")

# ---- 7. identical ----
check("identical text", verdict("سمن", "سمن"), "same")

# ---- 8. the same rules through the ingredient comparison ----
spec = {"fields": [], "ingredients": [{"en": "Ghee", "ar": "سمن"},
                                      {"en": "Vanilla", "ar": "فانيليا"},
                                      {"en": "Sugar", "ar": "سكر"},
                                      {"en": "Apricot", "ar": "مشمش"}]}
lab = {"fields": {}, "reader": "test",
       "ingredients": {"en": ["Vegetable ghee", "Vanilia", "Sugar free"],
                       "ar": ["سمن نباتي", "فانليا", "بدون سكر"]}}
rows = compare(spec, lab)
by = {}
for r in rows: by[(r["field"], r["lang"])] = r["status"]
check("qualifier ingredient -> Different (EN)", by[("Ingredient 1", "en")], "Different")
check("qualifier ingredient -> Different (AR)", by[("Ingredient 1", "ar")], "Different")
check("spelling ingredient -> Match (EN)", by[("Ingredient 2", "en")], "Match")
check("spelling ingredient -> Match (AR)", by[("Ingredient 2", "ar")], "Match")
check("negated ingredient -> Different (EN)", by[("Ingredient 3", "en")], "Different")
check("absent ingredient -> Missing (EN)", by[("Ingredient 4", "en")], "Missing")
mat = [r for r in rows if r["status"] == "Different"][0]
check("qualifier row carries a review note", bool(mat["note"]), True)

# ---- 9. the same rules on a scalar field (allergens) ----
spec2 = {"fields": [("Allergens", "Wheat, Milk, Soy", "القمح، الحليب، الصويا")], "ingredients": []}
lab2 = {"fields": {"Allergens": {"en": ("Wheat, Milk, Soy, Egg", 1.0), "ar": ("القمح، الحليب، الصويا", 1.0)}},
        "ingredients": {"en": [], "ar": []}, "reader": "test"}
r2 = {(r["field"], r["lang"]): r["status"] for r in compare(spec2, lab2)}
check("added allergen on a field -> Different", r2[("Allergens", "en")], "Different")
check("unchanged allergen language -> Match", r2[("Allergens", "ar")], "Match")

print("")
print("%d failed" % len(fails) if fails else "all matching rules pass")
sys.exit(1 if fails else 0)
