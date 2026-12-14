"""Reading any picture as data, whatever fields it carries."""
import json, re
from PIL import Image, ImageOps
from sticker import _norm, _date, _num, _items, _ask, _crop, _full_box, ean13_ok, _cache_key

# ---------- reading any picture as data, whatever fields it carries ----------
# The sticker above has a known layout. This does not: it asks for every labelled item the
# document prints, under the document's own names, and keeps a field only when two differently
# processed reads of the same photo agree on the name and the value.

P_FIELDS = """You read one photo from a factory quality check and return the data it carries as named fields.
Transcribe EVERY labelled data item printed on it, whatever it is, using the name the document itself prints for it and the value printed next to it. That includes, when they are there: product name, net weight, gross weight, price per kilo, total, batch or lot number, machine code, shift, operator, production date, expiry date or best before, barcode, tax registration number, address, origin, storage instructions, and anything else you see.
Give each free-text line its own item too, under the name printed for it (for example المكونات or Ingredients), with the whole printed line as its value.
A printed line that has no "label: value" split (for example "72 pieces", "Fabrique en Egypte", "Al-Abd Company for Investment") still has a value: put the WHOLE printed line in value, and put in name the field it is (pieces, origin, manufacturer, storage, and so on). Never return a line you can read with a null value, and never split one printed line into a name and a separate one-word item.
The photo may be printed in ANY language and ANY script (Arabic, Latin, Greek, Cyrillic, Hebrew, Chinese, Japanese, Korean, Thai, Devanagari and so on). Read it in the language and script it is printed in and copy the characters as printed: never translate a field name or a value into another language, never transliterate it into Latin letters, and never answer in a different script than the photo uses. Digits as printed.
A label usually carries six to ten printed data lines. List every one of them, including the lines at the very bottom (pieces or quantity, manufacturer name and address, tax or registration numbers, legal wording). Do not stop after the first few lines and do not merge two printed lines into one item.
Rules: copy exactly what is printed, digits as printed. Never invent a field. Never fill in a value the photo does not show. Never merge two different printed values into one item. If a value is not clearly readable, set it to null.
For every item also give:
- "canon": one code from this fixed list that says what the item is, in English, so the same field can be recognised on a sheet written in another language: product_name, brand, net_weight, gross_weight, weight, price_per_kg, total, pieces, ingredients, allergens, storage, manufacturer, origin, production_date, expiry_date, barcode, tax_number, address, instructions, nutrition, standard, notes, other. Use "other" when nothing fits, and never invent a code outside the list.
- "value_en": the value written in English, translated faithfully (ingredient names, place names, storage wording included). ALWAYS give this: a translation is expected here, it is not a guess about what the label says. If the value is a number, a code or a name that does not translate, repeat it unchanged.
Return ONLY JSON: {"fields": [{"name": str, "value": str|null, "canon": str, "value_en": str|null}]}"""


def _nname(s):
    """A field name reduced to what makes two names the same name, in any script."""
    t = _norm(s)
    return re.sub(r"[^\w]+", " ", t).strip()


def _items_of(v):
    return _items(v)


def g_merge(a, b):
    """One row per field the two reads agree on. A name one read did not produce, or two values that
    differ, is unread: never the more plausible of the two."""
    def norm_list(d):
        """One entry per field name. A printed line the reader split into several items under the same
        name (two lines of ingredients, two lines of instructions) is one field, joined in printed order."""
        out, pos = [], {}
        for it in (d.get("fields") or []):
            if not isinstance(it, dict): continue
            n = str(it.get("name") or "").strip()
            v = it.get("value")
            v = "" if v is None else str(v).strip()
            cn = str(it.get("canon") or "").strip().lower()
            ge = it.get("value_en")
            ge = "" if ge is None else str(ge).strip()
            if not n: continue
            if not v and (len(n.split()) >= 2 or any(ch.isdigit() for ch in n)):
                v = n          # a printed line with no key/value split is its own value
            k = _nname(n)
            if k in pos and v:
                i = pos[k]
                if not out[i][1]: out[i] = (out[i][0], v, out[i][2], out[i][3])
                elif _norm(v) not in _norm(out[i][1]): out[i] = (out[i][0], out[i][1] + " | " + v, out[i][2], out[i][3])
                if cn and (not out[i][2] or out[i][2] == "other"): out[i] = (out[i][0], out[i][1], cn, out[i][3])
                if ge and not out[i][3]: out[i] = (out[i][0], out[i][1], out[i][2], ge)
            elif k in pos:
                continue
            else:
                pos[k] = len(out); out.append((n, v, cn, ge))
        return out
    A, B = norm_list(a), norm_list(b)
    rows, used = [], set()
    for i, (n, v, cn, ge) in enumerate(A):
        k = _nname(n)
        if not k: continue
        match = None
        from checker import _ckey
        ck = _ckey(n)
        for j, (n2, v2, cn2, ge2) in enumerate(B):
            if j in used: continue
            k2 = _nname(n2)
            if k2 == k or (len(k) > 3 and (k in k2 or k2 in k)) or (ck and _ckey(n2) == ck):
                match = j; break
        if match is None and v:
            for j, (n2, v2, cn2, ge2) in enumerate(B):
                if j in used or not v2: continue
                if _norm(v2) == _norm(v) and len(_norm(v)) > 2:
                    match = j; break
        if match is None:
            if not v: continue
            rows.append({"name": n, "value": "", "canon": cn, "gloss": ge, "status": "unclear", "note": "ظهر في قراءة واحدة بس"})
            continue
        used.add(match)
        n2, v2, cn2, ge2 = B[match]
        canon = cn if (cn and cn != "other") else cn2
        gloss = ge or ge2
        if not v or not v2:
            rows.append({"name": n, "value": "", "canon": canon, "gloss": gloss, "status": "unclear",
                         "note": ("قراءة واحدة فقط: " + (v or v2)) if (v or v2) else ""})
        elif _norm(v) == _norm(v2) or (v.translate(_DIG) == v2.translate(_DIG)):
            rows.append({"name": n, "value": v, "canon": canon, "gloss": gloss, "status": "ok", "note": ""})
        elif _date(v) and _date(v2) and _date(v) == _date(v2):
            rows.append({"name": n, "value": v, "canon": canon, "gloss": gloss, "status": "ok", "note": ""})
        elif _num(v) is not None and _num(v2) is not None and abs(_num(v) - _num(v2)) < 1e-9:
            rows.append({"name": n, "value": v, "canon": canon, "gloss": gloss, "status": "ok", "note": ""})
        else:
            rows.append({"name": n, "value": "", "canon": canon, "gloss": gloss, "status": "unclear",
                         "note": "القراءتين مختلفتين: %s / %s" % (v, v2)})
    for j, (n, v, cn, ge) in enumerate(B):
        if j in used or not v: continue
        rows.append({"name": n, "value": "", "canon": cn, "gloss": ge, "status": "unclear", "note": "ظهر في قراءة واحدة بس"})
    return rows


_DIG = str.maketrans("\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669", "0123456789")



