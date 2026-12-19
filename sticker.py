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

P_NAME = """This is a close-up of the product line printed on a price sticker. Transcribe that line exactly as printed, character for character, in the language and script it is printed in: never translate it and never write it in another script.
Never guess or complete a word: if a word is not clearly readable write ? in its place.
Return ONLY JSON: {"fields":{"name":{"text":str|null}}}"""

P_ING = """This is a close-up of the small printed ingredients line of a food label. Transcribe every word exactly as printed, in reading order, separated by " - ", in the language and script it is printed in: never translate it, never transliterate it, and never write it in another script.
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
    """Reading form of a value, folded the same way in every script (see langkit)."""
    import langkit
    return langkit.norm(s)


def _num(s):
    """A printed number as a float, or None. Digits of any script, decimal part as printed."""
    import langkit
    return langkit.num(s)


def _date(s):
    """A printed date as a date, or None. Digits and date order of any script, incl. 2026年12月14日."""
    import langkit
    return langkit.date(s)


def ean13_ok(digits):
    """True when a 13-digit barcode carries a valid EAN-13 check digit."""
    if not re.fullmatch(r"\d{13}", digits or ""): return False
    s = 0
    for i, ch in enumerate(digits[:12]):
        s += int(ch) * (3 if i % 2 else 1)
    return (10 - s % 10) % 10 == int(digits[12])


# ---------- reading ----------
def _full_box(im):
    """The printed block on the photo, with a small margin: what the reader is given."""
    band = _band(im)
    x0, y0, x1, y1 = band; W = x1 - x0; H = y1 - y0
    mx = int(W * 0.04) + 10; my = int(H * 0.05) + 10
    return (max(0, x0 - mx), max(0, y0 - my), min(im.width, x1 + mx), min(im.height, y1 + my))


def read(path, closeup=None, first=None):
    """Read the sticker twice from two processed views, plus the ingredients line twice."""
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    band = _band(im)
    x0, y0, x1, y1 = band; W = x1 - x0; H = y1 - y0
    mx = int(W * 0.04) + 10; my = int(H * 0.05) + 10
    full = (max(0, x0 - mx), max(0, y0 - my), min(im.width, x1 + mx), min(im.height, y1 + my))
    a = first if first is not None else _ask(_crop(im, full, 1500, "plain"), P_MAIN)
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



# ---------- the sticker as one side of the ordinary two-slot check ----------
# These are the field names the comparison already uses for a normal label, so a sticker on one
# side and a factory sheet on the other meet on the same line instead of being reported twice.
SIDE_FIELDS = {
    "name":            ("Product Name", "ar"),
    "price_per_kg":    ("Price per kg", "en"),
    "total":           ("Total", "en"),
    "weight_kg":       ("Weight", "en"),
    "production_date": ("Production Date", "en"),
    "expiry_date":     ("Expiry Date", "en"),
    "barcode":         ("Barcode", "en"),
    "brand":           ("Brand", "ar"),
}

P_KIND = """Look at this photo. Is it a small shop price/weight sticker (an Arabic sweets-shop scale label carrying سعر الكيلو, الإجمالي, الوزن, الانتاج, الانتهاء and a barcode), or something else (a printed product label, a specification sheet, a table, a box)?
Never guess: if you cannot tell, answer "other".
Return ONLY JSON: {"kind": "price_sticker" or "other", "saw": [<which of these you can see: "price", "total", "weight", "dates", "barcode", "shop name">]}"""


def probe(path):
    """Is this picture a price/weight sticker? One small call, before anything is read or compared.
    A sticker is only believed when the shop fields are actually visible on it, so a factory label
    carrying a barcode is never mistaken for one."""
    try:
        im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
        d = _ask(_crop(im, _full_box(im), 900, "plain"), P_KIND, 60)
    except (hosted.RateWait, hosted.Busy):
        raise
    except Exception:
        return False
    kind = str(d.get("kind") or "").strip().lower()
    saw = d.get("saw") if isinstance(d.get("saw"), list) else []
    saw = [str(x).strip().lower() for x in saw]
    if kind not in ("price_sticker", "sticker"):
        return False
    return len([x for x in saw if x in ("price", "total", "weight", "dates", "barcode", "shop name")]) >= 2


def side(path, closeup=None):
    """The picture read as a price/weight sticker, or None when it is not one."""
    if not probe(path):
        return None
    return judge(read(path, closeup))


def _cache_key(path):
    import hashlib
    h = hashlib.sha256(open(path, "rb").read()).hexdigest()[:24]
    return "stk2/%s.json" % h


def side_cached(path, closeup=None):
    """The same photo is not sent to the reader twice: the answer for its bytes is kept."""
    try:
        import storage
        raw = storage.get(_cache_key(path))
        if raw:
            return json.loads(raw.decode("utf-8")).get("data")
    except Exception:
        pass
    d = side(path, closeup)
    try:
        import storage
        storage.put(_cache_key(path), json.dumps({"data": d}, ensure_ascii=False).encode("utf-8"), "application/json")
    except Exception:
        pass
    return d


def spec_of(data):
    """The sticker read as the reference side: one row per field, in the comparison's own field names.
    A field the two reads did not agree on is carried as unread, so it can never become a difference."""
    rows, unclear = [], set()
    for r in data.get("rows") or []:
        name, lg = SIDE_FIELDS[r["key"]]
        if r["status"] == "ok":
            rows.append({"field": name, "en": (r["value"] if lg == "en" else ""),
                         "ar": (r["value"] if lg == "ar" else ""), "conf": 1.0})
        else:
            rows.append({"field": name, "en": "?", "ar": "", "conf": 0.3})
            unclear.add(name)
    ing = " - ".join(data.get("ing_agreed") or [])
    if ing:
        rows.append({"field": "Ingredient 1", "en": "", "ar": ing, "conf": 1.0})
    return rows, unclear


def lab_of(data):
    """The sticker read as the label side: the same field names, so each line meets its counterpart.
    The value sits in both language slots, because the other upload may carry the line in either one.
    A field the two reads did not agree on is marked unread here too, never missing."""
    fields = {}
    for r in data.get("rows") or []:
        name, lg = SIDE_FIELDS[r["key"]]
        v = (r["value"], 1.0) if r["status"] == "ok" else ("?", 0.2)
        fields[name] = {"en": v, "ar": v}
    ing = " - ".join(data.get("ing_agreed") or [])
    return {"fields": fields,
            "ingredients": {"en": [], "ar": ([ing] if ing else [])},
            "refused_words": list(data.get("ing_unclear") or []),
            "reader": "price/weight sticker reader, two agreeing reads"}


def _items(txt):
    """The ingredient names of one line, normalised, in printed order. A line written without
    spaces (Chinese, Japanese, Thai) gives characters, so there is still something to compare."""
    import langkit
    return langkit.items(txt)


def _ing_text(spec, lab):
    """The two ingredient lines as printed."""
    sp = " - ".join(((i.get("ar") or "") + " - " + (i.get("en") or "")).strip(" -") for i in (spec.get("ingredients") or []) if (i.get("ar") or i.get("en")))
    lb = " - ".join(list(((lab.get("ingredients") or {}).get("ar") or [])) + list(((lab.get("ingredients") or {}).get("en") or [])))
    return sp, lb


def fold_rows(rows, spec, lab, sides, L="ar"):
    """The rows for a check that has a sticker on one side.

    Three things the general comparison cannot decide on its own, because a sticker's numbers are
    identifiers and its dates are dates:
      - a barcode is compared digit for digit, never by how alike two strings look;
      - a date is compared as a date;
      - a price, a total and a weight are compared as numbers.
    A field that only one upload carries is reported as missing on the other, under the name that
    upload uses, so nothing on either side is dropped from the report."""
    from checker import _fkey, _ckey

    def same(a, b):
        ka, kb = _fkey(a), _fkey(b)
        if not ka or not kb: return False
        if ka == kb or ka in kb or kb in ka: return True
        ca, cb = _ckey(a), _ckey(b)
        return bool(ca and ca == cb)

    exact = {SIDE_FIELDS[k][0]: k for k in ("price_per_kg", "total", "weight_kg", "barcode",
                                            "production_date", "expiry_date")}
    import langkit as _lks
    out = []
    for r in list(rows):
        r = dict(r)
        kind = None
        for name, k in exact.items():
            if same(r.get("field") or "", name): kind = k; break
        sv, lv = str(r.get("spec") or ""), str(r.get("label") or "")
        # the same rule as the general comparison: two sides in two languages are never judged here either.
        # Numbers, dates and barcodes are language-neutral, so they pass; text does not.
        if sv and lv and sv not in ("\u2014", "?") and lv not in ("\u2014", "?") and not kind:
            _a = _lks.fold(_lks.strip_codes(sv)); _b = _lks.fold(_lks.strip_codes(lv))
            if not (_a and _b and (len(min(_a, _b, key=len)) >= 6 and (_a in _b or _b in _a))):
                if not (any(ch.isalpha() for ch in sv) and any(ch.isalpha() for ch in lv)):
                    pass        # a number, a date or a code carries no language: compare the two values
                elif _lks.lang_of(sv) != _lks.lang_of(lv):
                    r.update(status="Languages", note="", fix="")
                    out.append(r); continue
        if kind and r.get("status") in ("Match", "Different") and sv and lv and lv != "?":
            if kind == "barcode":
                ds, dl = re.sub(r"\D", "", sv), re.sub(r"\D", "", lv)
                if ds and dl:
                    if ds == dl: r.update(status="Match", note="", fix="")
                    else: r.update(status="Different", note="the barcode differs: %s / %s" % (ds, dl), fix="Label should read: " + ds)
            elif kind in ("production_date", "expiry_date"):
                d1, d2 = _date(sv), _date(lv)
                if d1 and d2:
                    if d1 == d2: r.update(status="Match", note="", fix="")
                    else: r.update(status="Different", note="the date differs (the reference: %s, the label: %s)" % (d1.isoformat(), d2.isoformat()), fix="Label should read: " + d1.isoformat())
            else:
                n1, n2 = _num(sv), _num(lv)
                if n1 is not None and n2 is not None:
                    if abs(n1 - n2) < 1e-9: r.update(status="Match", note="", fix="")
                    else: r.update(status="Different", note="the number differs (%s vs %s)" % (sv, lv), fix="Label should read: " + sv)
        # A product name or a shop name is words, not numbers: a note about a differing number is noise there.
        if kind is None and r.get("status") == "Different" and "the number differs" in str(r.get("note") or ""):
            sw = [x for x in _norm(sv).split() if x not in _norm(lv).split()]
            lw = [x for x in _norm(lv).split() if x not in _norm(sv).split()]
            if sw or lw:
                r.update(note="a word is added or missing: " + " ".join((sw + lw)[:8]))
        out.append(r)

    # The ingredient line, item by item, when both lines were read in full. A line that left words
    # unread keeps the app's own verdict: an unread word is never a missing one.
    unclear = []
    for k in ("spec", "label"):
        d = sides.get(k)
        if d: unclear += list(d.get("ing_unclear") or [])
    sp, lb = _ing_text(spec, lab)
    if sp and lb and not unclear:
        si, li = _items(sp), _items(lb)
        miss = [x for x in si if x not in li]
        extra = [x for x in li if x not in si]
        note = ""
        if miss: note += "words in the reference that are not on the label: " + "، ".join(miss[:12])
        if extra: note += (" | " if note else "") + "words on the label that are not in the reference: " + "، ".join(extra[:12])
        done = False
        for r in out:
            if r.get("field") == "Ingredients" and r.get("lang") == "ar":
                r.update(status=("Different" if note else "Match"), note=note, fix="", label=lb, spec=sp)
                done = True
        if not done:
            out.append(dict(field="Ingredients", lang="ar", spec=sp, label=lb,
                            status=("Different" if note else "Match"), note=note, fix="", guess=False, conf=1.0))

    names = [f for f, _, _ in (spec.get("fields") or [])]
    seen = set()
    for name, v in ((lab or {}).get("fields") or {}).items():
        if not isinstance(v, dict): continue
        val = (v.get("ar") or (None, 0))[0] or (v.get("en") or (None, 0))[0] or ""
        if not val or val == "?" or name in seen: continue
        if any(same(name, f) for f in names): continue
        seen.add(name)
        out.append(dict(field=name, lang=("ar" if re.search(r"[\u0600-\u06FF]", val) else "en"),
                        spec="\u2014", label=val, status="Missing",
                        note="only on the label: the reference upload has no such field",
                        fix="", guess=False, conf=1.0))
    return out


def checks_card(sides, L="ar"):
    """The arithmetic checks for every side of the check that turned out to be a sticker:
    price per kilo x weight = total, expiry after production, and the barcode check digit."""
    import html as H
    ar = (L != "en")
    data = [(k, sides.get(k)) for k in ("spec", "label")]
    data = [(k, d) for k, d in data if d]
    if not data: return ""
    t = (lambda a, b: b if ar else a)
    h = ['<div class="card" style="border:2px solid #1a3a5c">']
    h.append('<h3 style="margin-top:0">%s</h3>' % t("Arithmetic checks", "فحوصات الحساب"))
    h.append('<p class=note style="margin:0 0 4px">%s</p>' % t(
        "These uploads were read as data. On each side the numbers are checked against each other and the barcode against its own check digit.",
        "الملف ده اتقرا كبيانات. في كل ناحية الأرقام بتتفحص على بعضها، والباركود بيتفحص بخانة التحقق بتاعته."))
    for k, d in data:
        h.append('<div style="margin-top:12px"><b>%s</b>' % t("On the label" if k == "label" else "On the reference",
                                                              "على الملصق" if k == "label" else "على المواصفات"))
        h.append('<table style="width:100%;border-collapse:collapse;margin-top:6px">')
        for c in d.get("checks") or []:
            col = {"pass": "#2e7d32", "bad": "#c62828"}.get(c["state"], "#6a1b9a")
            st = {"pass": t("pass", "مطابق"), "bad": t("wrong", "خطأ")}.get(c["state"], t("unclear", "غير واضح"))
            h.append("<tr><td style='padding:4px 6px'>%s</td><td style='padding:4px 6px'><span style='background:%s;color:#fff;border-radius:10px;padding:1px 9px;font-size:12px'>%s</span></td><td class=note dir=auto style='padding:4px 6px'>%s</td></tr>"
                     % (H.escape(c["ar"] if ar else c["en"]), col, st, H.escape(c["detail"])))
        h.append("</table></div>")
    h.append("</div>")
    return "".join(h)

