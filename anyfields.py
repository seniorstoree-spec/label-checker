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
- "value_en": the value written in English, translated faithfully (ingredient names, place names, storage wording included). If you cannot translate it with certainty, set it to null. Never guess a translation.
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
            if ge_s and ge_l and _norm(ge_s) == _norm(ge_l):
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