P_MEANING = """You compare pairs of lines taken from two documents written in different languages: A is from the approved reference, B is from the printed label.
For every pair decide whether the two lines say the same thing, and give the English of each.
Rules: same is true only when the meaning is the same fact, the same instruction, the same list or the same value; when the English of A and the English of B are the same words, same is true. Language, word order and punctuation do not matter. same is false when one side carries something the other does not (an extra qualifier, an extra ingredient, a different number or date).
Never guess what a line says: translate it as printed.
Return ONLY JSON: {"pairs": [{"same": true or false, "en_a": str, "en_b": str}]}"""


def same_meaning_batch(pairs):
    """One text-only call that says, for each cross-language pair, whether the two lines mean the same.
    Returns a list of (same: bool, en_a, en_b) in the same order; on any failure returns []."""
    if not pairs: return []
    import hosted, os
    body_lines = []
    for i, (a, b) in enumerate(pairs):
        body_lines.append("%d. A: %s\n   B: %s" % (i + 1, str(a)[:400], str(b)[:400]))
    prompt = P_MEANING + "\n\n" + "\n".join(body_lines)
    for prov in hosted.providers():
        url, keyenv, modelenv, default = hosted.PROVIDERS[prov]
        body = {"model": os.environ.get(modelenv, default), "temperature": 0,
                "max_tokens": 120 * len(pairs) + 200,
                "messages": [{"role": "user", "content": [{"type": "text", "text": prompt}]}]}
        if prov == "groq": body["reasoning_effort"] = "none"
        try:
            r = hosted._post(url, os.environ.get(keyenv), body, prov)
            txt = r["choices"][0]["message"]["content"]
            m = re.search(r"\{.*\}", txt, re.S)
            if not m: continue
            d = json.loads(m.group(0))
            out = []
            for it in (d.get("pairs") or []):
                out.append((bool(it.get("same")), str(it.get("en_a") or ""), str(it.get("en_b") or "")))
            if len(out) == len(pairs): return out
        except Exception:
            continue
    return []

def g_read(path, closeup=None):
    """Any picture, read twice, plus one more read of the printed block."""
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    box = _full_box(im)
    a = _ask(_crop(im, box, 1500, "plain"), P_FIELDS, 1400)
    b = _ask(_crop(im, box, 1900, "sharp"), P_FIELDS, 1400)
    rows = g_merge(a, b)
    # A label that comes back with only a few lines was read only in part: the bottom of the sticker (pieces,
    # manufacturer, legal line) is the part usually dropped. Read the lower half once more and add what it found.
    if len([r for r in rows if r["status"] == "ok"]) < 5:
        try:
            x0, y0, x1, y1 = box
            low = (x0, y0 + int((y1 - y0) * 0.45), x1, y1)
            c = _ask(_crop(im, low, 1800, "sharp"), P_FIELDS, 1400)
            extra = g_merge(b, c)
            known = set(_nname(r["name"]) for r in rows)
            for r in extra:
                if r["status"] == "ok" and _nname(r["name"]) not in known:
                    rows.append(r); known.add(_nname(r["name"]))
        except Exception:
            pass
    if closeup:
        try:
            ci = ImageOps.exif_transpose(Image.open(closeup)).convert("RGB")
            c = _ask(ci, P_FIELDS, 1400)
            extra = g_merge(a, c)
            known = set(_nname(r["name"]) for r in rows)
            for r in extra:
                if r["status"] == "ok" and _nname(r["name"]) not in known:
                    rows.append(r)
        except Exception:
            pass
    return judge_g(rows)


def judge_g(rows):
    """The rows, plus the checks that can honestly be run on the numbers this document carries."""
    checks = []
    def add(ar, en, state, detail):
        checks.append({"ar": ar, "en": en, "state": state, "detail": detail})
    def find(*keys):
        for r in rows:
            if r["status"] != "ok" or not r["value"]: continue
            n = _norm(r["name"])
            if any(k in n for k in keys): return r["value"]
        return None
    p = find("سعر الكيلو", "سعر/كيلو", "price per kg", "price/kg", "price per kilo")
    t = find("الإجمالي", "اجمالي", "total", "amount")
    w = find("الوزن", "وزن", "weight")
    if p and t and w and _num(p) is not None and _num(t) is not None and _num(w) is not None:
        calc = _num(p) * _num(w)
        if abs(calc - _num(t)) <= 0.02:
            add("سعر الكيلو × الوزن = الإجمالي", "price/kg x weight = total", "pass", "%s × %s = %.2f" % (p, w, calc))
        else:
            add("سعر الكيلو × الوزن = الإجمالي", "price/kg x weight = total", "bad",
                "%s × %s = %.2f والمطبوع %s (فرق %.2f)" % (p, w, calc, t, calc - _num(t)))
    d1 = find("تاريخ الإنتاج", "الانتاج", "production date", "mfg", "dom")
    d2 = find("تاريخ الانتهاء", "الانتهاء", "expiry", "expiration", "best before")
    if d1 and d2 and _date(d1) and _date(d2):
        if _date(d2) > _date(d1):
            add("الانتهاء بعد الإنتاج", "expiry after production", "pass",
                "%s ← %s (%d يوم)" % (_date(d1).isoformat(), _date(d2).isoformat(), (_date(d2) - _date(d1)).days))
        else:
            add("الانتهاء بعد الإنتاج", "expiry after production", "bad",
                "الانتهاء %s قبل أو نفس الإنتاج %s" % (d2, d1))
    bc = find("باركود", "barcode", "ean", "gtin")
    if bc:
        d = re.sub(r"\D", "", bc)
        if len(d) == 13:
            if ean13_ok(d):
                add("رقم الباركود (EAN-13)", "barcode check digit (EAN-13)", "pass", d)
            else:
                add("رقم الباركود (EAN-13)", "barcode check digit (EAN-13)", "bad",
                    "%s — خانة التحقق مش مطابقة، يعني فيه رقم مقروء غلط" % d)
    return {"rows": rows, "checks": checks, "kind": "generic"}


def g_side_cached(path, closeup=None):
    """The same photo is not sent to the reader twice."""
    try:
        import storage
        raw = storage.get(_cache_key(path).replace("stk2/", "gen4/"))
        if raw:
            return json.loads(raw.decode("utf-8")).get("data")
    except Exception:
        pass
    d = g_read(path, closeup)
    try:
        import storage
        storage.put(_cache_key(path).replace("stk2/", "gen4/"), json.dumps({"data": d}, ensure_ascii=False).encode("utf-8"), "application/json")
    except Exception:
        pass
    return d


def g_spec_of(data):
    """The picture as the reference side: one row per field it carries, under its own name."""
    rows, unclear = [], set()
    for r in data.get("rows") or []:
        v = r.get("value") or ""
        if r["status"] == "ok" and v:
            ar = bool(re.search(r"[\u0600-\u06FF]", v))
            rows.append({"field": r["name"], "en": ("" if ar else v), "ar": (v if ar else ""), "conf": 1.0,
                         "canon": r.get("canon") or "", "gloss": r.get("gloss") or ""})
        else:
            rows.append({"field": r["name"], "en": "?", "ar": "", "conf": 0.3,
                         "canon": r.get("canon") or "", "gloss": r.get("gloss") or ""})
            unclear.add(r["name"])
    return rows, unclear


