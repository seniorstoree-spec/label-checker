"""The supervisor that sits between the photo and the comparison.

Two jobs, in the order a person does them:

1. Look at the photo before trusting it. A tilted, blurred, glared, shadowed, too-far or cut-off photo is
   sent back for a retake with the exact thing to fix, instead of being read and judged. Everything this
   needs is measured from the pixels (and from where the reader put each printed line), so it costs no
   reader call and no model call.

2. Check what the reader returned before believing it. A text-only pass over the extracted lines flags what
   cannot plausibly be printed on a label: a word broken in two, two printed lines glued into one, a run of
   garbage, a number where a word belongs, Latin text inside an Arabic sentence. Each flagged line gets its
   own region read again, at most twice, and the comparison uses the better reading.

Anything still unresolved after that is not judged: it is reported as غير حاسم with both texts, never as a
match and never as a difference.
"""
import os, re, json, base64

# ---------- 1. the photo gate ----------
def _gate_cfg():
    return {"min_side": int(os.environ.get("GATE_MIN_SIDE", "400")),
            "max_skew": float(os.environ.get("GATE_MAX_SKEW", "4.0")),
            "min_line_h": float(os.environ.get("GATE_MIN_LINE_H", "9")),
            "blur": float(os.environ.get("GATE_BLUR", "3.0")),
            "blown": float(os.environ.get("GATE_BLOWN", "252")),
            "dark": float(os.environ.get("GATE_DARK", "60"))}

def photo_gate(path):
    """What the pixels alone say before anything is read: a photo too small, or print too soft to read.
    Only the ink is measured, so a white label is not mistaken for a glare and a plain page is not a blur."""
    from PIL import Image, ImageOps, ImageFilter, ImageStat
    cfg = _gate_cfg(); out = []
    try:
        im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    except Exception:
        return ["unreadable"]
    w, h = im.size
    if min(w, h) < cfg["min_side"]:
        out.append("small")
    try:
        g = im.convert("L"); g.thumbnail((500, 500))
        ink = g.point(lambda v: 255 if v < 190 else 0)
        n_ink = sum(ink.histogram()[255:])
        if n_ink >= 0.004 * g.width * g.height:
            edges = g.filter(ImageFilter.FIND_EDGES)
            vals = [edges.getpixel((x, y)) for x in range(0, edges.width, 2) for y in range(0, edges.height, 2)
                    if ink.getpixel((x, y))]
            if vals:
                m = sum(vals) / float(len(vals))
                if m < cfg["blur"]: out.append("blur")
    except Exception:
        pass
    try:
        sk = estimate_skew(path)
        if abs(sk) > cfg["max_skew"]:
            out.append("tilt_right" if sk > 0 else "tilt_left")
    except Exception:
        pass
    return out

