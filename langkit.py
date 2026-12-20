"""Any language: one way to read, fold and compare text, whatever script it is printed in.

The app was built for Arabic + English labels. Everything here generalises that work without
changing what Arabic and English already do:
  - every script's decimal digits become ASCII digits (Arabic-Indic, Persian, Devanagari, Thai, ...);
  - optional marks are dropped (Arabic harakat, Hebrew niqqud, Latin and Greek accents) while marks
    that carry meaning in their script (Cyrillic breve, Devanagari matras, Thai vowels) are kept;
  - Arabic letter shapes are unified exactly as before;
  - comparison keeps letters and digits of every script instead of erasing anything that is not
    Latin or Arabic;
  - text written without spaces (Chinese, Japanese, Korean, Thai, Lao, Khmer, Burmese) is split into
    characters so word-by-word comparison still has words to compare.
"""
import re, unicodedata, datetime

# ---------- scripts ----------
_AR = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
_RTL = re.compile(r"[\u0590-\u05FF\u0600-\u06FF\u0700-\u074F\u0780-\u07BF\u0800-\u083F"
                  r"\u0840-\u085F\u08A0-\u08FF\uFB1D-\uFDFF\uFE70-\uFEFF]")
_KANA = re.compile(r"[\u3040-\u30FF\u31F0-\u31FF]")
_HANGUL = re.compile(r"[\u1100-\u11FF\u3130-\u318F\uAC00-\uD7AF]")
_HAN = re.compile(r"[\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF]")
_GREEK = re.compile(r"[\u0370-\u03FF\u1F00-\u1FFF]")
_CYRIL = re.compile(r"[\u0400-\u04FF\u0500-\u052F]")
_HEB = re.compile(r"[\u0590-\u05FF]")
_THAI = re.compile(r"[\u0E00-\u0E7F]")
_DEVA = re.compile(r"[\u0900-\u097F]")
_BENG = re.compile(r"[\u0980-\u09FF]")
_ARABIC_DIGITS = "\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669"
# scripts written without spaces between words: comparison needs a unit smaller than a word
_NOSPACE = re.compile(r"[\u0E00-\u0E7F\u1000-\u109F\u1780-\u17FF\u3040-\u30FF\u3400-\u4DBF"
                      r"\u4E00-\u9FFF\uAC00-\uD7AF]")

_LABELS = {
    "ar": ("AR", "\u0639"), "en": ("EN", "EN"), "fr": ("FR", "FR"), "de": ("DE", "DE"),
    "es": ("ES", "ES"), "it": ("IT", "IT"), "pt": ("PT", "PT"), "nl": ("NL", "NL"),
    "tr": ("TR", "TR"), "ru": ("RU", "RU"), "pl": ("PL", "PL"), "el": ("EL", "EL"),
    "cyr": ("CY", "CY"), "he": ("HE", "HE"), "ja": ("JA", "JA"), "zh": ("ZH", "ZH"),
    "ko": ("KO", "KO"), "th": ("TH", "TH"), "hi": ("HI", "HI"), "bn": ("BN", "BN"),
    "other": ("??", "??"),
}


def script_of(s):
    """Which script a piece of text is printed in, as a short code."""
    t = s or ""
    for code, rx in (("ar", _AR), ("he", _HEB), ("el", _GREEK), ("cyr", _CYRIL),
                     ("ja", _KANA), ("ko", _HANGUL), ("zh", _HAN), ("th", _THAI),
                     ("hi", _DEVA), ("bn", _BENG)):
        if rx.search(t):
            return code
    for ch in t:
        if ch.isalpha():
            return "en"
    return "other"


def label(code, ui="ar"):
    """The short language chip shown in the report. A line printed in two languages shows both, FR/EN."""
    code = (code or "").strip()
    if "/" in code:
        parts = [c.strip() for c in code.split("/") if c.strip()]
        return "/".join(label(c, ui) for c in parts) if parts else _LABELS["other"][0]
    pair = _LABELS.get(code, _LABELS["other"])
    return pair[1] if ui == "ar" else pair[0]