def g_lab_of(data):
    """The picture as the label side: the same names, so each line meets its counterpart."""
    fields, canon, gloss = {}, {}, {}
    for r in data.get("rows") or []:
        v = (r.get("value") or "") if r["status"] == "ok" else "?"
        fields[r["name"]] = {"en": (v, 1.0 if r["status"] == "ok" else 0.2),
                             "ar": (v, 1.0 if r["status"] == "ok" else 0.2)}
        canon[r["name"]] = r.get("canon") or ""
        gloss[r["name"]] = r.get("gloss") or ""
    return {"fields": fields, "ingredients": {"en": [], "ar": []}, "canon": canon, "gloss": gloss,
            "reader": "generic field reader, two agreeing reads"}


def g_ok_count(data):
    return sum(1 for r in (data or {}).get("rows") or [] if r["status"] == "ok")
# ---------- comparing two pictures that were read as data ----------
_PURE_NUM = re.compile(r"^[\d\u0660-\u0669.,\s%]+\s*[^\d\s]{0,6}$")


def _kind(name, sv, lv):
    n = _norm(name)
    if "باركود" in n or "barcode" in n or "ean" in n or "gtin" in n: return "barcode"
    if sv and lv and _date(sv) and _date(lv): return "date"
    if sv and lv and _PURE_NUM.match(sv) and _PURE_NUM.match(lv): return "num"
    if len(sv or "") >= 30 or len(lv or "") >= 30: return "text"
    return "code"



# A saved reference kept before the reader gave every row a code has only printed names. Map the names a
# label actually prints, in every language the app reads, onto the same codes the reader now returns.
_NAME_CANON = {
    "product_name": ("product name", "name", "اسم الصنف", "الاسم", "اسم المنتج", "nom du produit", "produit",
                     "produktname", "nombre del producto", "nome del prodotto"),
    "brand": ("brand", "العلامة التجارية", "الماركة", "marque", "marke", "marca"),
    "net_weight": ("net weight", "net content", "الوزن الصافي", "وزن صافي", "poids net", "nettogewicht",
                   "peso neto", "peso netto"),
    "gross_weight": ("gross weight", "الوزن الإجمالي", "poids brut", "bruttogewicht", "peso bruto"),
    "weight": ("weight", "الوزن", "poids", "gewicht", "peso"),
    "pieces": ("pieces", "piece count", "عدد القطع", "قطع", "pièces", "stück", "piezas", "pezzi"),
    "ingredients": ("ingredients", "المكونات", "المكوّنات", "ingrédients", "zutaten", "ingredientes", "ingredienti"),
    "allergens": ("allergens", "مسببات الحساسية", "الحساسية", "allergènes", "allergene", "alérgenos", "allergeni"),
    "storage": ("storage", "storage information", "storage conditions", "information de stockage",
                "conditions de conservation", "ظروف التخزين", "التخزين", "lagerung", "almacenamiento",
                "conservazione"),
    "manufacturer": ("manufacturer", "producer", "produced by", "المصنع", "الشركة المصنعة", "الصانع",
                     "fabricant", "hergestellt von", "fabricante", "produttore"),
    "origin": ("origin", "country of origin", "made in", "بلد المنشأ", "بلد المنشا", "صنع في",
               "origine", "fabriqué en", "herkunft", "origen", "origine"),
    "production_date": ("production date", "manufacturing date", "تاريخ الإنتاج", "تاريخ الانتاج",
                        "date de production", "herstellungsdatum", "fecha de producción"),
    "expiry_date": ("expiry date", "best before", "expiration date", "تاريخ الانتهاء", "تاريخ الصلاحية",
                    "date d'expiration", "mindesthaltbar", "fecha de caducidad", "scadenza"),
    "validity": ("validity", "shelf life", "valid for", "valable", "gültig", "válido", "valido",
                 "مدة الصلاحية", "الصلاحية", "validité", "haltbarkeit", "validez", "validità"),
    "barcode": ("barcode", "باركود", "الباركود", "code barre", "code-barres", "strichcode", "código de barras"),
    "tax_number": ("tax number", "الرقم الضريبي", "numéro fiscal", "steuernummer"),
    "address": ("address", "العنوان", "adresse", "anschrift", "dirección", "indirizzo"),
    "instructions": ("instructions", "usage", "طريقة الاستخدام", "الاستخدام", "mode d'emploi",
                     "gebrauchsanweisung", "instrucciones", "istruzioni"),
    "nutrition": ("nutrition", "nutrition facts", "القيم الغذائية", "nutrition facts", "nährwerte",
                  "información nutricional"),
    "standard": ("standard", "المواصفة", "norme", "standard"),
    "price_per_kg": ("price per kg", "سعر الكيلو", "prix au kilo"),
    "total": ("total", "الإجمالي", "total"),
}


def name_canon(field):
    """The code for a field printed under a name, when the reader did not give one."""
    import langkit as _lk
    n = _lk.norm(str(field or ""))
    if not n: return ""
    n2 = " ".join(n.replace(":", " ").split())
    for code, names in _NAME_CANON.items():
        for nm in names:
            m = _lk.norm(nm)
            if n2 == m or n2.startswith(m + " ") or m.startswith(n2 + " "):
                return code
    return ""


