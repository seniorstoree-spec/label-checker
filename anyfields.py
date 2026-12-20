"""Reading any picture as data, whatever fields it carries."""
import json, re
from PIL import Image, ImageOps
from sticker import _norm, _date, _num, _items, _ask, _crop, _full_box, ean13_ok, _cache_key
import hosted

# ---------- reading any picture as data, whatever fields it carries ----------
# The sticker above has a known layout. This does not: it asks for every labelled item the
# document prints, under the document's own names, and keeps a field only when two differently
# processed reads of the same photo agree on the name and the value.

P_FIELDS = """You read one photo from a factory quality check and return the data it carries as named fields.
Transcribe EVERY labelled data item printed on it, whatever it is, using the name the document itself prints for it and the value printed next to it. That includes, when they are there: product name, net weight, gross weight, price per kilo, total, batch or lot number, machine code, shift, operator, production date, expiry date or best before, barcode, tax registration number, address, origin, storage instructions, and anything else you see.
Give each free-text line its own item too, under the name printed for it (for example المكونات or Ingredients), with the whole printed line as its value.
A printed line that has no "label: value" split (for example "72 pieces", "Fabrique en Egypte", "Al-Abd Company for Investment") still has a value: put the WHOLE printed line in value, and put in name the field it is (pieces, origin, manufacturer, storage, and so on). Never return a line you can read with a null value, and never split one printed line into a name and a separate one-word item.
The photo may be printed in ANY language and ANY script (Arabic, Latin, Greek, Cyrillic, Hebrew, Chinese, Japanese, Korean, Thai, Devanagari and so on). Read it in the language and script it is printed in and copy the characters as printed: never translate a field name or a value into another language, never transliterate it into Latin letters, and never answer in a different script than the photo uses. Digits as printed.
The image can be a dense specification sheet or table with any number of rows. Never assume a fixed row count. List every visible data line in reading order, including all rows at the top, middle and bottom; do not stop after the first few fields and do not merge two printed lines into one item.
Rules: copy exactly what is printed, digits as printed. Never invent a field. Never fill in a value the photo does not show. Never merge two different printed values into one item. If a value is not clearly readable, set it to null.
For every item also give:
- "canon": one code from this fixed list that says what the item is, in English, so the same field can be recognised on a sheet written in another language: product_name, brand, net_weight, gross_weight, weight, price_per_kg, total, pieces, ingredients, allergens, storage, manufacturer, origin, production_date, expiry_date, barcode, tax_number, address, instructions, nutrition, standard, notes, other. Use "other" when nothing fits, and never invent a code outside the list.
Do not translate anything: no English version, no gloss, no summary. The value is exactly the printed text.
Return ONLY JSON: {"fields": [{"name": str, "value": str|null, "canon": str}]}"""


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



def g_read(path, closeup=None):
    """Any picture, read twice, plus one more read of the printed block."""
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    box = _full_box(im)
    a = _ask(_crop(im, box, 1500, "plain"), P_FIELDS, 1400)
    b = _ask(_crop(im, box, 1900, "sharp"), P_FIELDS, 1400)
    rows = g_merge(a, b)
    # A short full-frame result on a tall/dense photo often means the reader skipped
    # rows. Read two overlapping regions twice each; only add rows whose name and
    # value agree across both independently processed crops.
    if len([r for r in rows if r["status"] == "ok"]) < 8:
        x0, y0, x1, y1 = box
        known = set(_nname(r["name"]) for r in rows)
        for lo, hi in ((0.34, 0.76), (0.56, 1.0)):
            try:
                ylo = y0 + int((y1 - y0) * lo)
                yhi = y0 + int((y1 - y0) * hi)
                region = (x0, ylo, x1, max(ylo + 1, yhi))
                c1 = _ask(_crop(im, region, 1800, "plain"), P_FIELDS, 1400)
                c2 = _ask(_crop(im, region, 2000, "sharp"), P_FIELDS, 1400)
                extra = g_merge(c1, c2)
                for r in extra:
                    k = _nname(r.get("name"))
                    if r.get("status") == "ok" and k and k not in known:
                        rows.append(r); known.add(k)
            except Exception:
                continue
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
        if v and hosted.is_artwork_junk(v): continue      # a print stamp or a file name is not a field value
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
        if v and hosted.is_artwork_junk(v): continue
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



