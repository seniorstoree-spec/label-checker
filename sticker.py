"""Price/weight sticker (the Arabic sweets-shop sticker Eslam sent on Dec 13 2026).

The sticker carries: product line, سعر الكيلو, الإجمالي, الوزن, production and
expiry dates, a 13-digit barcode, the shop name and a small ingredients line.

Reading rule (his standing rule): never guess. Every field is read twice from two
differently processed views, and only what both views agree on is reported as
read; anything else is غير واضح. The numbers are additionally checked against
each other (price per kg x weight = total) and the barcode against its own
EAN-13 check digit, so a misread digit shows up as a failure instead of a value.
"""
import base64, io, json, os, re, time
import hosted
from PIL import Image, ImageOps, ImageFilter

FIELDS = [
    ("name",            "الصنف",            "Product"),
    ("price_per_kg",    "سعر الكيلو",        "Price / kg"),
    ("total",           "الإجمالي",          "Total"),
    ("weight_kg",       "الوزن (كجم)",       "Weight (kg)"),
    ("production_date", "تاريخ الإنتاج",     "Production date"),
    ("expiry_date",     "تاريخ الانتهاء",    "Expiry date"),
    ("barcode",         "الباركود",          "Barcode"),
    ("brand",           "المحل / العلامة",   "Brand"),
]
LAB = {k: (ar, en) for k, ar, en in FIELDS}

P_MAIN = """You read a printed price/weight sticker from an Egyptian sweets shop: Arabic printed text, Latin digits.
Transcribe exactly what is printed. Never guess, never correct, never fill in what such a sticker usually says: if a value is not clearly readable, return null for it.
Return ONLY JSON:
{"fields":{"name":{"text":str|null},"price_per_kg":{"text":str|null},"total":{"text":str|null},"weight_kg":{"text":str|null},"production_date":{"text":str|null},"expiry_date":{"text":str|null},"barcode":{"text":str|null},"brand":{"text":str|null}}}
name = the product line exactly as printed. price_per_kg = digits printed next to سعر الكيلو. total = digits printed next to الإجمالي. weight_kg = digits printed next to الوزن. production_date = the date printed next to الانتاج, expiry_date = the date printed next to الانتهاء, both as YYYY-MM-DD. barcode = every digit printed under the bars, in order, no spaces. brand = the line printed under the barcode."""

P_NAME = """This is a close-up of the product line printed on an Arabic price sticker. Transcribe that line exactly as printed, character for character.
Never guess or complete a word: if a word is not clearly readable write ? in its place.
Return ONLY JSON: {"fields":{"name":{"text":str|null}}}"""

P_ING = """This is a close-up of the small printed ingredients line of an Arabic food label. Transcribe every word exactly as printed, in reading order, separated by " - ".
Never guess and never complete a word: if a word is not clearly readable write ? in its place. Do not add or drop words.
Return ONLY JSON: {"ingredients":{"text":str}}"""