def is_rtl(s):
    return bool(_RTL.search(s or ""))


def is_arabic_script(s):
    return bool(_AR.search(s or ""))


# ---------- digits and marks ----------
def digits(s):
    """Every script's decimal digits to ASCII, so ٤ and ४ and ๔ and 4 are the same digit."""
    s = s or ""
    if not any(ch.isdigit() and ch not in "0123456789" for ch in s):
        return s
    out = []
    for ch in s:
        if ch.isdigit():
            try:
                out.append(str(unicodedata.digit(ch)))
            except (TypeError, ValueError):
                out.append(ch)
        else:
            out.append(ch)
    return "".join(out)


def _strip_optional_marks(ch):
    """A character with its optional marks dropped, keeping marks that carry meaning."""
    if not unicodedata.combining(ch):
        dec = unicodedata.normalize("NFD", ch)
        if len(dec) < 2:
            return ch
        base = dec[0]
        if _GREEK.match(base) or _HEB.match(base):
            return base                      # Greek accents, Hebrew niqqud: optional
        if base.isalpha() and not (_CYRIL.match(base) or _DEVA.match(base) or _BENG.match(base)
                                   or _THAI.match(base)):
            return base                      # Latin accents: optional
        return ch                            # Cyrillic breve, Indic matras, Thai vowels: meaningful
    return ""                                # a mark on its own is never a character of its own


_AR_FOLD = (("\u0623", "\u0627"), ("\u0625", "\u0627"), ("\u0622", "\u0627"), ("\u0671", "\u0627"),
            ("\u0624", "\u0648"), ("\u0626", "\u064a"), ("\u0629", "\u0647"), ("\u0649", "\u064a"),
            ("\u06a9", "\u0643"), ("\u06cc", "\u064a"))
_HARAKAT = re.compile(r"[\u064b-\u0652\u0670\u0640\u200b-\u200f\u061c\u202a-\u202e\u2066-\u2069\ufeff]")


def base(s):
    """The comparison spelling of a text: digits unified, optional marks dropped, letter shapes unified."""
    s = unicodedata.normalize("NFKC", s or "")
    s = digits(s)
    s = _HARAKAT.sub("", s)
    for a, b in _AR_FOLD:
        s = s.replace(a, b)
    s = "".join(_strip_optional_marks(ch) for ch in s)
    return unicodedata.normalize("NFC", s).casefold()


def fold(s):
    """Comparison form: letters and digits of every script, nothing else."""
    return "".join(ch for ch in base(s) if ch.isalnum())


def norm(s):
    """Reading form: folded spelling with single spaces, used to compare two readings of one value."""
    t = base(s)
    t = "".join(ch if (ch.isalnum() or ch in "._") else " " for ch in t)
    return re.sub(r"\s+", " ", t).strip()


def word(w):
    """One word, spelled one way (the highlight matcher uses this)."""
    w = unicodedata.normalize("NFKD", w or "")
    w = "".join(c for c in w if not unicodedata.combining(c))
    w = w.replace("\u0623", "\u0627").replace("\u0625", "\u0627").replace("\u0622", "\u0627").replace("\u0671", "\u0627")
    w = w.replace("\u0624", "\u0648").replace("\u0626", "\u064a").replace("\u0621", "")
    w = w.replace("\u0629", "\u0647").replace("\u0649", "\u064a")
    w = w.replace("\u06a9", "\u0643").replace("\u06cc", "\u064a")
    return w.casefold()


_SPLIT = re.compile(r"[^\s()\[\]{}«»<>\"'\u2018\u2019\u201c\u201d.,\u060c;\u061b:!?\u061f\-\u2013\u2014_/\\|\u2022*+=~^%$#@&\u2026]+")