def g_fold(rows, spec, lab, sides, L="ar"):
    """The rows for a check where a side was read as data.

    The general comparison cannot decide a barcode (two different digits can look alike), a date or a
    number on its own, and it compares a whole free-text line as one value. So here:
      - a barcode is compared digit for digit;
      - a date is compared as a date;
      - two numbers are compared as numbers;
      - a long printed line is compared item by item, and only when both sides were read in full.
    A field that only one upload carries is reported as missing on the other, under the name it prints."""
    from checker import _fkey, _ckey

    def same(a, b):
        ka, kb = _fkey(a), _fkey(b)
        if not ka or not kb: return False
        if ka == kb or ka in kb or kb in ka: return True
        ca, cb = _ckey(a), _ckey(b)
        return bool(ca and ca == cb)

    out = []
    for r in list(rows):
        r = dict(r)
        sv, lv = str(r.get("spec") or ""), str(r.get("label") or "")
        if r.get("status") in ("Match", "Different") and sv and lv and lv != "?":
            k = _kind(r.get("field") or "", sv, lv)
            if k == "barcode":
                ds, dl = re.sub(r"\D", "", sv), re.sub(r"\D", "", lv)
                if ds and dl:
                    if ds == dl: r.update(status="Match", note="", fix="")
                    else: r.update(status="Different", note="the barcode differs: %s / %s" % (ds, dl), fix="Label should read: " + ds)
            elif k == "date":
                d1, d2 = _date(sv), _date(lv)
                if d1 and d2:
                    if d1 == d2: r.update(status="Match", note="", fix="")
                    else: r.update(status="Different", note="the date differs (the reference: %s, the label: %s)" % (d1.isoformat(), d2.isoformat()), fix="Label should read: " + d1.isoformat())
            elif k == "num":
                n1, n2 = _num(sv), _num(lv)
                if n1 is not None and n2 is not None:
                    if abs(n1 - n2) < 1e-9: r.update(status="Match", note="", fix="")
                    else: r.update(status="Different", note="the number differs (%s vs %s)" % (sv, lv), fix="Label should read: " + sv)
        if str(r.get("note") or "").startswith("English and Arabic origin lines disagree") and r.get("status") == "Match":
            r.update(note="")
        if "the number differs" in str(r.get("note") or "") and r.get("status") == "Different" \
                and not (_PURE_NUM.match(sv or "") and _PURE_NUM.match(lv or "")):
            sw = [x for x in _norm(sv).split() if x not in _norm(lv).split()]
            lw = [x for x in _norm(lv).split() if x not in _norm(sv).split()]
            if sw or lw:
                r.update(note="a word is added or missing: " + " ".join((sw + lw)[:8]))
        out.append(r)

    # A long printed line (ingredients, instructions): item by item, only when both sides were read in full.
    def side_ok(d):
        return bool(d) and all(r["status"] == "ok" for r in (d.get("rows") or []))
    for r in out:
        if r.get("status") not in ("Match", "Different"): continue
        sv, lv = str(r.get("spec") or ""), str(r.get("label") or "")
        if len(sv) < 30 and len(lv) < 30: continue
        if not (side_ok(sides.get("spec")) and side_ok(sides.get("label"))): continue
        si, li = _items(sv), _items(lv)
        if not si or not li: continue
        miss = [x for x in si if x not in li]
        extra = [x for x in li if x not in si]
        note = ""
        if miss: note += "words in the reference that are not on the label: " + "، ".join(miss[:12])
        if extra: note += (" | " if note else "") + "words on the label that are not in the reference: " + "، ".join(extra[:12])
        r.update(status=("Different" if note else "Match"), note=note, fix="")

    # ---- a reference in one language, a label in another ----
    # The two sides never share a field name, so a name can never pair them. The reader gives each field a
    # code from one fixed list and an English gloss of its value; a row pairs by code, and the two values are
    # compared by meaning. That comparison is reported as "review" unless the wording is also identical: a
    # gloss is a translation, and a translation is evidence, not proof.
    # a reference saved before the reader gave codes carries only printed names: read the code off the name
    spec_canon = {k: (v if v and v != "other" else name_canon(k))
                  for k, v in (spec.get("canon") or {}).items()}
    spec_canon = {k: v for k, v in spec_canon.items() if v}
    lab_canon = {k: (v if v and v != "other" else name_canon(k))
                 for k, v in ((lab or {}).get("canon") or {}).items()}
    lab_canon = {k: v for k, v in lab_canon.items() if v}
    spec_gloss = spec.get("gloss") or {}
    lab_gloss = (lab or {}).get("gloss") or {}
    lab_fields = (lab or {}).get("fields") or {}
    paired = set()
    def _labval(name):
        d = lab_fields.get(name)
        if not isinstance(d, dict): return ""
        return (d.get("en") or (None, 0))[0] or (d.get("ar") or (None, 0))[0] or ""
    _STOP = set("the a an in of made from at and or est il doit etre dans un une endroit bien produit fabricado hergestellt prodotto".split())
    def _same_meaning(a, b):
        """Two English glosses say the same thing when the shorter one's words are almost all in the longer."""
        na, nb = _norm(a), _norm(b)
        if not na or not nb: return False
        if na == nb or na in nb or nb in na: return True
        wa = set(na.split()) - _STOP
        wb = set(nb.split()) - _STOP
        if not wa or not wb: return False
        small, big = (wa, wb) if len(wa) <= len(wb) else (wb, wa)
        hit = sum(1 for w in small if w in big or any(w in x or x in w for x in big))
        need = len(small) if len(small) <= 3 else int(len(small) * 0.85) + (1 if (len(small) * 0.85) % 1 else 0)
        return hit >= max(1, need)
    def _pair(row):
        sv = str(row.get("spec") or "")
        if sv in ("", "\u2014", "?"): return False
        # a row whose two sides disagree is worth re-pairing even in one language: the value may carry a
        # batch code, a date, or the same field printed twice
        if not row.get("_relang") and row.get("status") != "Different" \
                and str(row.get("label") or "") not in ("", "\u2014", "?"):
            return False
        c = spec_canon.get(row.get("field") or "")
        if not c:
            from checker import _is_ing
            if _is_ing(row.get("field") or ""): c = "ingredients"
        if not c: return False
        import langkit as _lk
        # a field printed under the same name on both sides is a candidate too: when the two sides print the
        # same field in two languages, the name alone must not decide which language meets which
        _cands = [(nm, cn) for nm, cn in lab_canon.items() if cn == c]
        if not _cands: return False
        # a document printed in two languages carries the same field twice: the French line must meet the
        # French line, the English the English, otherwise the two languages get compared to each other
        _sv_lang = _lk.lang_of(sv)
        _cands.sort(key=lambda x: (0 if _lk.lang_of(_labval(x[0]) or "") == _sv_lang else 1,
                                   0 if _nname(row.get("field") or "") != _nname(x[0]) else 1))
        for nm, cn in _cands[:1]:
            lv = _labval(nm)
            if not lv or lv == "?": continue
            ge_s = spec_gloss.get(row.get("field") or "") or ""
            ge_l = lab_gloss.get(nm) or ""
            cur = str(row.get("label") or "")
            row["field_label"] = nm
            import langkit as _lk3
            # the row may already carry a value from its printed name; it counts as a candidate too, so a
            # field the two sides print under the same name is never re-flagged just because of a code
            _vals = [lv] + ([cur] if cur and cur not in ("\u2014", "?") else [])
            _fs = _lk3.fold(_lk3.strip_codes(sv))
            _fa = set(_norm(_lk3.strip_codes(sv)).split())
            _sub = False
            for _v in _vals:
                _fb = set(_norm(_lk3.strip_codes(_v)).split())
                if min(len(_fa), len(_fb)) >= 2 and (_fa <= _fb or _fb <= _fa): _sub = True
            if _fs in [_lk3.fold(_lk3.strip_codes(_v)) for _v in _vals] \
                    or any(_norm(sv) and sorted(_norm(sv).split()) == sorted(_norm(_v).split()) for _v in _vals) or _sub:
                _keep = cur if (cur and cur not in ("\u2014", "?") and _lk3.fold(_lk3.strip_codes(cur)) == _fs) else lv
                row.update(label=_keep, status="Match", note="", fix=""); paired.add(nm); return True
            if ge_s and ge_l and _same_meaning(ge_s, ge_l):
                row.update(label=lv, status="Match", fix="", review=True,
                           note="same meaning, worded differently: %s = %s (English: %s)" % (sv, lv, ge_s))
                paired.add(nm); return True
            if not cur or cur in ("\u2014", "?"):
                row.update(label=lv, status="Different", fix="Label should read: " + sv, review=True,
                           note="the two sides do not say the same thing: %s / %s" % (sv, lv))
                paired.add(nm); return True
            row.update(review=True,
                       note="the two sides do not say the same thing: %s / %s" % (sv, cur))
            return True
        return False
    import langkit as _lk2
    for r in out:
        if r.get("status") not in ("Missing", "Different", "Unreadable"): continue
        # a row whose two sides are in different languages was matched by its printed name, and a bilingual
        # document prints the same field twice: the French line must meet the French line. Re-pair by code
        # and language whenever the matched value is in the other language.
        _sv0, _lv0 = str(r.get("spec") or ""), str(r.get("label") or "")
        if _lv0 not in ("", "\u2014", "?") and _lk2.lang_of(_sv0) != _lk2.lang_of(_lv0):
            r["_relang"] = True
        try: _pair(r)
        except Exception: pass
    # A field the reader filed under "other" on both sides never pairs by code. Pair it by what it says:
    # the same value, or the same words, printed on the other side.
    import langkit as _lk4
    _used = set(paired)
    for r in out:
        if r.get("status") != "Missing": continue
        sv = str(r.get("spec") or "")
        if not sv or sv in ("\u2014", "?"): continue
        if spec_canon.get(r.get("field") or ""): continue
        best, besthit = None, 0
        for nm, d in ((lab or {}).get("fields") or {}).items():
            if not isinstance(d, dict) or nm in _used: continue
            lv = (d.get("en") or (None, 0))[0] or (d.get("ar") or (None, 0))[0] or ""
            if not lv or lv == "?": continue
            fa = set(_norm(_lk4.strip_codes(sv)).split())
            fb = set(_norm(_lk4.strip_codes(lv)).split())
            if not fa or not fb: continue
            hit = len(fa & fb)
            if hit >= 2 and hit >= 0.6 * min(len(fa), len(fb)) and hit > besthit:
                best, besthit = (nm, lv), hit
        if best:
            nm, lv = best
            samev = _lk4.fold(_lk4.strip_codes(sv)) == _lk4.fold(_lk4.strip_codes(lv))
            r.update(field_label=nm, label=lv, status="Match", fix="", review=(not samev),
                     note=("" if samev else "same field, worded differently: %s / %s" % (sv, lv)))
            _used.add(nm)

    # A gloss is only evidence. Rows that came out "different" across two languages get one text-only
    # check: do these two lines actually say the same thing? A row that means the same is never printed as
    # different; it is printed as a match, marked for review, with both original lines.
    _ask_rows = [r for r in out if r.get("review") and r.get("status") == "Different"
                 and str(r.get("spec") or "") and str(r.get("label") or "")]
    if _ask_rows:
        try:
            _verdicts = same_meaning_batch([(r.get("spec"), r.get("label")) for r in _ask_rows])
        except Exception:
            _verdicts = []
        for r, v in zip(_ask_rows, _verdicts or []):
            if v and (v[0] or _same_meaning(v[1] or "", v[2] or "")):
                r.update(status="Match", fix="", review=True,
                         note="same meaning, worded differently: %s = %s (English: %s / %s)" % (
                             r.get("spec"), r.get("label"), v[1] or "?", v[2] or "?"))

    names = [f for f, _, _ in (spec.get("fields") or [])]
    seen = set()
    for name, v in ((lab or {}).get("fields") or {}).items():
        if not isinstance(v, dict): continue
        val = (v.get("ar") or (None, 0))[0] or (v.get("en") or (None, 0))[0] or ""
        if not val or val == "?" or name in seen: continue
        if any(same(name, f) for f in names): continue
        if any(same(name, r.get("field") or "") for r in out): continue
        if name in paired: continue
        seen.add(name)
        # a printed ingredient line: the reference side kept it as the ingredient list, so the label's own
        # line is its counterpart - compare the two lines, never report the line as only on the label
        sv0 = ""
        if str(name).lower().startswith("ingredient") or _norm(name).startswith("\u0627\u0644\u0645\u0643\u0648\u0646"):
            sv0 = "\u060c ".join((i.get("en") or i.get("ar") or "").strip() for i in (spec.get("ingredients") or []) if (i.get("en") or i.get("ar") or "").strip())
        if sv0:
            out.append(dict(field=name, lang=("ar" if re.search(r"[\u0600-\u06FF]", val) else "en"),
                            spec=sv0, label=val, status=("Match" if _norm(sv0) == _norm(val) else "Different"),
                            note="", fix="", guess=False, conf=1.0))
            continue
        out.append(dict(field=name, lang=("ar" if re.search(r"[\u0600-\u06FF]", val) else "en"),
                        spec="\u2014", label=val, status="Missing",
                        note="only on the label: the reference upload has no such field",
                        fix="", guess=False, conf=1.0))
    # the language chip in the report: the script the row is actually printed in, not the slot it sat in
    import langkit
    for r in out:
        v = str(r.get("label") or "")
        if v in ("", "\u2014", "?"): v = str(r.get("spec") or "")
        if v and v not in ("\u2014", "?"):
            c = langkit.script_of(v)
            if c and c != "other": r["lang"] = c
    return out