def estimate_skew(path, limit=10.0, step=1.5):
    """How far the print is turned, in degrees, from the pixels alone: the angle whose straightened copy has the
    strongest row-to-row contrast, which is what a page of printed lines looks like when it is level."""
    from PIL import Image, ImageOps
    try:
        im = ImageOps.exif_transpose(Image.open(path)).convert("L")
        im.thumbnail((600, 600))
        best = 0.0; best_score = -1.0
        a = -limit
        while a <= limit + 1e-6:
            r = im.rotate(a, resample=Image.BILINEAR, fillcolor=255)
            r.thumbnail((420, 420))
            px = list(r.getdata()); w = r.width
            # row means: a level page has rows that are either ink or paper, so the row means vary the most
            sums = [0] * r.height
            for i, v in enumerate(px):
                sums[i // w] += v
            m = sum(sums) / float(len(sums) or 1)
            var = sum((x - m) ** 2 for x in sums) / float(len(sums) or 1)
            if var > best_score: best_score = var; best = a
            a += step
        return round(best, 1)
    except Exception:
        return 0.0

def geometry_gate(items, size, img_path=None):
    """What the reader's own line boxes say about the photo: a tilt, print too small, a line sitting in glare
    or in shadow. Measured where the print actually is, so a white label is never called a glare."""
    from PIL import Image, ImageOps
    cfg = _gate_cfg(); out = []; skew = None; lh = None
    im = None
    if img_path:
        try: im = ImageOps.exif_transpose(Image.open(img_path)).convert("L")
        except Exception: im = None
    try:
        H = float((size or (0, 0))[1]) or 1.0
        W = float((size or (0, 0))[0]) or 1.0
        angs = []; hs = []
        for it in (items or []):
            if len(it) >= 6 and isinstance(it[5], (int, float)): angs.append(float(it[5]))
            if len(it) >= 4 and isinstance(it[3], (int, float)): hs.append(float(it[3]))
        if angs:
            angs.sort(); skew = angs[len(angs) // 2]
            if abs(skew) > cfg["max_skew"]:
                out.append("tilt_right" if skew > 0 else "tilt_left")
        if hs:
            hs.sort(); lh = hs[len(hs) // 2]
            if lh < cfg["min_line_h"] or lh / H < 0.006: out.append("far")
        if im is not None and items:
            # the printed lines themselves: a line whose pixels are blown out or almost black cannot be read
            sx = im.width / (W or 1.0); sy = im.height / (H or 1.0)
            blown = dark = 0; n = 0
            for it in (items or [])[:40]:
                try:
                    t, x, y, hh, ww = it[0], it[1], it[2], it[3], it[4]
                except Exception:
                    continue
                if not str(t).strip(): continue
                box = (max(0, int(x * sx)), max(0, int((y - hh / 2.0) * sy)),
                       min(im.width, int((x + ww) * sx)), min(im.height, int((y + hh / 2.0) * sy)))
                if box[2] - box[0] < 4 or box[3] - box[1] < 3: continue
                reg = im.crop(box); px = list(reg.getdata()); n += 1
                if not px: continue
                mean = sum(px) / float(len(px))
                if mean >= cfg["blown"]: blown += 1
                elif mean <= cfg["dark"]: dark += 1
            if n and blown >= max(2, int(n * 0.5)): out.append("glare")
            if n and dark >= max(2, int(n * 0.5)): out.append("shadow")
    except Exception:
        pass
    return out, skew, lh

GATE_TEXT = {
    "small": ("الصورة صغيرة أو مقصوصة",
              "أكبر دقة تقدر عليها: صوّر العلبة بكاميرا الموبايل من غير قص، أو ارفع الصورة الأصلية بدل سكرين شوت.",
              "Higher resolution: photograph the carton with the phone camera and don't crop, or upload the original photo instead of a screenshot."),
    "blur": ("الصورة مش واضحة (مهزوزة)",
             "ثبّت الموبايل على الطرابيزة أو استند على حاجة، واضغط التصوير بهدوء. لو الكاميرا بتعمل تركيز تلقائي استنى ثانية قبل ما تصوّر.",
             "Hold the phone still (rest it on the table), and give the camera a second to focus before shooting."),
    "glare": ("في لمعة على الملصق",
              "ابعد اللمبة المباشرة أو غيّر زاوية الموبايل شوية، وصوّر في نور النهار الجانبي بدل لمبة السقف.",
              "Move away from the direct light or change the angle; use side daylight instead of a ceiling lamp."),
    "shadow": ("في ظل غطى جزء من الملصق",
               "خلّي الإضاءة من الجنب ومن غير حاجة تعمل ظل على الكلام، أو صوّر بره في نور النهار.",
               "Light it from the side with nothing casting a shadow on the print, or shoot in daylight."),
    "far": ("الكلام صغير في الصورة",
            "قرّب الكاميرا لحد ما الملصق يملا الصورة كلها، وصوّر الجزء اللي تحت لوحده لو السطر طويل.",
            "Move closer until the label fills the frame, and photograph the bottom part on its own if the line is long."),
    "tilt_right": ("الصورة مايلة لليمين",
                   "صوّر عمودي على العلبة، مش بزاوية. خلّي حواف الملصق موازية لحواف الشاشة.",
                   "Shoot straight on, not at an angle: keep the label's edges parallel to the screen edges."),
    "tilt_left": ("الصورة مايلة للشمال",
                  "صوّر عمودي على العلبة، مش بزاوية. خلّي حواف الملصق موازية لحواف الشاشة.",
                  "Shoot straight on, not at an angle: keep the label's edges parallel to the screen edges."),
    "unreadable": ("الملف مش صورة مقروءة", "ارفع صورة JPG أو PNG للملصق.", "Upload the label as a JPG or PNG."),
}
GATE_WHERE = {"glare": "لو اللمعة على جزء معين، غيّر الزاوية وصوّر الجزء ده لوحده.",
              "shadow": "لو الظل على جزء معين، صوّر الجزء ده لوحده.",
              "far": "لو الجزء الصغير تحت، صوّره قريب في صورة زيادة.",
              "tilt_right": "لو الملصق مايل في العلبة نفسها، صوّره وهي متسطحة.",
              "tilt_left": "لو الملصق مايل في العلبة نفسها، صوّره وهي متسطحة."}

def gate_page_text(codes, L="ar"):
    """The retake page: what is wrong, and exactly what to do about it."""
    codes = [c for c in (codes or []) if (c in GATE_TEXT or str(c).startswith("unclear:"))]
    if not codes: return None
    if str(codes[0]).startswith("unclear:"):
        names = str(codes[0]).split(":", 1)[1].strip()
        head = ("في سطر مش واضح في الصورة، فمش هقارن قبل ما يتقرأ" if L == "ar"
                else "A line is not clear in the photo, so nothing is compared until it is read")
        if L != "ar":
            return head, ["The line cannot be read on the photo: " + names,
                          "Photograph that part on its own, closer, in plain light without flash."]
        return head, ["السطر ده مش واضح: " + names,
                      "قرّب الكاميرا على الجزء ده وصوّره لوحده في نور عادي من غير فلاش، وبعدين ارفع الصورة تاني."]
    title = GATE_TEXT[codes[0]][0 if L == "ar" else 0]
    head = "الصورة محتاجة تتصوّر تاني قبل المقارنة" if L == "ar" else "The photo needs another shot before comparing"
    lines = []
    for c in codes[:3]:
        ar, hi, en = GATE_TEXT[c]
        lines.append(ar + " — " + (hi if L == "ar" else en))
        if L == "ar" and GATE_WHERE.get(c): lines.append(GATE_WHERE[c])
    return head, lines

# ---------- 2. the post-read supervisor ----------
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = os.environ.get("SUPERVISOR_MODEL", "openai/gpt-oss-120b")
SUPERVISOR_PROMPT = """You check the raw lines a vision reader returned from a food product label before anyone
compares them with the approved specification. You never correct the text and never translate it.

For each line, decide whether it can plausibly be what is printed on a label. Flag a line only for one of these:
- broken: a word split by a space or by a stray character ("المن ت ج", "يح فظ")
- glued: two printed lines run into one with no separator where a new field clearly starts
- garbage: a run of characters that is not a word in the line's own language
- number_word: digits inside a word that should be letters, or a number where the line's own wording needs a word
- mixed: Latin letters inside an Arabic sentence (or Arabic inside a Latin sentence) that is not a brand or a unit
- duplicate: the same text repeated twice in the line

Never flag: correct Arabic or English, a price, a weight, a date, a barcode, a tax number, a brand name in Latin
letters inside an Arabic line, a bracket, a stray punctuation mark, or a short line that is simply a code.

Return ONLY JSON: {"bad": [{"i": <0-based line index>, "why": "<one of the codes above>"}]}
An empty list is the right answer for clean lines. Be strict: a false flag costs a reader call."""

def _groq_key():
    k = (os.environ.get("GROQ_API_KEY") or "").strip()
    if k: return k
    for p in (os.path.expanduser("~/.groq_key"), "/home/sandbox/.vault/groq-api-key-label-checker-91bac8/password"):
        try:
            t = open(p, encoding="utf-8").read().strip()
            if t: return t
        except Exception:
            continue
    return ""

def supervise_lines(lines, L="ar", timeout=20):
    """Which lines the text model cannot believe, with its reason. Never edits the text itself."""
    import urllib.request
    key = _groq_key()
    if not key or not lines: return {}
    body = {"model": GROQ_MODEL, "temperature": 0, "max_tokens": 900,
            "messages": [{"role": "system", "content": SUPERVISOR_PROMPT},
                         {"role": "user", "content": json.dumps({"lines": [l for l in lines]}, ensure_ascii=False)}]}
    req = urllib.request.Request(GROQ_URL, data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"Authorization": "Bearer " + key, "Content-Type": "application/json",
                                          # Cloudflare in front of the API answers a bare urllib agent with 403/1010
                                          "User-Agent": "label-checker-supervisor/1.0 (+https://label-checker-emk.vercel.app)"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.loads(r.read().decode("utf-8"))
        txt = (d.get("choices") or [{}])[0].get("message", {}).get("content") or ""
        m = re.search(r"\{.*\}", txt, re.S)
        if not m: return {}
        out = json.loads(m.group(0))
        bad = {}
        for it in (out.get("bad") or []):
            try:
                i = int(it.get("i"))
            except Exception:
                continue
            if 0 <= i < len(lines): bad[i] = str(it.get("why") or "bad")[:40]
        return bad
    except Exception:
        return {}

_AR_FOLD = {"\u0623":"\u0627","\u0625":"\u0627","\u0622":"\u0627","\u0671":"\u0627","\u0629":"\u0647",
            "\u0649":"\u064a","\u06a9":"\u0643","\u06cc":"\u064a","\u0624":"\u0648","\u0626":"\u064a"}
_DROP = re.compile(r"[\u064b-\u0652\u0670\u0640\u200b-\u200f\u061c\u202a-\u202e\u2066-\u2069\ufeff]")
def norm_line(s):
    """A printed line reduced to what the words are: the Arabic spelling variants folded, diacritics and invisible
    marks gone, digits unified, punctuation and spacing dropped. Two passes of the reader that worded the same
    printed line slightly differently come out equal here, so the line can still be found on the photo."""
    t = _DROP.sub("", s or "")
    t = "".join(_AR_FOLD.get(ch, ch) for ch in t)
    t = t.translate(str.maketrans("\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669",
                                  "0123456789"))
    t = re.sub(r"[^\w]+", "", t.lower())
    return t

def line_ratio(a, b):
    """How much two readings of one printed line are the same line, 0 to 1, on the normalised words."""
    import difflib
    na, nb = norm_line(a), norm_line(b)
    if not na or not nb: return 0.0
    return difflib.SequenceMatcher(None, na, nb).ratio()

def find_box(line, items):
    """Where on the photo the reader placed this printed line. Exact first, then the same words ignoring spacing and
    punctuation, then a prefix, then the closest run of matching words. Nothing is invented: a line that only
    partly resembles several geometry lines, or that matches none of them well, is not placed."""
    t = (line or "").strip()
    if not t or not items: return None
    for it in items:
        if it[0].strip() == t: return (it[1], it[2] - it[3] / 2.0, it[4], it[3])
    target = norm_line(t)
    if not target: return None
    for it in items:
        if norm_line(it[0]) == target: return (it[1], it[2] - it[3] / 2.0, it[4], it[3])
    if len(target) >= 8:
        for it in items:
            g = norm_line(it[0])
            if g and (g.startswith(target[:8]) or target.startswith(g[:8])):
                return (it[1], it[2] - it[3] / 2.0, it[4], it[3])
    import difflib
    best = None; best_r = 0.0; second = 0.0
    for it in items:
        g = norm_line(it[0])
        if not g: continue
        r = difflib.SequenceMatcher(None, target, g).ratio()
        if r > best_r:
            second = best_r; best_r = r; best = it
        elif r > second:
            second = r
    if best is not None and best_r >= 0.75 and (best_r - second) >= 0.10:
        return (best[1], best[2] - best[3] / 2.0, best[4], best[3])
    return None

def proportional_box(i, lines, img_path):
    """Where a flagged line must be when the geometry pass gave us nothing at all: the reading is in the order the
    reader returned, so if it is laid out down the sheet this line sits at its own share of the height. Only the
    text that comes back and resembles the line is used, so a wrong band costs a reader call, never a wrong line."""
    try:
        from PIL import Image as _Im, ImageOps as _IO
        im = _IO.exif_transpose(_Im.open(img_path)); W, H = im.size
    except Exception:
        return None
    n = max(1, len(lines)); h = max(10.0, H / float(n))
    y = H * (i + 0.5) / float(n)
    return (W * 0.08, y - h / 2.0, W * 0.84, h)

def band_box(i, lines, placed, items):
    """Where a flagged line must be on the photo when its text cannot be matched: the reading is in the order the
    reader returned, so the line sits between the nearest line above it that was placed and the nearest one below.
    The band is split by how many lines lie between them, and this line takes its own slice. With a placed line on
    only one side, or none, there is no band to read and nothing is guessed."""
    if not items or not placed: return None
    above = None; below = None
    for j in range(i - 1, -1, -1):
        if j in placed: above = j; break
    for j in range(i + 1, len(lines)):
        if j in placed: below = j; break
    if above is None and below is None: return None
    if above is None or below is None:
        # one neighbour only: read outwards from it towards the edge of the sheet, no further than two lines -
        # a band wider than that would be a guess at which line is which
        n = placed[below] if above is None else placed[above]
        h = max(6.0, n[3] or 6.0)
        y = n[1] + (h * 1.2 if above is not None else -h * 1.2)
        return (n[0], y - h / 2.0, n[2] or 200.0, h)
    a = placed[above]; b = placed[below]        # each box is (x, y, w, h), y is the line's middle
    y0 = a[1]; y1 = b[1]
    if y1 <= y0: return None
    between = [j for j in range(above + 1, below) if j not in placed]
    if i not in between: return None
    k = between.index(i)
    step = (y1 - y0) / float(len(between) + 1)
    y = y0 + step * (k + 1)
    h = max(6.0, min(a[3], b[3]) if a[3] and b[3] else step * 0.9)
    w = max(a[2] or 0, b[2] or 0) or 200.0
    x = (a[0] + b[0]) / 2.0
    return (x, y - h / 2.0, w, h)

def reread_region(img_path, box, pad=8, scale=2.0):
    """Read one printed line again from its own region of the photo, enlarged. Returns the text, or "" when the region
    holds nothing the reader returns. A reader that is rate-limited or unreachable is not an empty region: that
    error goes up, so the check waits or fails in the open instead of quietly reporting a partial reading."""
    from PIL import Image, ImageOps
    x, y, w, h = box
    im = ImageOps.exif_transpose(Image.open(img_path)).convert("RGB")
    x0 = max(0, int(x - pad)); y0 = max(0, int(y - pad))
    x1 = min(im.width, int(x + w + pad)); y1 = min(im.height, int(y + h + pad))
    if x1 - x0 < 8 or y1 - y0 < 6: return ""
    crop = im.crop((x0, y0, x1, y1))
    crop = crop.resize((max(1, int(crop.width * scale)), max(1, int(crop.height * scale))), Image.LANCZOS)
    import io
    b = io.BytesIO(); crop.save(b, format="PNG"); b.seek(0)
    import hosted
    lines = hosted._azure_lines(b.read())
    return " ".join(x.strip() for x in lines if x.strip())

def _trim_neighbours(got, lines, i):
    """A crop that is a little too tall brings the printed line above or below it along. Words at the start or the
    end of the crop that are exactly a neighbouring line belong to that line, so they are taken off; nothing else is
    changed."""
    words = (got or "").split()
    for j in (i - 1, i + 1):
        if not (0 <= j < len(lines)): continue
        nw = lines[j].split()
        if not nw or len(norm_line(lines[j])) < 8: continue
        n = len(nw)
        if len(words) > n and [norm_line(w) for w in words[:n]] == [norm_line(w) for w in nw]: words = words[n:]
        elif len(words) > n and [norm_line(w) for w in words[-n:]] == [norm_line(w) for w in nw]: words = words[:-n]
    return " ".join(words)

def _swallows_neighbour(got, old, lines, i):
    ng, no = norm_line(got), norm_line(old)
    for j in (i - 1, i + 1):
        if 0 <= j < len(lines):
            nn = norm_line(lines[j])
            if len(nn) >= 8 and nn in ng and nn not in no: return True
    return False

def match_line(items, text):
    """Which printed line a row's text is, among the reader's line boxes: the line that carries it, chosen by
    overlap. A short value that merely sits inside a longer line is not that line, which is how a stop page sent
    him to photograph the top of the label for a line printed two thirds of the way down. (index, item) or (None, None)."""
    t = norm_line(text or "")
    if not t or not items: return (None, None)
    best = None; best_score = 0.0
    for i, it in enumerate(items):
        try: lt = norm_line(it[0] or "")
        except Exception: continue
        if not lt: continue
        if lt == t: score = 2.0
        elif len(t) >= 12 and (t in lt or lt in t): score = 1.0 + min(len(t), len(lt)) / float(max(len(t), len(lt)))
        elif len(t) >= 12 and len(lt) >= 12 and lt[:12] == t[:12]: score = 1.0
        else: continue
        if score > best_score: best, best_score = i, score
    return (best, items[best]) if best is not None else (None, None)


def where_text(box, size, i, n):
    """Where a line sits on the sheet, in words a person can use to find it and photograph it."""
    try:
        frac = (box[1] + box[3] / 2.0) / float(size[1]) if (box and size and size[1]) else (i + 0.5) / float(max(1, n))
    except Exception:
        frac = (i + 0.5) / float(max(1, n))
    pct = int(round(max(0.0, min(1.0, frac)) * 100))
    part = "أعلى" if pct < 34 else ("وسط" if pct < 67 else "أسفل")
    return "%s الصورة، حوالي %d%% من فوق" % (part, pct)

def _test_items(*a, **k):
    """Only a test replaces this. Production has no second geometry call: the boxes come from the reading."""
    return None

def items_from_first_read(lab, img_path):
    """The line boxes of the reader call that produced lab's text, scaled onto img_path. None when that call was not
    a plain resize of this photo (a turned or enhanced copy), because the boxes would not lie on its pixels."""
    its = (lab or {}).get("_items"); fr = (lab or {}).get("_frame_wh")
    if not its or not fr or (lab or {}).get("_frame") != "plain": return None
    try:
        from PIL import Image, ImageOps
        W, H = ImageOps.exif_transpose(Image.open(img_path)).size
        sx = W / float(fr[0]); sy = H / float(fr[1])
        return [(it[0], it[1] * sx, it[2] * sy, max(1.0, it[3] * sy), max(1.0, it[4] * sx)) for it in its]
    except Exception:
        return None


# ---------- does an unresolved line belong to a row that is being compared? ----------
def _row_words(spec, lab):
    """Every word the approved sheet or the read fields actually say. A line that shares a word with any of this
    is a row's own line, however badly the reader mangled it."""
    out = []
    for f in (spec or {}).get("fields") or []:
        try: parts = list(f)[1:]
        except TypeError: parts = [f]
        for part in parts:
            if isinstance(part, str) and part.strip(): out.append(part)
    for k in ("fields", "ingredients"):
        v = (lab or {}).get(k)
        if isinstance(v, dict):
            for val in v.values():
                if isinstance(val, str) and val.strip(): out.append(val)
        elif isinstance(v, (list, tuple)):
            for val in v:
                if isinstance(val, str) and val.strip(): out.append(val)
    return out

def _wordset(text):
    out = set()
    for w in re.split(r"[^0-9A-Za-z\u0621-\u064A]+", str(text or "")):
        n = norm_line(w)
        if len(n) >= 3: out.add(n)
    return out

def line_belongs_to_row(line, box, row_words, row_boxes, line_h):
    """True when this unresolved line is a row's own line: its words overlap what the sheet says, or it sits in the
    band of a line that does map to a row. Footer noise that names nothing and sits on no row's band is not a row's
    line, and must not withhold the comparison."""
    w = _wordset(line)
    if w:
        for t in row_words:
            tw = _wordset(t)
            if not tw: continue
            if w & tw: return True
            for a in w:
                for b in tw:
                    if len(a) >= 4 and (a in b or b in a): return True
    if box and row_boxes:
        cy = (float(box[1]) + float(box[3])) / 2.0
        h = float(line_h or 0) or max(8.0, float(box[3] - box[1]) or 8.0)
        for rb in row_boxes:
            try: top, bot = float(rb[1]), float(rb[3])
            except Exception: continue
            if (top - 1.5 * h) <= cy <= (bot + 1.5 * h): return True
    return False

def split_unresolved(lab, spec):
    """The unresolved lines, split into those that hold a row (the report must stop for them) and those that hold
    nothing (footer and artwork noise: listed, never a reason to stop)."""
    sv = (lab or {}).get("supervised") or {}
    unres = [u for u in (sv.get("unresolved_detail") or []) if u]
    if not unres: return [], []
    row_words = _row_words(spec, lab)
    row_boxes = []
    pairs = [p for p in (sv.get("pairs") or []) if p]
    for p in pairs:
        if not p.get("box"): continue
        if p.get("result") in ("same", "repaired"):
            row_boxes.append(p["box"])
    boxes = sv.get("line_boxes") or []
    # the band of every line that plainly belongs to a row: its words match what the sheet says, so its place on
    # the photo is where that row sits
    try:
        _texts = [t for t in str((lab or {}).get("text") or "").splitlines() if t.strip()]
    except Exception:
        _texts = []
    for _i, _t in enumerate(_texts):
        if _i >= len(boxes) or not boxes[_i]: continue
        if _wordset(_t) and line_belongs_to_row(_t, boxes[_i], row_words, [], 0):
            row_boxes.append(boxes[_i])
    heights = [float(b[3]) - float(b[1]) for b in boxes if b and len(b) == 4]
    heights = sorted(h for h in heights if h > 0)
    line_h = heights[len(heights) // 2] if heights else 0.0
    blocking, noise = [], []
    for u in unres:
        box = u.get("box")
        if line_belongs_to_row(u.get("line") or "", box, row_words, row_boxes, line_h):
            blocking.append(u)
        else:
            noise.append(u)
    return blocking, noise

def supervise_label(img_path, lab, spec, max_per_line=2):
    """Run the text check over a label reading.

    The model only says WHICH printed lines it cannot believe. This function never accepts its opinion as a result:
    a flagged line is read again from its own region of the photo, enlarged, and
      - the same text back  -> the reader's text stands (the model is overruled, nothing is held);
      - a better reading    -> that reading replaces the line, if it is this line and no neighbour;
      - anything else       -> the line is UNRESOLVED: lab["supervised"]["unresolved_detail"] names it and where it
                               sits, and the caller stops before any comparison and asks for a better photo.
    A reader that is rate-limited or unreachable raises, it is never counted as an unreadable line."""
    import hosted
    try:
        text = (lab or {}).get("text") or ""
        lines = [l for l in text.splitlines() if l.strip()]
    except Exception:
        return lab
    if not lines: return lab
    try:
        keep = [i for i, l in enumerate(lines) if not hosted.is_artwork_junk(l)]
    except Exception:
        keep = list(range(len(lines)))
    bad0 = supervise_lines([lines[i] for i in keep])
    bad = {keep[i]: w for i, w in bad0.items() if i < len(keep)}
    if len(bad) > 6:                      # a model that flags everything is not telling us anything
        bad = {}
    if not bad:
        lab["supervised"] = {"lines": len(lines), "flagged": 0, "reread_tried": 0, "reread_same": 0, "repaired": 0,
                             "unresolved": [], "unresolved_detail": []}
        return lab
    # the boxes come from the very call that read the lines; only a lab without them pays for a second geometry call
    # The boxes come from the call that produced the text. There is no second geometry call: it read different
    # pixels, and when it came back empty every flagged line lost its crop and the rows went unconfirmed. A lab
    # without boxes falls back to the line's share of the sheet, and says so.
    items = items_from_first_read(lab, img_path); geometry_source = "first read"
    if not items:
        try:
            items = _test_items() or []
        except (hosted.RateWait, hosted.Busy):
            raise
        except Exception:
            items = []
        geometry_source = "no boxes in the reading" if not items else geometry_source
    try:
        from PIL import Image as _Im, ImageOps as _IO
        size = _IO.exif_transpose(_Im.open(img_path)).size
    except Exception:
        size = None
    new_lines = list(lines); repaired = same = tried = 0
    unresolved = []; dropped_lines = []; pairs = {}
    try:
        min_h = float(_gate_cfg().get("min_line_h") or 9.0)
    except Exception:
        min_h = 9.0
    placed = {}
    line_boxes = []
    for j, l in enumerate(lines):
        if j in bad:
            line_boxes.append(None); continue
        b = find_box(l, items)
        if b: placed[j] = b
        line_boxes.append([int(b[0]), int(b[1]), int(b[2]), int(b[3])] if b else None)
    for i, why in sorted(bad.items()):
        old = lines[i]
        box = find_box(old, items) or band_box(i, lines, placed, items)
        pair = {"line": old, "why": why, "box": ([int(box[0]), int(box[1]), int(box[2]), int(box[3])] if box else None),
                "reread": "", "result": ""}
        pairs[i] = pair
        def _unres(reason):
            pair["result"] = "unresolved:" + reason
            unresolved.append({"line": old, "why": why, "reason": reason,
                               "box": ([int(box[0]), int(box[1]), int(box[2]), int(box[3])] if box else None),
                               "where": where_text(box, size, i, len(lines))})
        if box is None:
            _unres("no_box"); continue
        if box[3] < min_h:
            # print too small for the photo gate to accept anywhere: ink from the artwork, decided on the reader's
            # own box height, never on the model's say-so
            new_lines[i] = ""; dropped_lines.append(old); pair["result"] = "dropped:too_small"; continue
        tried += 1
        got = ""; err = ""
        for _ in range(max(1, int(max_per_line))):
            try:
                got = reread_region(img_path, box)
            except (hosted.RateWait, hosted.Busy):
                raise
            except Exception as e:
                err = "%s: %s" % (type(e).__name__, str(e)[:60]); got = ""
            if got and got.strip(): break
        got = _trim_neighbours((got or "").strip(), lines, i)
        pair["reread"] = got or err
        if not got:
            _unres("reread_error" if err else "reread_empty"); continue
        if got == old.strip():
            same += 1; pair["result"] = "same"             # read twice, read alike: the reader's text stands
            continue
        if line_ratio(got, old) < 0.5 or _swallows_neighbour(got, old, lines, i):
            _unres("crop_mismatch"); continue              # the crop landed beside the line, or on two lines
        new_lines[i] = got; repaired += 1; pair["result"] = "repaired"
    if repaired or dropped_lines:
        kept = [l for l in new_lines if l.strip()]
        lab["text"] = "\n".join(kept)
        try:
            remapped = hosted._map_azure(kept, spec)
            for k in ("fields", "ingredients"):
                if remapped.get(k): lab[k] = remapped[k]
            if repaired:
                lab["reader"] = (lab.get("reader") or "") + " · supervisor: %d repaired" % repaired
        except Exception:
            pass
    lab["supervised"] = {"lines": len(lines), "flagged": len(bad), "reread_tried": tried, "reread_same": same,
                         "repaired": repaired, "dropped": len(dropped_lines), "dropped_lines": dropped_lines,
                         "unresolved": [u["line"] for u in unresolved], "unresolved_detail": unresolved,
                         "geometry": len(items or []), "geometry_source": geometry_source,
                         "geometry_sample": [str((it or [""])[0])[:24] for it in (items or [])[:3]],
                         "line_boxes": line_boxes,
                         "pairs": [pairs[i] for i in sorted(pairs)]}
    return lab