def words(s):
    """The words of a line in printed order. A run written without spaces is split into characters."""
    out = []
    for m in _SPLIT.finditer(norm(s)):
        w = m.group(0)
        if _NOSPACE.search(w) and not w.isascii():
            for ch in w:
                if ch.isalnum():
                    out.append(ch)
        else:
            out.append(w)
    return out


def items(txt):
    """The ingredient names of one line, normalised, in printed order. A line written without
    spaces (Chinese, Japanese, Thai) gives characters, so there is still something to compare."""
    out = []
    for part in re.split(r"\s*[-\u2013\u060c,\u061b]\s*|\s{2,}", txt or ""):
        n = norm(part)
        if not n:
            continue
        if _NOSPACE.search(n):
            for w in words(n):
                if w not in out:
                    out.append(w)
        elif n not in out:
            out.append(n)
    return out


# ---------- numbers and dates ----------
def num(s):
    """A printed number as a float, or None. Keeps the decimal part exactly as printed."""
    t = digits(s)
    t = re.sub(r"[^\d.]", "", t)
    if not t:
        return None
    parts = t.split(".")
    if len(parts) > 2:
        t = "".join(parts[:-1]) + "." + parts[-1]
    try:
        return float(t)
    except ValueError:
        return None


def date(s):
    """A printed date as a date, or None. ISO, day-first, month-first-by-name-free, and CJK 2026年12月14日."""
    t = digits(s)
    m = re.search(r"(\d{4})\s*[-\u5e74/.]\s*(\d{1,2})\s*[-\u6708/.]\s*(\d{1,2})\s*\u65e5?", t)
    if m:
        y, mo, d = (int(x) for x in m.groups())
    else:
        m = re.search(r"(\d{1,2})\s*[-\u5e74/.]\s*(\d{1,2})\s*[-\u6708/.]\s*(\d{4})", t)
        if not m:
            return None
        d, mo, y = (int(x) for x in m.groups())
    try:
        return datetime.date(y, mo, d)
    except ValueError:
        return None

# ---------- which language, not just which script ----------
_FR = (" de la ", " des ", " du ", " et ", " est ", " dans ", " un ", " une ", " pour ", " les ", " au ", " aux ",
       " mois ", " être ", " doit ", " à ", " é", " è", " ç", " œ", "ï", "û", "ô",
       "poids", "ingrédients", "fabriqué", "valable", "stockage", "conservation",
       "origine", "société", "marque", "date de", "à compter", "emballage", "produit")
_EN = (" the ", " of ", " and ", " is ", " in ", " a ", " to ", " for ", " with ", " should ", " from ",
       " months ", " must ", " on ", "net weight", "ingredients", "made in", "valid", "storage",
       "origin", "manufacturer", "best before", "contains", "allergens", "packaging", "product")
_DE = (" der ", " die ", " das ", " und ", " ist ", " nicht ", " mit ", " für ", " ein ", " eine ", " ä", " ö", " ü", "ß")
_ES = (" el ", " la ", " los ", " las ", " de ", " y ", " es ", " en ", " con ", " para ", " un ", " una ", "ñ", "¿", "¡")
_IT = (" il ", " lo ", " la ", " gli ", " le ", " di ", " e ", " è ", " in ", " con ", " per ", " un ", " una ", "à", "ò", "ù")


def lang_of(s):
    """The language a line is printed in, for the languages that matter here; script when unsure."""
    t = " " + (s or "").lower() + " "
    if _AR.search(t):
        return "ar"
    if _HEB.search(t):
        return "he"
    scores = {}
    for code, marks in (("fr", _FR), ("en", _EN), ("de", _DE), ("es", _ES), ("it", _IT)):
        scores[code] = sum(1 for m in marks if m in t)
    # an accent is worth more than a shared little word: "Fabriqué en Egypte" is French on one letter
    for code, accents in (("fr", "éèêàçùôîœë"), ("de", "äöüß"), ("es", "ñ¿¡"), ("it", "àòùì")):
        if any(a in t for a in accents):
            scores[code] = scores.get(code, 0) + 2
    best = max(scores, key=scores.get)
    _words = len((t or "").split())
    # a short field value carries one or two words: one marker decides it, not two
    if scores[best] >= (1 if _words <= 4 else 2):
        return best
    return "en" if not scores.get("fr") else "fr"