"""Reading any picture as data, whatever fields it carries."""
import json, re
from PIL import Image, ImageOps
from sticker import _norm, _date, _num, _items, _ask, _crop, _full_box, ean13_ok, _cache_key

# ---------- reading any picture as data, whatever fields it carries ----------
# The sticker above has a known layout. This does not: it asks for every labelled item the
# document prints, under the document's own names, and keeps a field only when two differently
# processed reads of the same photo agree on the name and the value.

P_FIELDS = """You read one photo from a factory quality check and return the data it carries as named fields.
Transcribe EVERY labelled data item printed on it, whatever it is, using the name the document itself prints for it and the value printed next to it. That includes, when they are there: product name, net weight, gross weight, price per kilo, total, batch or lot number, machine code, shift, operator, production date, expiry date or best before, barcode, tax registration number, address, origin, storage instructions, and anything else you see.
Give each free-text line its own item too, under the name printed for it (for example المكونات or Ingredients), with the whole printed line as its value.
The photo may be printed in ANY language and ANY script (Arabic, Latin, Greek, Cyrillic, Hebrew, Chinese, Japanese, Korean, Thai, Devanagari and so on). Read it in the language and script it is printed in and copy the characters as printed: never translate a field name or a value into another language, never transliterate it into Latin letters, and never answer in a different script than the photo uses. Digits as printed.
Rules: copy exactly what is printed, digits as printed. Never invent a field. Never fill in a value the photo does not show. Never merge two different printed values into one item. If a value is not clearly readable, set it to null.
For every item also give:
- "canon": one code from this fixed list that says what the item is, in English, so the same field can be recognised on a sheet written in another language: product_name, brand, net_weight, gross_weight, weight, price_per_kg, total, pieces, ingredients, allergens, storage, manufacturer, origin, production_date, expiry_date, barcode, tax_number, address, instructions, nutrition, standard, notes, other. Use "other" when nothing fits, and never invent a code outside the list.
- "value_en": the value written in English, translated faithfully (ingredient names, place names, storage wording included). ALWAYS give this: a translation is expected here, it is not a guess about what the label says. If the value is a number, a code or a name that does not translate, repeat it unchanged.
Return ONLY JSON: {"fields": [{"name": str, "value": str|null, "canon": str, "value_en": str|null}]}"""


def _nname(s):
    """A field name reduced to what makes two names the same name, in any script."""
    t = _norm(s)
    return re.sub(r"[^\w]+", " ", t).strip()


def _items_of(v):
    return _items(v)