def _cover(a, b):
    """True when almost every word of the shorter text is in the longer one: the same line, with extra
    printed words around it."""
    wa = set(_norm(a).split()); wb = set(_norm(b).split())
    if not wa or not wb: return False
    small, big = (wa, wb) if len(wa) <= len(wb) else (wb, wa)
    hit = sum(1 for w in small if w in big)
    return hit >= max(1, int(len(small) * 0.65))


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

    import langkit as _lk0
    out = []
    for r in list(rows):
        r = dict(r)
        sv, lv = str(r.get("spec") or ""), str(r.get("label") or "")
        # Before anything else: the two sides must be the same language. A literal match (one side printed
        # inside the other, which is what a bilingual line looks like) passes; two different languages are
        # never compared, whatever any later pass would say about their content.
        if sv and lv and sv not in ("\u2014", "?") and lv not in ("\u2014", "?"):
            _a = _lk0.fold(_lk0.strip_codes(sv)); _b = _lk0.fold(_lk0.strip_codes(lv))
            if not (_a and _b and _a == _b):
                if _no_letters(sv) or _no_letters(lv):
                    pass                       # a number, a date or a code: no letters, so no language to clash
                elif _lk0.lang_of(sv) != _lk0.lang_of(lv):
                    # the label may print this same field in the reference's language too: a bilingual label
                    # carries both, and the row must meet the line in its own language, never the other one
                    _want = _lk0.lang_of(sv)
                    _alt = None
                    for _nm, _d in ((lab or {}).get("fields") or {}).items():
                        if not isinstance(_d, dict): continue
                        _v = (_d.get("en") or (None, 0))[0] or (_d.get("ar") or (None, 0))[0] or ""
                        if _v and _v not in ("\u2014", "?") and _lk0.lang_of(_v) == _want:
                            _fv = _lk0.fold(_lk0.strip_codes(_v))
                            if _fv and (_fv == _lk0.fold(_lk0.strip_codes(sv))
                                        or _fv in _lk0.fold(_lk0.strip_codes(sv))
                                        or _lk0.fold(_lk0.strip_codes(sv)) in _fv):
                                _alt = _v; break
                    if _alt:
                        r.update(label=_alt, status="Match", note="", fix="", review=False)
                        out.append(r); continue
                    r.update(status="Languages", note="", fix="", review=False)
                    out.append(r); continue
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

    # A row still printed as different, whose two sides are in different languages, may simply have met the
    # wrong line: the same field is printed twice on a bilingual label. Look for the line that says the same
    # thing as the reference, in the reference's own language, anywhere on the label.
    import langkit as _lk5
    for r in out:
        if r.get("status") != "Different": continue
        sv = str(r.get("spec") or "")
        if not sv: continue
        _a = _lk5.fold(_lk5.strip_codes(sv))
        if len(_a) < 6: continue
        for nm, d in ((lab or {}).get("fields") or {}).items():
            if not isinstance(d, dict): continue
            lv = (d.get("en") or (None, 0))[0] or (d.get("ar") or (None, 0))[0] or ""
            if not lv or lv == "?": continue
            _b = _lk5.fold(_lk5.strip_codes(lv))
            if len(_b) >= 6 and _a == _b:
                r.update(label=lv, status="Match", note="", fix="", field_label=nm)
                break

    # A reference row still missing may simply have met no line by name: if the label prints that text
    # anywhere, the field is on the label.
    import langkit as _lk7
    for r in out:
        if r.get("status") != "Missing": continue
        sv = str(r.get("spec") or "")
        if not sv: continue
        _a = _lk7.fold(_lk7.strip_codes(sv))
        if len(_a) < 12: continue
        for nm, d in ((lab or {}).get("fields") or {}).items():
            if not isinstance(d, dict): continue
            lv = (d.get("en") or (None, 0))[0] or (d.get("ar") or (None, 0))[0] or ""
            if not lv or lv == "?": continue
            _b = _lk7.fold(_lk7.strip_codes(lv))
            if len(_b) >= 12 and (_b in _a or _a in _b):
                # the text is on the label, but it was not this field: say so on the Missing row, do not
                # turn the row into a match on the strength of a substring
                r.update(note=(("ممكن يكون موجود في سطر تاني على الملصق: " if L == "ar" else "may be printed in another label line: ") + lv[:80]))
                break

    # A gloss is only evidence. Rows that came out "different" across two languages get one text-only
    # check: do these two lines actually say the same thing? A row that means the same is never printed as
    # different; it is printed as a match, marked for review, with both original lines.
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
            # the chip is the language the line is printed in, not the slot it sat in: a French value in the
            # Arabic column of the reference is still French
            try:
                _parts = [p for p in re.split(r"\s*[/|]\s*", v) if len(p.strip()) > 3]
                _langs = []
                for _p in _parts:
                    _c = langkit.lang_of(_p)
                    if _c not in _langs: _langs.append(_c)
                r["lang"] = "/".join(_langs) if len(_langs) > 1 else langkit.lang_of(v)
            except Exception:
                c = langkit.script_of(v)
                if c and c != "other": r["lang"] = c
    # Last: a label line already accounted for inside a matched row is not missing. It is the same line
    # listed under a second name, and showing it reads as an extra problem on the label.
    import langkit as _lk8
    _seen = []
    for m in out:
        # any row that already shows this text, matched or not: a line printed once does not get a second row
        for _k in ("label", "spec"):
            _v = _lk8.fold(_lk8.strip_codes(str(m.get(_k) or "")))
            if len(_v) >= 6: _seen.append(_v)
    kept = []
    for r in out:
        if r.get("status") == "Missing" and str(r.get("spec") or "").strip() in ("", "\u2014", "?"):
            v = _lk8.fold(_lk8.strip_codes(str(r.get("label") or "")))
            if len(v) >= 6 and any(v in m or m in v for m in _seen):
                continue
        kept.append(r)
    # Final pass, on what is actually left: a reference row whose text the label prints inside one of its
    # fields is on the label, and a label line whose text sits inside a matched row is not a second problem.
    _seen = []
    for m in kept:
        if m.get("status") != "Match": continue
        for _k in ("label", "spec"):
            _v = _lk8.fold(_lk8.strip_codes(str(m.get(_k) or "")))
            if len(_v) >= 6: _seen.append(_v)
    final = []
    for r in kept:
        st = r.get("status")
        if st == "Missing" and str(r.get("spec") or "").strip() not in ("", "\u2014", "?"):
            a = _lk8.fold(_lk8.strip_codes(str(r.get("spec") or "")))
            hit = ""
            for nm, d in ((lab or {}).get("fields") or {}).items():
                if not isinstance(d, dict): continue
                lv = (d.get("en") or (None, 0))[0] or (d.get("ar") or (None, 0))[0] or ""
                b = _lk8.fold(_lk8.strip_codes(lv or ""))
                if len(b) >= 12 and (b in a or a in b):
                    hit = lv; break
            if hit:
                r.update(label=hit, status="Match", note="", fix="")
                final.append(r); continue
        if st == "Missing":
            v = _lk8.fold(_lk8.strip_codes(str(r.get("label") or "")))
            if len(v) >= 6 and any(v in m or m in v for m in _seen):
                continue
        final.append(r)
    # The leftovers can still be one thing: a reference row and a label line that say the same thing but met
    # under names that do not look alike. Join them when one contains the other, then drop the label half.
    spec_left = [r for r in final if r.get("status") == "Missing" and str(r.get("spec") or "").strip() not in ("", "\u2014", "?")]
    lab_left = [r for r in final if r.get("status") == "Missing" and str(r.get("spec") or "").strip() in ("", "\u2014", "?")]
    joined = set()
    for a_row in spec_left:
        a = _lk8.fold(_lk8.strip_codes(str(a_row.get("spec") or "")))
        for b_row in lab_left:
            if id(b_row) in joined: continue
            b = _lk8.fold(_lk8.strip_codes(str(b_row.get("label") or "")))
            if len(a) >= 12 and a == b:
                a_row.update(label=b_row.get("label"), status="Match", note="", fix="")
                joined.add(id(b_row)); break
    final = [r for r in final if id(r) not in joined]
    final = finalize(final, spec, lab, L)
    # A row that matched needs no note and no review flag: the two lines are shown side by side, which is
    # the whole statement.
    for r in final:
        if r.get("status") == "Match" and not r.get("seg"):
            r["note"] = ""; r["fix"] = ""; r["review"] = False
    # Last sweep: a reference field whose text the label prints anywhere in one of its lines is on the label.
    for r in final:
        if r.get("status") != "Missing": continue
        sv = str(r.get("spec") or "")
        if not sv or sv in ("\u2014", "?"): continue
        a = _lk8.fold(_lk8.strip_codes(sv))
        if len(a) < 12: continue
        for _nm, _d in ((lab or {}).get("fields") or {}).items():
            if not isinstance(_d, dict): continue
            v = (_d.get("en") or (None, 0))[0] or (_d.get("ar") or (None, 0))[0] or ""
            b = _lk8.fold(_lk8.strip_codes(v))
            if len(b) >= 12 and (b in a or a in b or _cover(sv, v)):
                r.update(note=(("ممكن يكون موجود في سطر تاني على الملصق: " if L == "ar" else "may be printed in another label line: ") + str(v)[:80]))
                break
    return final