def doc_langs(lines):
    """The languages a document is actually printed in, counted over its content lines.

    A document is not one language because one line of it is: a Latin brand handle, "CALL US", a URL, a number
    or a file stamp inside an Arabic label is a fragment, not a language. Only lines that carry real words are
    counted, and a line printed in two scripts counts for both."""
    from collections import Counter
    c = Counter()
    for ln in (lines or []):
        t = (ln or "").strip()
        if not t: continue
        letters = [ch for ch in t if ch.isalpha()]
        if len(letters) < 3: continue
        if re.search(r"\.(?:pdf|ai|psd|indd|eps|jpe?g|png|tiff?)\b", t, re.I): continue   # a print stamp
        if re.match(r"^[@#]|www\.|https?://", t, re.I): continue                          # a handle or a link
        ar = sum(1 for ch in letters if _AR.match(ch))
        lat = sum(1 for ch in letters if ch.isascii())
        if ar and ar >= lat: c["ar"] += 1
        elif lat and lat > ar: c[lang_of(t)] += 1
    return c

def doc_lang(lines, default="en"):
    """The language the document is mostly printed in."""
    c = doc_langs(lines)
    if not c: return default
    return c.most_common(1)[0][0]

_CODE = re.compile(r"\b(?:bc|lot|b\.?\s?no|batch|code)\b[\s.:\-]*[a-z0-9\-/]{2,}", re.I)
_DATEISH = re.compile(r"\b\d{1,2}\s*[/\-.]\s*\d{2,4}\b")


def strip_codes(s):
    """Drop trailing batch/lot codes and bare dates that are printed next to a value but are not the value."""
    t = s or ""
    t = _CODE.sub(" ", t)
    t = _DATEISH.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip(" .;,-")

_WS = re.compile(r"\s+")
_QUOTES = {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u00a0": " ", "\u202f": " "}


def strict(s):
    """The text as a reader sees it on the paper. Only what the paper does not show is normalised: runs of
    spaces, a non-breaking space, a curly quote. Every letter, accent and punctuation mark stays."""
    t = s or ""
    for a, b in _QUOTES.items():
        t = t.replace(a, b)
    t = _WS.sub(" ", t).strip()
    # a full stop at the very end of a line carries no meaning on a label: it is not a difference. A full
    # stop inside the line, and every other punctuation mark, stays.
    if t.endswith("."):
        t = t[:-1].rstrip()
    return t


def body(s):
    """The value without a short "Name:" prefix, so a difference inside the value is not reported as a
    difference in the field name."""
    t = strict(s)
    if ":" in t:
        head, tail = t.split(":", 1)
        if len(head.split()) <= 4 and tail.strip():
            return tail.strip()
    return t


def first_diff(a, b):
    """What changed between two lines: the characters that differ, with a little of what surrounds them."""
    A, B = body(a), body(b)
    if A == B: return ""
    i = 0
    n = min(len(A), len(B))
    while i < n and A[i] == B[i]: i += 1
    j = 0
    while j < n - i and A[len(A) - 1 - j] == B[len(B) - 1 - j]: j += 1
    ca = A[i:len(A) - j] or "(nothing)"
    cb = B[i:len(B) - j] or "(nothing)"
    before = A[max(0, i - 18):i]
    after = A[len(A) - j:len(A) - j + 12]
    return "%s[%s]%s  /  %s[%s]%s" % (before, ca, after, before, cb, after)