def g_merge(a, b):
    """One row per field the two reads agree on. A name one read did not produce, or two values that
    differ, is unread: never the more plausible of the two."""
    def norm_list(d):
        """One entry per field name. A printed line the reader split into several items under the same
        name (two lines of ingredients, two lines of instructions) is one field, joined in printed order."""
        out, pos = [], {}
        for it in (d.get("fields") or []):
            if not isinstance(it, dict): continue
            n = str(it.get("name") or "").strip()
            v = it.get("value")
            v = "" if v is None else str(v).strip()
            cn = str(it.get("canon") or "").strip().lower()
            ge = it.get("value_en")
            ge = "" if ge is None else str(ge).strip()
            if not n: continue
            k = _nname(n)
            if k in pos and v:
                i = pos[k]
                if not out[i][1]: out[i] = (out[i][0], v, out[i][2], out[i][3])
                elif _norm(v) not in _norm(out[i][1]): out[i] = (out[i][0], out[i][1] + " | " + v, out[i][2], out[i][3])
                if cn and (not out[i][2] or out[i][2] == "other"): out[i] = (out[i][0], out[i][1], cn, out[i][3])
                if ge and not out[i][3]: out[i] = (out[i][0], out[i][1], out[i][2], ge)
            elif k in pos:
                continue
            else:
                pos[k] = len(out); out.append((n, v, cn, ge))
        return out
    A, B = norm_list(a), norm_list(b)
    rows, used = [], set()
    for i, (n, v, cn, ge) in enumerate(A):
        k = _nname(n)
        if not k: continue
        match = None
        from checker import _ckey
        ck = _ckey(n)
        for j, (n2, v2, cn2, ge2) in enumerate(B):
            if j in used: continue
            k2 = _nname(n2)
            if k2 == k or (len(k) > 3 and (k in k2 or k2 in k)) or (ck and _ckey(n2) == ck):
                match = j; break
        if match is None and v:
            for j, (n2, v2, cn2, ge2) in enumerate(B):
                if j in used or not v2: continue
                if _norm(v2) == _norm(v) and len(_norm(v)) > 2:
                    match = j; break
        if match is None:
            if not v: continue
            rows.append({"name": n, "value": "", "canon": cn, "gloss": ge, "status": "unclear", "note": "ظهر في قراءة واحدة بس"})
            continue
        used.add(match)
        n2, v2, cn2, ge2 = B[match]
        canon = cn if (cn and cn != "other") else cn2
        gloss = ge or ge2
        if not v or not v2:
            rows.append({"name": n, "value": "", "canon": canon, "gloss": gloss, "status": "unclear",
                         "note": ("قراءة واحدة فقط: " + (v or v2)) if (v or v2) else ""})
        elif _norm(v) == _norm(v2) or (v.translate(_DIG) == v2.translate(_DIG)):
            rows.append({"name": n, "value": v, "canon": canon, "gloss": gloss, "status": "ok", "note": ""})
        elif _date(v) and _date(v2) and _date(v) == _date(v2):
            rows.append({"name": n, "value": v, "canon": canon, "gloss": gloss, "status": "ok", "note": ""})
        elif _num(v) is not None and _num(v2) is not None and abs(_num(v) - _num(v2)) < 1e-9:
            rows.append({"name": n, "value": v, "canon": canon, "gloss": gloss, "status": "ok", "note": ""})
        else:
            rows.append({"name": n, "value": "", "canon": canon, "gloss": gloss, "status": "unclear",
                         "note": "القراءتين مختلفتين: %s / %s" % (v, v2)})
    for j, (n, v, cn, ge) in enumerate(B):
        if j in used or not v: continue
        rows.append({"name": n, "value": "", "canon": cn, "gloss": ge, "status": "unclear", "note": "ظهر في قراءة واحدة بس"})
    return rows


_DIG = str.maketrans("\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669", "0123456789")



P_MEANING = """You compare pairs of lines taken from two documents written in different languages: A is from the approved reference, B is from the printed label.
For every pair decide whether the two lines say the same thing, and give the English of each.
Rules: same is true only when the meaning is the same fact, the same instruction, the same list or the same value; when the English of A and the English of B are the same words, same is true. Language, word order and punctuation do not matter. same is false when one side carries something the other does not (an extra qualifier, an extra ingredient, a different number or date).
Never guess what a line says: translate it as printed.
Return ONLY JSON: {"pairs": [{"same": true or false, "en_a": str, "en_b": str}]}"""


def same_meaning_batch(pairs):
    """One text-only call that says, for each cross-language pair, whether the two lines mean the same.
    Returns a list of (same: bool, en_a, en_b) in the same order; on any failure returns []."""
    if not pairs: return []
    import hosted, os
    body_lines = []
    for i, (a, b) in enumerate(pairs):
        body_lines.append("%d. A: %s\n   B: %s" % (i + 1, str(a)[:400], str(b)[:400]))
    prompt = P_MEANING + "\n\n" + "\n".join(body_lines)
    for prov in hosted.providers():
        url, keyenv, modelenv, default = hosted.PROVIDERS[prov]
        body = {"model": os.environ.get(modelenv, default), "temperature": 0,
                "max_tokens": 120 * len(pairs) + 200,
                "messages": [{"role": "user", "content": [{"type": "text", "text": prompt}]}]}
        if prov == "groq": body["reasoning_effort"] = "none"
        try:
            r = hosted._post(url, os.environ.get(keyenv), body, prov)
            txt = r["choices"][0]["message"]["content"]
            m = re.search(r"\{.*\}", txt, re.S)
            if not m: continue
            d = json.loads(m.group(0))
            out = []
            for it in (d.get("pairs") or []):
                out.append((bool(it.get("same")), str(it.get("en_a") or ""), str(it.get("en_b") or "")))
            if len(out) == len(pairs): return out
        except Exception:
            continue
    return []

def g_read(path, closeup=None):
    """Any picture, read twice, plus one more read of the printed block."""
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    box = _full_box(im)
    a = _ask(_crop(im, box, 1500, "plain"), P_FIELDS, 1400)
    b = _ask(_crop(im, box, 1900, "sharp"), P_FIELDS, 1400)
    rows = g_merge(a, b)
    if closeup:
        try:
            ci = ImageOps.exif_transpose(Image.open(closeup)).convert("RGB")
            c = _ask(ci, P_FIELDS, 1400)
            extra = g_merge(a, c)
            known = set(_nname(r["name"]) for r in rows)
            for r in extra:
                if r["status"] == "ok" and _nname(r["name"]) not in known:
                    rows.append(r)
        except Exception:
            pass
    return judge_g(rows)