_SPLITTER = re.compile(r"\s*(?:\||\u2022|\u00b7|\n|\r)+\s*")
_NAMED = re.compile(r"^\s*([^:：]{2,45}?)\s*[:：]\s*(.+)$", re.S)


def _no_letters(v):
    """A number, a date or a code carries no letters, so it carries no language: the same value printed in
    Arabic-Indic digits and in Latin digits is one value, and it is always comparable."""
    return not any(ch.isalpha() for ch in str(v or ""))

def finalize(rows, spec, lab, L="ar"):
    """One place that decides the language rule and the strict letter-for-letter rule, whatever branch
    produced a row. compare() and every fold can set a status; this runs after all of them, so no branch
    can hand back a match or a difference that these two rules have not seen."""
    import langkit as _lk9
    # 1) Two sides printed in two different languages are not compared and never judged: nothing is
    # translated anywhere in this app. An accent on its own is not another language.
    for r in rows:
        if r.get("status") not in ("Match", "Different"): continue
        sv = str(r.get("spec") or ""); lv = str(r.get("label") or "")
        if not sv or not lv or sv in ("\u2014", "?") or lv in ("\u2014", "?"): continue
        if r.get("strict_ok") or r.get("seg"): continue
        if _no_letters(sv) or _no_letters(lv): continue
        if _lk9.lang_of(sv) != _lk9.lang_of(lv) and _lk9.fold(sv) != _lk9.fold(lv):
            r.update(status="Languages", note="", fix="")
    # 2) Strict comparison for every language except Arabic: letter by letter, accent by accent, comma by
    # comma. Only what the paper does not show is normalised away. A label line that carries the reference
    # text plus the same text in another language still matches, because nothing in the reference changed.
    import langkit as _lks2
    from checker import strip_pfx as _sp
    for r in rows:
        if r.get("status") not in ("Match", "Different"): continue
        sv = str(r.get("spec") or ""); lv = str(r.get("label") or "")
        if not sv or not lv or sv in ("\u2014", "?") or lv in ("\u2014", "?"): continue
        if r.get("sep_diff"): continue     # a list decided by its separators: not re-judged by the character pass
        if "ar" in (_lks2.lang_of(sv), _lks2.lang_of(lv)):
            _na, _nb = _lks2.norm(_sp(sv)), _lks2.norm(_sp(lv))
            if _na == _nb:
                r.update(status="Match", note="", fix="", review=False, strict_ok=True)
            else:
                r.update(status="Different", fix="", review=False, needs_second=True,
                         note=(("\u0627\u0644\u0641\u0631\u0642: " if L == "ar" else "the difference: ") + _lks2.first_diff(sv, lv)))
            continue
        if _lks2.lang_of(sv) != _lks2.lang_of(lv) and _lks2.fold(sv) != _lks2.fold(lv):
            continue
        A, B = _lks2.strict(_sp(sv)), _lks2.strict(_sp(lv))
        def _seg_eq(a, b):
            for sep in (" / ", " | ", " \u2022 "):
                if sep in b:
                    for part in b.split(sep):
                        if _lks2.strict(_sp(part)) == a: return True
                if sep in a:
                    for part in a.split(sep):
                        if _lks2.strict(_sp(part)) == b: return True
            return False
        if A == B:
            r.update(status="Match", note="", fix="", review=False, strict_ok=True)
        elif _seg_eq(A, B):
            r.update(status="Match", fix="", review=False, seg=True,
                     note=("\u0645\u0637\u0627\u0628\u0642: \u0627\u0644\u0633\u0637\u0631 \u0639\u0644\u0649 \u0627\u0644\u0645\u0644\u0635\u0642 \u0641\u064a\u0647 \u0646\u0641\u0633 \u0627\u0644\u0646\u0635 \u0628\u0644\u063a\u0629 \u062a\u0627\u0646\u064a\u0629 \u0643\u0645\u0627\u0646" if L == "ar"
                           else "matched: the label line also carries the same text in another language"))
        else:
            r.update(status="Different", fix="", review=False, needs_second=True,
                     note=(("\u0627\u0644\u0641\u0631\u0642: " if L == "ar" else "the difference: ") + _lks2.first_diff(sv, lv)))
    # 3) A match made by a side branch (a value with its unit, a folded accent, a loose word test) can land
    # on two lines printed in two different languages. Nothing is translated here, so that is not a match.
    for r in rows:
        if r.get("status") != "Match" or r.get("strict_ok") or r.get("seg"): continue
        sv = str(r.get("spec") or ""); lv = str(r.get("label") or "")
        if not sv or not lv or sv in ("\u2014", "?") or lv in ("\u2014", "?"): continue
        if _no_letters(sv) or _no_letters(lv): continue
        if _lk9.lang_of(sv) != _lk9.lang_of(lv):
            r.update(status="Languages", note="", fix="")
    return rows