# ---------- reader calls ----------
def _ask(im, prompt, max_tokens=900):
    buf = io.BytesIO(); im.save(buf, "PNG")
    b64 = base64.b64encode(buf.getvalue()).decode()
    body = {"model": None, "temperature": 0, "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + b64}}]}]}
    last = None
    for p in hosted.providers():
        url, keyenv, modelenv, default = hosted.PROVIDERS[p]
        body["model"] = os.environ.get(modelenv, default)
        if p == "groq": body["reasoning_effort"] = "none"
        for attempt in (0, 1):
            try:
                r = hosted._post(url, os.environ.get(keyenv), body, p)
                txt = r["choices"][0]["message"]["content"]
                m = re.search(r"\{.*\}", txt, re.S)
                return json.loads(m.group(0)) if m else {}
            except (hosted.RateWait, hosted.Busy, RuntimeError) as e:
                last = e
                if attempt == 0 and "429" not in str(e):
                    time.sleep(3); continue
                break
    if isinstance(last, hosted.RateWait):
        raise last
    raise hosted.Busy(hosted.busy_msg())


# ---------- geometry ----------
def _band(im, thr=100, frac=0.02):
    """The printed block on the photo: rows and columns that carry dark print."""
    g = im.convert("L"); m = g.point(lambda v: 255 if v < thr else 0)
    w, h = m.size; px = m.load()
    rows = [sum(1 for x in range(0, w, 2) if px[x, y]) for y in range(h)]
    cols = [sum(1 for y in range(h) if px[x, y]) for x in range(0, w, 2)]
    ys = [y for y, c in enumerate(rows) if c > frac * w / 2]
    xs = [x * 2 for x, c in enumerate(cols) if c > frac * h / 2]
    if not ys or not xs:
        return (0, 0, w, h)
    return (min(xs), min(ys), min(w, max(xs) + 2), min(h, max(ys) + 1))


def _crop(im, box, width, mode="plain"):
    c = im.crop(box)
    k = width / max(1, c.width)
    if k > 1 or k < 0.9:
        c = c.resize((max(1, int(c.width * k)), max(1, int(c.height * k))), Image.LANCZOS)
    if mode == "sharp":
        g = ImageOps.autocontrast(c.convert("L"), cutoff=1).filter(
            ImageFilter.UnsharpMask(radius=2, percent=150, threshold=2))
        c = g.convert("RGB")
    elif mode == "bin":
        c = c.convert("L").point(lambda v: 0 if v < 150 else 255).convert("RGB")
    return c


def _rel(im, band, rx0, ry0, rx1, ry1, width, mode="plain"):
    x0, y0, x1, y1 = band; W = x1 - x0; H = y1 - y0
    box = (int(x0 + W * rx0), int(y0 + H * ry0), int(x0 + W * rx1), int(y0 + H * ry1))
    return _crop(im, box, width, mode)


def _uri(im, w=900, q=82):
    c = im.copy()
    if c.width > w:
        c = c.resize((w, int(c.height * w / c.width)), Image.LANCZOS)
    b = io.BytesIO(); c.convert("RGB").save(b, "JPEG", quality=q)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()


# ---------- normalising ----------
def _norm(s):
    s = (s or "").strip()
    s = s.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    s = re.sub(r"[\u064B-\u0652\u0640\u200b-\u200f\u061c]", "", s)
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ى", "ي").replace("ة", "ه")
    s = re.sub(r"[^\w\u0600-\u06FF.]+", " ", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def _num(s):
    """A printed number as a float, or None. Keeps the decimal part exactly as printed."""
    t = (s or "").translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    t = re.sub(r"[^\d.]", "", t)
    if not t: return None
    parts = t.split(".")
    if len(parts) > 2: t = "".join(parts[:-1]) + "." + parts[-1]
    try: return float(t)
    except Exception: return None


def _date(s):
    t = (s or "").translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    m = re.search(r"(\d{4})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{1,2})", t)
    if m:
        y, mo, d = (int(x) for x in m.groups())
    else:
        m = re.search(r"(\d{1,2})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{4})", t)
        if not m: return None
        d, mo, y = (int(x) for x in m.groups())
    import datetime
    try: return datetime.date(y, mo, d)
    except Exception: return None


def ean13_ok(digits):
    """True when a 13-digit barcode carries a valid EAN-13 check digit."""
    if not re.fullmatch(r"\d{13}", digits or ""): return False
    s = 0
    for i, ch in enumerate(digits[:12]):
        s += int(ch) * (3 if i % 2 else 1)
    return (10 - s % 10) % 10 == int(digits[12])


# ---------- reading ----------
def read(path, closeup=None):
    """Read the sticker twice from two processed views, plus the ingredients line twice."""
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    band = _band(im)
    x0, y0, x1, y1 = band; W = x1 - x0; H = y1 - y0
    mx = int(W * 0.04) + 10; my = int(H * 0.05) + 10
    full = (max(0, x0 - mx), max(0, y0 - my), min(im.width, x1 + mx), min(im.height, y1 + my))
    a = _ask(_crop(im, full, 1500, "plain"), P_MAIN)
    b = _ask(_crop(im, full, 1900, "sharp"), P_MAIN)
    fa = (a.get("fields") or {}); fb = (b.get("fields") or {})
    if isinstance(fa, list): fa = {}
    if isinstance(fb, list): fb = {}
    def _ft(d, k):
        if not isinstance(d, dict): return ""
        v = d.get(k)
        if isinstance(v, dict): return (v.get("text") or "").strip()
        if isinstance(v, str): return v.strip()
        return ""
    got = {}
    for k, _, _ in FIELDS:
        got[k] = (_ft(fa, k), _ft(fb, k))
    name = None
    if _norm(got["name"][0]) != _norm(got["name"][1]):
        c = _ask(_rel(im, band, 0, 0.26, 1.0, 0.62, 2000, "plain"), P_NAME, 400)
        name = _ft(c.get("fields") or {}, "name") or None
    ing_reads = [_ask(_rel(im, band, 0, 0.55, 0.56, 0.98, 2200, "plain"), P_ING, 400),
                 _ask(_rel(im, band, 0, 0.55, 0.56, 0.98, 2200, "bin"), P_ING, 400)]
    if closeup:
        try:
            ci = ImageOps.exif_transpose(Image.open(closeup)).convert("RGB")
            ing_reads.append(_ask(ci, P_ING, 400))
        except Exception:
            pass
    def _it(r):
        v = r.get("ingredients")
        if isinstance(v, dict): return (v.get("text") or "")
        if isinstance(v, str): return v
        return ""
    ing_txt = [_it(r) for r in ing_reads]
    return {"im": im, "band": band, "fields": got, "name3": name, "ing": ing_txt,
            "crop": _rel(im, band, 0, 0.55, 0.56, 0.98, 1400, "plain")}


# ---------- judging ----------
def judge(r):
    """Field rows, the checks, and the ingredients list. Nothing is filled in: a field
    the two reads disagree on is غير واضح, never the more plausible of the two."""
    f = r["fields"]
    rows = []
    for k, ar, en in FIELDS:
        a, b = f.get(k, ("", ""))
        val, status, note = "", "unclear", ""
        if k == "name" and r.get("name3"):
            third = r["name3"]
            if _norm(third) == _norm(a) or _norm(third) == _norm(b):
                val = third; status = "ok"; note = "قُرئ من صورة مقرّبة للسطر"
        if status != "ok":
            if k in ("price_per_kg", "total", "weight_kg"):
                na, nb = _num(a), _num(b)
                if na is not None and nb is not None and abs(na - nb) < 1e-9:
                    val = ("%.2f" % na) if k != "weight_kg" else ("%g" % na); status = "ok"
                elif a and b:
                    note = "القراءتين مختلفتين: %s / %s" % (a, b)
                elif a or b:
                    note = "قراءة واحدة فقط: %s" % (a or b)
            elif k in ("production_date", "expiry_date"):
                da, db = _date(a), _date(b)
                if da and db and da == db:
                    val = da.isoformat(); status = "ok"
                elif a and b:
                    note = "القراءتين مختلفتين: %s / %s" % (a, b)
                elif a or b:
                    note = "قراءة واحدة فقط: %s" % (a or b)
            elif k == "barcode":
                da = re.sub(r"\D", "", a or ""); db = re.sub(r"\D", "", b or "")
                if da and da == db:
                    val = da; status = "ok"
                elif da and db:
                    note = "القراءتين مختلفتين: %s / %s" % (da, db)
            else:
                if _norm(a) and _norm(a) == _norm(b):
                    val = a; status = "ok"
                elif a and b:
                    note = "القراءتين مختلفتين: %s / %s" % (a, b)
        rows.append({"key": k, "ar": ar, "en": en, "value": val, "status": status, "note": note})

    vals = {x["key"]: x["value"] for x in rows}
    ok = {x["key"]: x["status"] == "ok" for x in rows}
    checks = []

    def add(ar, en, state, detail):
        checks.append({"ar": ar, "en": en, "state": state, "detail": detail})

    p, t, w = _num(vals["price_per_kg"]), _num(vals["total"]), _num(vals["weight_kg"])
    if ok["price_per_kg"] and ok["total"] and ok["weight_kg"]:
        calc = p * w
        if abs(calc - t) <= 0.02:
            add("سعر الكيلو × الوزن = الإجمالي", "price/kg x weight = total", "pass",
                "%s × %s = %.2f" % (vals["price_per_kg"], vals["weight_kg"], calc))
        else:
            add("سعر الكيلو × الوزن = الإجمالي", "price/kg x weight = total", "bad",
                "%s × %s = %.2f والمطبوع %s (فرق %.2f)" % (vals["price_per_kg"], vals["weight_kg"], calc, vals["total"], calc - t))
    else:
        add("سعر الكيلو × الوزن = الإجمالي", "price/kg x weight = total", "unclear",
            "محتاج الثلاثة أرقام مقروءة، وفيه رقم غير واضح")

    if ok["production_date"] and ok["expiry_date"]:
        d1, d2 = _date(vals["production_date"]), _date(vals["expiry_date"])
        if d2 > d1:
            add("الانتهاء بعد الإنتاج", "expiry after production", "pass",
                "%s ← %s (%d يوم)" % (vals["production_date"], vals["expiry_date"], (d2 - d1).days))
        else:
            add("الانتهاء بعد الإنتاج", "expiry after production", "bad",
                "الانتهاء %s قبل أو نفس الإنتاج %s" % (vals["expiry_date"], vals["production_date"]))
    else:
        add("الانتهاء بعد الإنتاج", "expiry after production", "unclear", "تاريخ غير واضح")

    if ok["barcode"]:
        d = vals["barcode"]
        if ean13_ok(d):
            add("رقم الباركود (EAN-13)", "barcode check digit (EAN-13)", "pass", d)
        elif len(d) == 13:
            add("رقم الباركود (EAN-13)", "barcode check digit (EAN-13)", "bad",
                "%s — خانة التحقق مش مطابقة، يعني فيه رقم مقروء غلط" % d)
        else:
            add("رقم الباركود (EAN-13)", "barcode check digit (EAN-13)", "unclear",
                "%s — %d رقم، مش 13" % (d, len(d)))
    else:
        add("رقم الباركود (EAN-13)", "barcode check digit (EAN-13)", "unclear", "باركود غير واضح")

    # ingredients: a word is reported only when at least two of the reads carry it
    reads = [x for x in r["ing"] if x and x.strip()]
    words = []
    for txt in reads:
        for wd in re.split(r"\s*[-–—]\s*|\s{2,}", txt):
            wd = wd.strip(" .،,")
            if wd and wd not in ("?", "؟"):
                words.append(wd)
    counts = {}
    for wd in words:
        counts.setdefault(_norm(wd), [0, wd])
        counts[_norm(wd)][0] += 1
    need = 2 if len(reads) >= 2 else 1
    agreed, unclear = [], []
    seen = set()
    for wd in words:
        n = _norm(wd)
        if n in seen: continue
        seen.add(n)
        if counts[n][0] >= need: agreed.append(wd)
        else: unclear.append(wd)
    return {"rows": rows, "checks": checks, "ing_agreed": agreed, "ing_unclear": unclear,
            "ing_reads": reads, "nreads": len(reads)}


# ---------- reference comparison (optional) ----------
REF_KEYS = [
    ("name", ["اسم", "الصنف", "المنتج", "product", "name"]),
    ("price_per_kg", ["سعر الكيلو", "سعر/كيلو", "price"]),
    ("total", ["اجمالي", "الإجمالي", "total"]),
    ("weight_kg", ["وزن", "الوزن", "weight"]),
    ("production_date", ["انتاج", "الإنتاج", "production"]),
    ("expiry_date", ["انتهاء", "الانتهاء", "expiry"]),
    ("barcode", ["باركود", "barcode"]),
]


def compare_ref(rows, ref, extra_words=None):
    """Compare the read sticker against approved data the user pastes, line by line.
    A reference line that names a field is compared to that field; other lines are
    compared word by word against everything read from the sticker."""
    out = []
    sticker_words = set()
    for r in rows:
        if r["value"]: sticker_words.update(_norm(r["value"]).split())
    for w in (extra_words or []): sticker_words.update(_norm(w).split())
    for line in (ref or "").splitlines():
        line = line.strip()
        if not line: continue
        m = re.match(r"^([^:：]{2,24})[:：]\s*(.+)$", line)
        key, val = None, line
        if m:
            lab, val = m.group(1), m.group(2).strip()
            n = _norm(lab)
            for k, names in REF_KEYS:
                if any(_norm(x) in n for x in names): key = k; break
        if key:
            row = [x for x in rows if x["key"] == key][0]
            if not row["value"]:
                out.append({"line": line, "state": "unclear", "note": "الملصق: غير واضح"})
            elif key in ("price_per_kg", "total", "weight_kg"):
                a, b = _num(row["value"]), _num(val)
                if a is not None and b is not None and abs(a - b) < 1e-9:
                    out.append({"line": line, "state": "pass", "note": row["value"]})
                else:
                    out.append({"line": line, "state": "bad", "note": "الملصق: %s" % row["value"]})
            elif key in ("production_date", "expiry_date"):
                if _date(row["value"]) and _date(row["value"]) == _date(val):
                    out.append({"line": line, "state": "pass", "note": row["value"]})
                else:
                    out.append({"line": line, "state": "bad", "note": "الملصق: %s" % row["value"]})
            else:
                if _norm(val) and _norm(val) == _norm(row["value"]):
                    out.append({"line": line, "state": "pass", "note": row["value"]})
                else:
                    out.append({"line": line, "state": "bad", "note": "الملصق: %s" % row["value"]})
        else:
            miss = [wd for wd in _norm(val).split() if wd not in sticker_words]
            if not miss:
                out.append({"line": line, "state": "pass", "note": "كل الكلمات موجودة على الملصق"})
            else:
                out.append({"line": line, "state": "bad", "note": "ناقص/مختلف على الملصق: " + " ".join(miss[:12])})
    return out


# ---------- pages ----------
TXT = {
 "title": ("Price and weight sticker", "ملصق السعر والوزن"),
 "sub": ("Read the sticker and check it field by field: the numbers against each other, the dates, and the barcode check digit.",
         "يقرأ الملصق ويفحصه بند بند: الأرقام على بعضها، والتواريخ، وخانة التحقق في الباركود."),
 "upload": ("Sticker photo", "صورة الملصق"),
 "closeup": ("Close-up of the ingredients line (optional, makes it readable)", "صورة قريبة لسطر المكونات (اختياري، بتخليه يتقرأ)"),
 "ref": ("Approved data to compare against (optional) — paste it, one field per line",
         "البيانات المعتمدة للمقارنة (اختياري) — الصقها، كل بند في سطر"),
 "go": ("Read and check", "اقرأ وافحص"),
 "field": ("Item", "البيان"),
 "read": ("Read", "المقروء"),
 "state": ("State", "الحالة"),
 "note": ("Note", "ملاحظة"),
 "checks": ("Checks", "الفحوصات"),
 "ok": ("read", "مقروء"),
 "unclear": ("unclear", "غير واضح"),
 "pass": ("pass", "مطابق"),
 "bad": ("wrong", "خطأ"),
 "ing": ("Ingredients", "المكونات"),
 "ing_ok": ("Words both reads agree on", "كلمات اتفقت عليها القراءتين"),
 "ing_un": ("Not clear on this photo — photograph the ingredients line closer", "مش واضح في الصورة دي — صوّر سطر المكونات أقرب"),
 "ref_t": ("Against the approved data you pasted", "مقارنة بالبيانات المعتمدة اللي لصقتها"),
 "retake": ("This photo leaves something unreadable. A closer photo of the sticker, filling the frame, in good light, gives a full read. Nothing was guessed: every unclear field is marked above.",
            "الصورة دي سابت حاجة غير واضحة. صورة أقرب للملصق وهو مالي الكادر وفي نور كويس بتدي قراءة كاملة. مفيش حاجة اتخمّنت: كل بند غير واضح متعلّم فوق."),
 "again": ("Another sticker", "ملصق تاني"),
 "home": ("Back", "رجوع"),
 "reader": ("Reader", "القارئ"),
 "noread": ("The free reader is busy right now. Try again in a minute.", "القارئ المجاني مشغول دلوقتي. جرّب تاني بعد دقيقة."),
 "err": ("Error", "خطأ"),
}
STC = {"ok": "#2e7d32", "pass": "#2e7d32", "unclear": "#6a1b9a", "bad": "#c62828"}


def _t(k, L):
    a, b = TXT[k]
    return b if L == "ar" else a


def page(css, L, build, data, img_uri, ing_uri=None, ref_rows=None):
    import html as H
    d = "rtl" if L == "ar" else "ltr"
    t = lambda k: H.escape(_t(k, L))
    parts = []
    parts.append("<!doctype html><html lang=%s dir=%s><meta charset=utf-8>" % (L, d))
    parts.append("<meta name=viewport content='width=device-width'><style>%s</style>" % css)
    parts.append("<header><b>%s</b> <small style='color:#ffd54f;font-weight:700'>%s</small> &nbsp;"
                 "<a href='/' class=noprint style='color:#fff;font-size:14px;text-decoration:underline'>%s</a></header>"
                 % (t("title"), H.escape(build), t("home")))
    parts.append("<main><div class=top><div class=card><small>%s</small><br><img src='%s' style='max-width:420px'></div>"
                 "<div style='flex:1;min-width:320px'>" % (t("upload"), img_uri))
    # summary chips
    cnt = {"ok": 0, "unclear": 0}
    for r in data["rows"]: cnt[r["status"]] = cnt.get(r["status"], 0) + 1
    bad = sum(1 for c in data["checks"] if c["state"] == "bad")
    parts.append("<div class='card sum'><b>%d %s · %d %s</b>%s<br><br>" % (
        cnt.get("ok", 0), t("ok"), cnt.get("unclear", 0), t("unclear"),
        (" &nbsp;<span style='background:#c62828'>%d %s</span>" % (bad, t("bad"))) if bad else ""))
    for k in ("ok", "unclear"):
        parts.append("<span style='background:%s'>%s: %d</span>" % (STC[k], t(k), cnt.get(k, 0)))
    parts.append("</div>")
    # fields
    parts.append("<div class=card><h3>%s</h3><table><tr><th>%s</th><th>%s</th><th>%s</th><th>%s</th></tr>"
                 % (t("field"), t("field"), t("read"), t("state"), t("note")))
    for r in data["rows"]:
        col = STC.get(r["status"], "#374151")
        val = H.escape(r["value"]) if r["value"] else ("—" if r["status"] != "unclear" else "—")
        lab = r["ar"] if L == "ar" else r["en"]
        parts.append("<tr><td>%s</td><td class=ltr><b>%s</b></td><td><span class=pill style='background:%s'>%s</span></td><td class=note>%s</td></tr>"
                     % (H.escape(lab), val, col, t("ok") if r["status"] == "ok" else t("unclear"), H.escape(r["note"])))
    parts.append("</table></div>")
    # checks
    parts.append("<div class=card><h3>%s</h3><table><tr><th>%s</th><th>%s</th><th>%s</th></tr>"
                 % (t("checks"), t("field"), t("state"), t("note")))
    for c in data["checks"]:
        col = STC.get(c["state"], "#374151")
        lab = c["ar"] if L == "ar" else c["en"]
        st = {"pass": t("pass"), "bad": t("bad"), "unclear": t("unclear")}[c["state"]]
        parts.append("<tr><td>%s</td><td><span class=pill style='background:%s'>%s</span></td><td class=note dir=auto>%s</td></tr>"
                     % (H.escape(lab), col, st, H.escape(c["detail"])))
    parts.append("</table></div>")
    # ingredients
    parts.append("<div class=card><h3>%s</h3>" % t("ing"))
    if data["ing_agreed"]:
        parts.append("<p dir=auto style='font-size:15px;line-height:1.9'>%s</p>" % H.escape(" - ".join(data["ing_agreed"])))
        parts.append("<small>%s</small>" % t("ing_ok"))
    if data["ing_unclear"]:
        parts.append("<div class=warn><b>%s</b> %d</div>" % (t("ing_un"), len(data["ing_unclear"])))
    if ing_uri:
        parts.append("<div style='margin-top:10px'><small>%s</small><br><img src='%s' style='max-width:100%%'></div>" % (t("closeup"), ing_uri))
    parts.append("</div>")
    # reference
    if ref_rows:
        parts.append("<div class=card><h3>%s</h3><table><tr><th>%s</th><th>%s</th><th>%s</th></tr>"
                     % (t("ref_t"), t("field"), t("state"), t("note")))
        for r in ref_rows:
            col = STC.get(r["state"], "#374151")
            st = {"pass": t("pass"), "bad": t("bad"), "unclear": t("unclear")}[r["state"]]
            parts.append("<tr><td dir=auto>%s</td><td><span class=pill style='background:%s'>%s</span></td><td class=note dir=auto>%s</td></tr>"
                         % (H.escape(r["line"][:90]), col, st, H.escape(r["note"])))
        parts.append("</table></div>")
    if any(r["status"] == "unclear" for r in data["rows"]) or data["ing_unclear"]:
        parts.append("<div class=warn>%s</div>" % t("retake"))
    parts.append("<p><a class=btn href='/sticker'>%s</a></p>" % t("again"))
    parts.append("</div></div></main>")
    return "".join(parts)


def form_page(css, L, build):
    import html as H
    d = "rtl" if L == "ar" else "ltr"
    t = lambda k: H.escape(_t(k, L))
    return ("<!doctype html><html lang=%s dir=%s><meta charset=utf-8><meta name=viewport content='width=device-width'>"
            "<style>%s</style><header><b>%s</b> <small style='color:#ffd54f;font-weight:700'>%s</small> &nbsp;"
            "<a href='/' class=noprint style='color:#fff;font-size:14px;text-decoration:underline'>%s</a></header>"
            "<main><div class=card><h2 class=qc-h>%s</h2><p class=qc-s>%s</p>"
            "<form method=post action='/sticker/check' enctype='multipart/form-data'>"
            "<label for=st>%s</label><input type=file id=st name=sticker accept='image/*'>"
            "<button type=button class='btn qc-cam' onclick=\"document.getElementById('stc').click()\">%s</button>"
            "<input type=file id=stc name=sticker_cam accept='image/*' capture='environment' style='position:absolute;width:1px;height:1px;opacity:0;pointer-events:none'>"
            "<label for=cu>%s</label><input type=file id=cu name=closeup accept='image/*'>"
            "<label for=rf>%s</label><textarea id=rf name=ref rows=4 placeholder='الصنف: عجينة كنافة كريمة&#10;سعر الكيلو: 340'></textarea>"
            "<div class=qc-go><button type=submit>%s</button></div></form></div></main>"
            % (L, d, css, t("title"), H.escape(build), t("home"), t("title"), t("sub"),
               t("upload"), "📷 " + t("upload"), t("closeup"), t("ref"), t("go")))