def judge_g(rows):
    """The rows, plus the checks that can honestly be run on the numbers this document carries."""
    checks = []
    def add(ar, en, state, detail):
        checks.append({"ar": ar, "en": en, "state": state, "detail": detail})
    def find(*keys):
        for r in rows:
            if r["status"] != "ok" or not r["value"]: continue
            n = _norm(r["name"])
            if any(k in n for k in keys): return r["value"]
        return None
    p = find("سعر الكيلو", "سعر/كيلو", "price per kg", "price/kg", "price per kilo")
    t = find("الإجمالي", "اجمالي", "total", "amount")
    w = find("الوزن", "وزن", "weight")
    if p and t and w and _num(p) is not None and _num(t) is not None and _num(w) is not None:
        calc = _num(p) * _num(w)
        if abs(calc - _num(t)) <= 0.02:
            add("سعر الكيلو × الوزن = الإجمالي", "price/kg x weight = total", "pass", "%s × %s = %.2f" % (p, w, calc))
        else:
            add("سعر الكيلو × الوزن = الإجمالي", "price/kg x weight = total", "bad",
                "%s × %s = %.2f والمطبوع %s (فرق %.2f)" % (p, w, calc, t, calc - _num(t)))
    d1 = find("تاريخ الإنتاج", "الانتاج", "production date", "mfg", "dom")
    d2 = find("تاريخ الانتهاء", "الانتهاء", "expiry", "expiration", "best before")
    if d1 and d2 and _date(d1) and _date(d2):
        if _date(d2) > _date(d1):
            add("الانتهاء بعد الإنتاج", "expiry after production", "pass",
                "%s ← %s (%d يوم)" % (_date(d1).isoformat(), _date(d2).isoformat(), (_date(d2) - _date(d1)).days))
        else:
            add("الانتهاء بعد الإنتاج", "expiry after production", "bad",
                "الانتهاء %s قبل أو نفس الإنتاج %s" % (d2, d1))
    bc = find("باركود", "barcode", "ean", "gtin")
    if bc:
        d = re.sub(r"\D", "", bc)
        if len(d) == 13:
            if ean13_ok(d):
                add("رقم الباركود (EAN-13)", "barcode check digit (EAN-13)", "pass", d)
            else:
                add("رقم الباركود (EAN-13)", "barcode check digit (EAN-13)", "bad",
                    "%s — خانة التحقق مش مطابقة، يعني فيه رقم مقروء غلط" % d)
    return {"rows": rows, "checks": checks, "kind": "generic"}


def g_side_cached(path, closeup=None):
    """The same photo is not sent to the reader twice."""
    try:
        import storage
        raw = storage.get(_cache_key(path).replace("stk2/", "gen4/"))
        if raw:
            return json.loads(raw.decode("utf-8")).get("data")
    except Exception:
        pass
    d = g_read(path, closeup)
    try:
        import storage
        storage.put(_cache_key(path).replace("stk2/", "gen4/"), json.dumps({"data": d}, ensure_ascii=False).encode("utf-8"), "application/json")
    except Exception:
        pass
    return d


def g_spec_of(data):
    """The picture as the reference side: one row per field it carries, under its own name."""
    rows, unclear = [], set()
    for r in data.get("rows") or []:
        v = r.get("value") or ""
        if r["status"] == "ok" and v:
            ar = bool(re.search(r"[\u0600-\u06FF]", v))
            rows.append({"field": r["name"], "en": ("" if ar else v), "ar": (v if ar else ""), "conf": 1.0,
                         "canon": r.get("canon") or "", "gloss": r.get("gloss") or ""})
        else:
            rows.append({"field": r["name"], "en": "?", "ar": "", "conf": 0.3,
                         "canon": r.get("canon") or "", "gloss": r.get("gloss") or ""})
            unclear.add(r["name"])
    return rows, unclear


def g_lab_of(data):
    """The picture as the label side: the same names, so each line meets its counterpart."""
    fields, canon, gloss = {}, {}, {}
    for r in data.get("rows") or []:
        v = (r.get("value") or "") if r["status"] == "ok" else "?"
        fields[r["name"]] = {"en": (v, 1.0 if r["status"] == "ok" else 0.2),
                             "ar": (v, 1.0 if r["status"] == "ok" else 0.2)}
        canon[r["name"]] = r.get("canon") or ""
        gloss[r["name"]] = r.get("gloss") or ""
    return {"fields": fields, "ingredients": {"en": [], "ar": []}, "canon": canon, "gloss": gloss,
            "reader": "generic field reader, two agreeing reads"}


def g_ok_count(data):
    return sum(1 for r in (data or {}).get("rows") or [] if r["status"] == "ok")
# ---------- comparing two pictures that were read as data ----------
_PURE_NUM = re.compile(r"^[\d\u0660-\u0669.,\s%]+\s*[^\d\s]{0,6}$")


def _kind(name, sv, lv):
    n = _norm(name)
    if "باركود" in n or "barcode" in n or "ean" in n or "gtin" in n: return "barcode"
    if sv and lv and _date(sv) and _date(lv): return "date"
    if sv and lv and _PURE_NUM.match(sv) and _PURE_NUM.match(lv): return "num"
    if len(sv or "") >= 30 or len(lv or "") >= 30: return "text"
    return "code"