def _wordlist(s):
    import langkit
    return langkit.words(s or "")

def _doc_words(spec, lab, srows):
    """Every word each side printed, as a bag: what the whole document says, not one field of it. The print
    stamp down the sheet edge is dropped first, so it can never make a line look present."""
    import hosted
    ps, pl = [], []
    for f, en, ar in (spec.get("fields") or []):
        ps += [en or "", ar or ""]
    for r in (srows or []):
        ps += [str(r.get("en") or ""), str(r.get("ar") or ""), str(r.get("raw") or "")]
    ps.append(str(spec.get("raw_text") or ""))
    for k, d in (lab.get("fields") or {}).items():
        if isinstance(d, dict):
            for sl in ("en", "ar"):
                c = d.get(sl)
                if isinstance(c, (list, tuple)) and c: pl.append(str(c[0] or ""))
                elif isinstance(c, str): pl.append(c)
    pl.append(str(lab.get("text") or ""))
    def bag(parts):
        out = []
        for p in parts:
            for ln in str(p).splitlines():
                if not ln.strip() or hosted.is_artwork_junk(ln): continue
                out += _wordlist(ln)
        return out
    from collections import Counter
    return Counter(bag(ps)), Counter(bag(pl))

def _variant_pair(a, b):
    """Two readings of one printed word: the same length, one letter apart, never a number. Deliberately narrow:
    a wider rule (a prefix, a dropped letter, a loose skeleton) let a word that is really missing be covered by
    an unrelated short word elsewhere on the sheet - "بارد" against "بحد" - and hid a real data loss."""
    if not a or not b or a == b: return False
    if any(ch.isdigit() for ch in a) or any(ch.isdigit() for ch in b): return False
    if len(a) < 4 or len(b) < 4 or len(a) != len(b): return False
    try:
        from checker import _dist
        return _dist(a, b) == 1
    except Exception:
        return False

def _cover(tokens, bag, vocab, allow=1):
    """Are all these words printed in the other side's reading? One word may be covered by a one-letter variant
    of itself found there: that is the same word read slightly differently, not data the other side lacks."""
    from collections import Counter
    need = Counter(tokens); used = 0; variants = []
    for w, n in need.items():
        have = bag.get(w, 0)
        if have >= n: continue
        miss = n - have
        if used + miss > allow: return False, variants
        twin = None
        for v in vocab:
            if v == w or not bag.get(v): continue
            if _variant_pair(w, v): twin = v; break
        if not twin: return False, variants
        used += miss; variants.append((w, twin))
    return True, variants

def reconcile(rows, spec, lab, srows=None, L="ar"):
    """A field can be cut, joined or split differently on the two sides and still carry the same data: the
    reference prints a storage instruction on one line and the label prints the same words on two, or the two
    lines of a field come back in the other order. Before a line is called a difference, every word of it has
    to be missing from the other side's whole reading. Nothing is invented: the words have to be there."""
    from collections import Counter
    try:
        sbag, lbag = _doc_words(spec, lab, srows)
    except Exception:
        return rows
    if not sbag or not lbag: return rows
    svocab = list(sbag); lvocab = list(lbag)
    import langkit as _lk
    for r in rows:
        if r.get("status") != "Different": continue
        sv = str(r.get("spec") or ""); lv = str(r.get("label") or "")
        if not sv or not lv or sv in ("\u2014", "?") or lv in ("\u2014", "?"): continue
        # Arabic only. His rule for Arabic is word by word with the brackets, stops and commas ignored, so a
        # line cut or ordered differently on the two sides is the same data. Every other language is compared
        # letter by letter and comma by comma, exactly as he asked, and is never reconciled here.
        if not (_lk.is_arabic_script(sv) and _lk.is_arabic_script(lv)): continue
        a = _wordlist(sv); b = _wordlist(lv)
        if not a or not b: continue
        ok_s, vs = _cover(a, lbag, lvocab)
        ok_l, vl = _cover(b, sbag, svocab)
        if ok_s and ok_l:
            note = ("\u0645\u0637\u0627\u0628\u0642: \u0646\u0641\u0633 \u0627\u0644\u0643\u0644\u0627\u0645 \u0645\u0637\u0628\u0648\u0639 \u0639\u0644\u0649 \u0627\u0644\u0637\u0631\u0641 \u0627\u0644\u062a\u0627\u0646\u064a\u060c \u0648\u0644\u0648 \u0645\u0642\u0633\u0648\u0645 \u0623\u0648 \u0645\u0631\u062a\u0651\u0628 \u0628\u0634\u0643\u0644 \u0645\u062e\u062a\u0644\u0641" if L == "ar"
                    else "matched: the same words are printed on the other side, even if split or ordered differently")
            if vs or vl:
                _v = (vs + vl)[0]
                note += ((" \u00b7 \u0643\u0644\u0645\u0629 \u0627\u062a\u0642\u0631\u062a \u0628\u0627\u062e\u062a\u0644\u0627\u0641 \u0628\u0633\u064a\u0637: %s / %s" % (_v[0], _v[1])) if L == "ar"
                         else " \u00b7 one word was read slightly differently: %s / %s" % (_v[0], _v[1]))
            r.update(status="Match", fix="", review=False, strict_ok=True, note=note)
            for k in ("hl_ref", "hl_lab", "hlc_ref", "hlc_lab", "needs_second"):
                r.pop(k, None)
    return rows