def g_fold(rows, spec, lab, sides, L="ar"):
    """The rows for a check where a side was read as data.

    The general comparison cannot decide a barcode (two different digits can look alike), a date or a
    number on its own, and it compares a whole free-text line as one value. So here:
      - a barcode is compared digit for digit;
      - a date is compared as a date;
      - two numbers are compared as numbers;
      - a long printed line is compared item by item, and only when both sides were read in full.
    A field that only one upload carries is reported as missing on the other, under the name it prints."""
    from checker import _fkey, _ckey

    def same(a, b):
        ka, kb = _fkey(a), _fkey(b)
        if not ka or not kb: return False
        if ka == kb or ka in kb or kb in ka: return True
        ca, cb = _ckey(a), _ckey(b)
        return bool(ca and ca == cb)

    out = []
    for r in list(rows):
        r = dict(r)
        sv, lv = str(r.get("spec") or ""), str(r.get("label") or "")
        if r.get("status") in ("Match", "Different") and sv and lv and lv != "?":
            k = _kind(r.get("field") or "", sv, lv)
            if k == "barcode":
                ds, dl = re.sub(r"\D", "", sv), re.sub(r"\D", "", lv)
                if ds and dl:
                    if ds == dl: r.update(status="Match", note="", fix="")
                    else: r.update(status="Different", note="the barcode differs: %s / %s" % (ds, dl), fix="Label should read: " + ds)
            elif k == "date":
                d1, d2 = _date(sv), _date(lv)
                if d1 and d2:
                    if d1 == d2: r.update(status="Match", note="", fix="")
                    else: r.update(status="Different", note="the date differs (the reference: %s, the label: %s)" % (d1.isoformat(), d2.isoformat()), fix="Label should read: " + d1.isoformat())
            elif k == "num":
                n1, n2 = _num(sv), _num(lv)
                if n1 is not None and n2 is not None:
                    if abs(n1 - n2) < 1e-9: r.update(status="Match", note="", fix="")
                    else: r.update(status="Different", note="the number differs (%s vs %s)" % (sv, lv), fix="Label should read: " + sv)
        if str(r.get("note") or "").startswith("English and Arabic origin lines disagree") and r.get("status") == "Match":
            r.update(note="")
        if "the number differs" in str(r.get("note") or "") and r.get("status") == "Different" \
                and not (_PURE_NUM.match(sv or "") and _PURE_NUM.match(lv or "")):
            sw = [x for x in _norm(sv).split() if x not in _norm(lv).split()]
            lw = [x for x in _norm(lv).split() if x not in _norm(sv).split()]
            if sw or lw:
                r.update(note="a word is added or missing: " + " ".join((sw + lw)[:8]))
        out.append(r)

    # A long printed line (ingredients, instructions): item by item, only when both sides were read in full.
    def side_ok(d):
        return bool(d) and all(r["status"] == "ok" for r in (d.get("rows") or []))
    for r in out:
        if r.get("status") not in ("Match", "Different"): continue
        sv, lv = str(r.get("spec") or ""), str(r.get("label") or "")
        if len(sv) < 30 and len(lv) < 30: continue
        if not (side_ok(sides.get("spec")) and side_ok(sides.get("label"))): continue
        si, li = _items(sv), _items(lv)
        if not si or not li: continue
        miss = [x for x in si if x not in li]
        extra = [x for x in li if x not in si]
        note = ""
        if miss: note += "words in the reference that are not on the label: " + "، ".join(miss[:12])
        if extra: note += (" | " if note else "") + "words on the label that are not in the reference: " + "، ".join(extra[:12])
        r.update(status=("Different" if note else "Match"), note=note, fix="")

    # ---- a reference in one language, a label in another ----
    # The two sides never share a field name, so a name can never pair them. The reader gives each field a
    # code from one fixed list and an English gloss of its value; a row pairs by code, and the two values are
    # compared by meaning. That comparison is reported as "review" unless the wording is also identical: a
    # gloss is a translation, and a translation is evidence, not proof.
    spec_canon = {k: v for k, v in (spec.get("canon") or {}).items() if v and v != "other"}
    lab_canon = {k: v for k, v in ((lab or {}).get("canon") or {}).items() if v and v != "other"}
    spec_gloss = spec.get("gloss") or {}
    lab_gloss = (lab or {}).get("gloss") or {}
    lab_fields = (lab or {}).get("fields") or {}
    paired = set()
    def _labval(name):
        d = lab_fields.get(name)
        if not isinstance(d, dict): return ""
        return (d.get("en") or (None, 0))[0] or (d.get("ar") or (None, 0))[0] or ""
    _STOP = set("the a an in of made from at and or est il doit etre dans un une endroit bien produit fabricado hergestellt prodotto".split())
    def _same_meaning(a, b):
        """Two English glosses say the same thing when the shorter one's words are almost all in the longer."""
        na, nb = _norm(a), _norm(b)
        if not na or not nb: return False
        if na == nb or na in nb or nb in na: return True
        wa = set(na.split()) - _STOP
        wb = set(nb.split()) - _STOP
        if not wa or not wb: return False
        small, big = (wa, wb) if len(wa) <= len(wb) else (wb, wa)
        hit = sum(1 for w in small if w in big or any(w in x or x in w for x in big))
        need = len(small) if len(small) <= 3 else int(len(small) * 0.85) + (1 if (len(small) * 0.85) % 1 else 0)
        return hit >= max(1, need)
    def _pair(row):
        sv = str(row.get("spec") or "")
        if sv in ("", "\u2014", "?"): return False
        c = spec_canon.get(row.get("field") or "")
        if not c:
            from checker import _is_ing
            if _is_ing(row.get("field") or ""): c = "ingredients"
        if not c: return False
        for nm, cn in lab_canon.items():
            if cn != c: continue
            if _nname(row.get("field") or "") == _nname(nm): continue
            lv = _labval(nm)
            if not lv or lv == "?": continue
            ge_s = spec_gloss.get(row.get("field") or "") or ""
            ge_l = lab_gloss.get(nm) or ""
            cur = str(row.get("label") or "")
            row["field_label"] = nm
            if _norm(sv) == _norm(lv):
                row.update(label=lv, status="Match", note="", fix=""); paired.add(nm); return True
            if ge_s and ge_l and _same_meaning(ge_s, ge_l):
                row.update(label=lv, status="Match", fix="", review=True,
                           note="same meaning in two languages: %s = %s (English: %s)" % (sv, lv, ge_s))
                paired.add(nm); return True
            if not cur or cur in ("\u2014", "?"):
                row.update(label=lv, status="Different", fix="Label should read: " + sv, review=True,
                           note="the two languages do not say the same thing: %s / %s" % (sv, lv))
                paired.add(nm); return True
            row.update(review=True,
                       note="the two languages do not say the same thing: %s / %s" % (sv, cur))
            return True
        return False
    for r in out:
        if r.get("status") not in ("Missing", "Different", "Unreadable"): continue
        try: _pair(r)
        except Exception: pass
    # A gloss is only evidence. Rows that came out "different" across two languages get one text-only
    # check: do these two lines actually say the same thing? A row that means the same is never printed as
    # different; it is printed as a match, marked for review, with both original lines.
    _ask_rows = [r for r in out if r.get("review") and r.get("status") == "Different"
                 and str(r.get("spec") or "") and str(r.get("label") or "")]
    if _ask_rows:
        try:
            _verdicts = same_meaning_batch([(r.get("spec"), r.get("label")) for r in _ask_rows])
        except Exception:
            _verdicts = []
        for r, v in zip(_ask_rows, _verdicts or []):
            if v and (v[0] or _same_meaning(v[1] or "", v[2] or "")):
                r.update(status="Match", fix="", review=True,
                         note="same meaning in two languages: %s = %s (English: %s / %s)" % (
                             r.get("spec"), r.get("label"), v[1] or "?", v[2] or "?"))

    names = [f for f, _, _ in (spec.get("fields") or [])]
    seen = set()
    for name, v in ((lab or {}).get("fields") or {}).items():
        if not isinstance(v, dict): continue
        val = (v.get("ar") or (None, 0))[0] or (v.get("en") or (None, 0))[0] or ""
        if not val or val == "?" or name in seen: continue
        if any(same(name, f) for f in names): continue
        if any(same(name, r.get("field") or "") for r in out): continue
        if name in paired: continue
        seen.add(name)
        # a printed ingredient line: the reference side kept it as the ingredient list, so the label's own
        # line is its counterpart - compare the two lines, never report the line as only on the label
        sv0 = ""
        if str(name).lower().startswith("ingredient") or _norm(name).startswith("\u0627\u0644\u0645\u0643\u0648\u0646"):
            sv0 = "\u060c ".join((i.get("en") or i.get("ar") or "").strip() for i in (spec.get("ingredients") or []) if (i.get("en") or i.get("ar") or "").strip())
        if sv0:
            out.append(dict(field=name, lang=("ar" if re.search(r"[\u0600-\u06FF]", val) else "en"),
                            spec=sv0, label=val, status=("Match" if _norm(sv0) == _norm(val) else "Different"),
                            note="", fix="", guess=False, conf=1.0))
            continue
        out.append(dict(field=name, lang=("ar" if re.search(r"[\u0600-\u06FF]", val) else "en"),
                        spec="\u2014", label=val, status="Missing",
                        note="only on the label: the reference upload has no such field",
                        fix="", guess=False, conf=1.0))
    # the language chip in the report: the script the row is actually printed in, not the slot it sat in
    import langkit
    for r in out:
        v = str(r.get("label") or "")
        if v in ("", "\u2014", "?"): v = str(r.get("spec") or "")
        if v and v not in ("\u2014", "?"):
            c = langkit.script_of(v)
            if c and c != "other": r["lang"] = c
    return out