def _cell(v):
    """The text and confidence out of a read cell, whatever shape it came in."""
    if isinstance(v, (tuple, list)):
        t = v[0] if v else None
        c = v[1] if len(v) > 1 else 1.0
    elif isinstance(v, str):
        t, c = v, 1.0
    else:
        t, c = None, 1.0
    return (t if isinstance(t, str) else None), (c if isinstance(c, (int, float)) else 1.0)


def split_blocks(lab):
    """A label read can come back as a few long blobs with several printed lines stuck together, which
    leaves nothing for the comparison to pair. One printed line is one field: split every blob on the
    separators the reader used and on the "Name: value" a line starts with. A short bare piece is the name
    of the line after it. Only long values are touched, so a normal read passes through unchanged."""
    if not isinstance(lab, dict): return lab
    fields = lab.get("fields")
    if not isinstance(fields, dict): return lab
    out = {}
    changed = False
    for name, d in fields.items():
        if not isinstance(d, dict):
            out[name] = d; continue
        pieces = {}
        split_any = False
        for key in ("en", "ar"):
            txt, conf = _cell(d.get(key))
            if not txt or len(txt) < 24 or not _SPLITTER.search(txt):
                pieces[key] = [(txt, conf)]; continue
            parts = [p.strip(" .;-") for p in _SPLITTER.split(txt) if p and p.strip(" .;-")]
            if len(parts) < 2:
                pieces[key] = [(txt, conf)]; continue
            pieces[key] = [(p, conf) for p in parts]
            split_any = True
        if not split_any:
            out[name] = d; continue
        changed = True
        n = 0
        for key in ("en", "ar"):
            pending = ""
            seq = [x for x in (pieces.get(key) or []) if x[0]]
            for idx, (val, conf) in enumerate(seq):
                if not val: continue
                nm, body = "", val
                m = _NAMED.match(val)
                last = (idx == len(seq) - 1)
                if m and len(m.group(1).split()) <= 6:
                    nm, body = m.group(1).strip(), m.group(2).strip()
                elif (not last) and len(val) <= 30 and ":" not in val and len(val.split()) <= 4:
                    pending = val; continue          # a bare short line: the name for the line after it
                if not nm:
                    # a printed line with no "Name:" of its own is its own value: name it by what it says,
                    # so "72 pièces / 72 pieces" is not filed under the storage field
                    nm = pending or body[:60]
                pending = ""
                nm = re.sub(r"\s+", " ", nm).strip()
                tgt = nm if nm not in out else nm + " " + str(n + 2)
                cell = out.get(tgt) or {}
                if key not in cell or not (cell.get(key) or [None])[0]:
                    cell[key] = (body, conf)
                    out[tgt] = cell
                n += 1
    if not changed:
        return lab
    new = dict(lab); new["fields"] = out
    new["split_blocks"] = True
    return new
