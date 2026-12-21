"""Core: parse spec, read label, compare. Statuses: Match / Different / Missing / Unreadable."""
import re, csv, io, json, base64, os, subprocess, tempfile
AD = str.maketrans("٠١٢٣٤٥٦٧٨٩","0123456789")
def _clean_fmt(s): return re.sub(u"[\u200b\u200e\u200f\u061c\u202a-\u202e]","",s or "")
def norm(s):
    import langkit
    return re.sub(r"\s+"," ",langkit.digits(s or "")).strip().lower().replace("٪","%")
_AR=re.compile(r"[\u0600-\u06FF]")
def _loose(s):
    """Comparison form: every script folded one way (see langkit) - digits unified, optional marks
    dropped, letter shapes unified, spaces and punctuation dropped. Arabic and English fold exactly
    as before; a label in any other script is now kept instead of being erased to nothing."""
    import langkit
    return langkit.fold(s)
def _fkey(s):
    """Field-name key: same words with the Arabic article dropped, so 'الوزن الصافي' meets 'وزن صافي'."""
    t=(s or "").lower()
    t=re.sub(r"[^\w\u0600-\u06FF]+"," ",t)
    words=[]
    for w in t.split():
        if w.startswith("ال") and len(w)>3: w=w[2:]
        words.append(w)
    return _loose("".join(words))
def _is_ing(f):
    k=_loose(f)
    return k.startswith("ingredient") or k in ("المكونات","مكونات","المكون","مكون","قائمةالمكونات")
def _is_ing_free(f):
    """The German words a free-text sheet uses to open its ingredient list. Free text only: in a two-column
    table a row named «Zutaten» is the ingredients FIELD, and the label prints it under that same name, so
    reading it as the ingredient list on both sides at once left the table's row with nothing to meet."""
    return _is_ing(f) or _loose(f).startswith(("zutaten","inhaltsstoffe"))
def _german_field_name(name):
    """Canonical field names used by the free-text German spec sheet reader."""
    k=re.sub(r"[^a-zäöüß]+","",(name or "").casefold())
    if k in ("zutaten","inhaltsstoffe"): return "Ingredients"
    if k in ("bruttogewicht","gesamtgewicht"): return "gross weight"
    if k in ("nettogewicht","nettofüllmenge","nettofullmenge"): return "net weight"
    if k in ("ablaufdatum","ablaufsdatum","haltbarbis","mindesthaltbarkeitsdatum"): return "shelf life"
    if k in ("importdurch","importeur","hersteller"): return "manufacturer"
    return ""
def _script_value(en,ar):
    """A two-column file has no language columns: decide from the text itself."""
    if not ar and en and _AR.search(en): return "", en
    return en, ar

# ---------- spec ----------
def plain_reference_rows(text):
    """A complete block of recognised reference lines, or None. Never infer a missing value."""
    fields={}
    def add(name, value, col):
        row=fields.setdefault(name,dict(field=name,en="",ar="",conf=1.0))
        if row[col] and row[col]!=value:
            return False
        row[col]=value
        return True
    for raw in (text or "").splitlines():
        line=raw.strip()
        if not line: continue
        m=re.match(r"^(Ingrédients|Ingredients|Information de stockage|Storage information)\s*:\s*(\S.*)$",line,re.I)
        if m:
            head,value=m.groups()
            lng="ar" if head.casefold() in ("ingrédients","information de stockage") else "en"
            name="Ingredients" if head.casefold() in ("ingrédients","ingredients") else "Storage information"
            if not add(name,value,lng): return None
            continue
        m=re.fullmatch(r"(Fabriqu[ée] en [^/]+?)\s*/\s*(Made in .*?)(?:\s+(BC\s+\d+\s*[–-]\s*\d{2}/\d{4}))?",line,re.I)
        if m:
            fr,en,code=m.groups()
            if not (add("Origin",fr.strip(),"ar") and add("Origin",en.strip(),"en")): return None
            if code and not add("Printed code",code,"en"): return None
            continue
        if re.match(r"^Société\s+\S.+\b(?:fabrication|fiscal)\b",line,re.I):
            if not add("Manufacturer",line,"ar"): return None
        elif re.match(r"^.{1,60}\bCompany\s+for\b",line,re.I):
            if not add("Manufacturer",line,"en"): return None
        elif re.match(r"^Valable\s+\d+\s+mois\b",line,re.I):
            if not add("Shelf Life",line,"ar"): return None
        elif re.match(r"^Valid for\s+\d+\s+months?\b",line,re.I):
            if not add("Shelf Life",line,"en"): return None
        elif re.fullmatch(r"\d+\s+pièces?\s*/\s*\d+\s+pieces?",line,re.I):
            fr,en=re.split(r"\s*/\s*",line)
            if not (add("Pieces per box",fr,"ar") and add("Pieces per box",en,"en")): return None
        elif re.match(r"^Exclusivité de\s*/\s*Exclusivity of\s*:",line,re.I):
            if not add("Exclusivity",line,"en"): return None
        else:
            return None
    if not all(x in fields for x in ("Ingredients","Storage information","Origin")):
        return None
    return list(fields.values())

def plain_reference_spec(rows):
    return {"fields":[(r["field"],r["en"],r["ar"]) for r in rows if r["field"]!="Ingredients"],
            "ingredients":[{k:r[k] for k in ("en","ar")} for r in rows if r["field"]=="Ingredients"],
            "plain_reference":True}

def _read_utf8_text(path):
    """Read user text without silently replacing undecodable bytes with comparison data."""
    try:
        with open(path, encoding="utf-8-sig") as stream:
            return stream.read()
    except UnicodeDecodeError as exc:
        raise ValueError("The file is not valid UTF-8. Save it as UTF-8 and upload it again.") from exc

def _csv_rows(text):
    """Parse CSV strictly: a broken quoted cell must not swallow following rows."""
    try:
        return [[cell.strip() for cell in row] for row in csv.reader(io.StringIO(text), strict=True)]
    except csv.Error as exc:
        raise ValueError("Malformed CSV: check quoted cells and row boundaries.") from exc

RULE_VERSION="r6"   # bump on any change to how a reading is judged; the replay gate in test_plain.py fails until the new verdicts are confirmed
PLAIN_FIELD_ORDER=("Product name","Ingredients","Storage information","Origin","Printed code",
                   "Manufacturer","Shelf Life","Pieces per box","Exclusivity","Other text")

def _separator_only_diff(a,b):
    """(reference separators, label separators) when the two lines are the same words with a different
    number of separators (comma, semicolon), else None. A comma between two ingredients is what keeps
    them apart, so a missing one is a difference on the printed line, never spelling noise."""
    sa=re.findall(r"[,;\u060c\u061b]", a or ""); sb=re.findall(r"[,;\u060c\u061b]", b or "")
    if len(sa)==len(sb): return None
    ca=re.sub(r"[,;\u060c\u061b]"," ",a or ""); cb=re.sub(r"[,;\u060c\u061b]"," ",b or "")
    if _flat(ca)==_flat(cb): return (len(sa),len(sb))
    return None

_TYPO_MAP={0x2010:"-",0x2011:"-",0x2012:"-",0x2013:"-",0x2014:"-",0x2015:"-",0x2212:"-",
           0x2018:"'",0x2019:"'",0x201a:"'",0x201b:"'",0x201c:'"',0x201d:'"',0x201e:'"',0x201f:'"',
           0x00a0:" ",0x2007:" ",0x2009:" ",0x202f:" "}
def _typo_only_same(a,b):
    """True only when two lines differ in nothing but a typographic mark: a dash or hyphen written
    another way, a curly quote, or the spacing around them. Every digit and every other mark stays
    significant, so 0.5 against 05, 1,000 against 1000, 1.5 against 15 and 50% against 50 are
    different values and never typographic noise."""
    def f(s):
        t=(s or "").translate(_TYPO_MAP)
        t=re.sub(r"(?<=\d)\s*-\s*(?=\d)","\u0001",t)   # a dash between digits is kept: 805-613 is not 805613
        t=re.sub(r"[\s-]+","",t)                          # spacing, and a dash or hyphen one side omits
        t=t.replace("\u0001","-")
        return t
    fa,fb=f(a),f(b)
    return bool(fa) and fa==fb

def compare_plain_photo(spec, first, other_reads=()):
    """Compare the photographed fields to verbatim reference lines; never infer another language."""
    import langkit
    source={f:{"en":en,"ar":fr} for f,en,fr in spec["fields"]}
    source["Ingredients"]=(spec["ingredients"] or [{}])[0]
    def text_cell(read, field, slot):
        v=((read.get("fields") or {}).get(field) or {}).get(slot) or (None,0)
        return (v[0] or "", v[1] or 0)
    def clear(value, conf):
        return bool(value and conf>=.6 and "?" not in value and "�" not in value)
    def norm(value):
        return langkit.strict(value)
    def letters_digits(value):
        return "".join(c for c in norm(value) if c.isalnum())
    def _tokens(value):
        return re.findall(r"[^\W_]+", norm(value))
    def _drop_ok(longer, shorter):
        # The shorter word is the longer one with 1-3 characters missing (ink loss in the print or
        # the copy), and both are plain words: no digits, so no number is ever treated as damaged.
        if not (longer.isalpha() and shorter.isalpha()): return False
        if not (3<=len(shorter)<=len(longer)<=len(shorter)+3): return False
        i=0
        for ch in longer:
            if i<len(shorter) and ch==shorter[i]: i+=1
        return i==len(shorter)
    def possible_ink_loss(reference, photo):
        """A printed word can lose ink in the photo: a letter or two missing, or the word split in two.
        Two reads of the same photo then agree on the damaged text, which is still not a difference:
        the photo cannot establish what was printed there."""
        import difflib
        a=_tokens(reference); b=_tokens(photo)
        for tag,i,j,k,l in difflib.SequenceMatcher(None,a,b,autojunk=False).get_opcodes():
            if tag!="replace": continue
            if j-i==1 and l-k==1 and (_drop_ok(a[i],b[k]) or _drop_ok(b[k],a[i])): return True
            if j-i==1 and l-k==2 and min(len(b[k]),len(b[k+1]))>=1 and _drop_ok(a[i],b[k]+b[k+1]): return True
        return False
    out=[]
    for field in PLAIN_FIELD_ORDER:
        for slot, lang in (("ar","fr"),("en","en")):
            sv=source.get(field,{}).get(slot) or ""
            lv,conf=text_cell(first,field,slot)
            others=[text_cell(read,field,slot) for read in other_reads]
            if not (sv or lv or any(v for v,_ in others)): continue
            if not lv:
                for j,(v,c) in enumerate(others):
                    if clear(v,c):
                        lv,conf=v,c; others=others[:j]+others[j+1:]; break
            if field=="Other text" and lv:
                lang=langkit.lang_of(lv)
            seen=[v for v,c in others if clear(v,c)]
            agrees=bool(clear(lv,conf) and any(norm(v)==norm(lv) for v in seen))
            disagrees=bool(lv and any(norm(v)!=norm(lv) for v in seen))
            note=""
            if not clear(lv,conf): status,note="Unreadable","the label line could not be read clearly"
            elif field=="Manufacturer" and re.search(r"(?:^|\s)(?:Val[?.i]d\s+for|Valable)\s+\d+\s+(?:months?|mois)\b",lv,re.I):
                status,note="Unreadable","the reader combined this line with another field"
            elif field=="Other text": status,note="Review","text on the photo did not fit a comparison field"
            elif not sv:
                # Nothing on the reference side to compare with: this line is label-only, whatever the
                # reads did with it. Same handling on the saved reference and on a short excerpt.
                status,note="Missing","only on the label: the reference has no line in this language"
            elif disagrees and clear(lv,conf) and possible_ink_loss(sv,lv) and any(norm(v)==norm(sv) for v in seen):
                # One read gave the reference line exactly and the other is that same text with a word
                # damaged by the print: the photo does support this line, so it is not parked as review.
                status="Match"
                for v,c in others:
                    if clear(v,c) and norm(v)==norm(sv): lv,conf=v,c; break   # show the read that reproduced the reference
            elif disagrees and not any(v and _typo_only_same(v,lv) for v in seen):
                # The two reads can differ in a dash or a space and still agree on every letter and
                # digit: that is not a line the photo failed to show, so it is not parked for review.
                status,note="Review","the readings of this line do not agree"
            elif _flat(sv)==_flat(lv): status="Match"
            elif norm(sv)==norm(lv): status="Match"
            elif possible_ink_loss(sv,lv):
                status,note="Review","a word in this line is not complete in the photo, so the printed text cannot be confirmed"
            elif field=="Manufacturer" and sv.rstrip().endswith(("–","-","—")):
                status,note="Review","the reference ends in the middle of the tax number"
            elif _separator_only_diff(sv,lv):
                _a,_b=_separator_only_diff(sv,lv)
                status,note="Different","a separator is missing or added: the reference has %d, the label has %d"%(_a,_b)
            elif _typo_only_same(sv,lv):
                # Only a dash, a hyphen, a curly quote or the spacing around them differs: the printed
                # line says the same thing, so it is a match. Digits and every other mark still count,
                # which is why 0.5 against 05 and 1,000 against 1000 never come out here.
                status="Match"
            elif re.sub(r"\s+","",norm(sv))==re.sub(r"\s+","",norm(lv)):
                status,note="Review","the words are the same; only a space differs: "+langkit.first_diff(sv,lv)
            elif agrees:
                status,note="Different","the difference: "+langkit.first_diff(sv,lv)
            else: status,note="Inconclusive","the difference was not confirmed by a second read"
            out.append(dict(field=field,lang=lang,spec=sv or "—",label=lv or "—",status=status,
                            note=note,fix="",conf=conf,ev="double" if agrees else "single",
                            review=status!="Match"))
    return out

def parse_spec(path):
    """Spec file (.xlsx or .csv) with columns: Field | English | Arabic. Rows named 'Ingredient' are the ingredient list."""
    rows=[]
    if path.lower().endswith(".docx"):
        rows=[r[:3] for r in _docx_blocks(path)]
    elif path.lower().endswith(".pdf"):
        import pdfplumber
        with pdfplumber.open(path) as pdf:
            for p in pdf.pages:
                for t in p.extract_tables():
                    rows+=[[("" if c is None else c.replace("\n"," ")).strip() for c in r[:3]] for r in t]
        if not rows: raise ValueError("No table found in the PDF spec. Use a table with columns Field | English | Arabic.")
    elif path.lower().endswith((".xlsx",".xlsm")):
        import openpyxl
        candidates=[]
        for ws in openpyxl.load_workbook(path,data_only=True).worksheets:   # the spec is not always on the first sheet
            cand=[["" if c is None else str(c).strip() for c in r[:3]] for r in ws.iter_rows(values_only=True)]
            cand=[r for r in cand if any(r)]
            if not cand: continue
            # A large notes/instructions sheet must not beat the actual spec table merely by row count.
            # Prefer a recognizable Field | English | Arabic header wherever it appears.
            has_header=any(
                _loose(r[0]) in ("field", "الحقل") and
                any(_loose(c) in ("english", "en", "الانجليزي", "العربي", "arabic", "ar") for c in r[1:])
                for r in cand if r
            )
            candidates.append((bool(has_header), len(cand), cand))
        if candidates:
            rows=max(candidates, key=lambda item:(item[0],item[1]))[2]
        else:
            rows=[]
    elif path.lower().endswith(".txt"):
        text=_read_utf8_text(path)
        structured=plain_reference_rows(text)
        if structured: return plain_reference_spec(structured)
        # Only treat a TXT file as CSV when it explicitly supplies a table header.
        if re.match(r"^\s*(?:Field|الحقل)\s*,\s*(?:English|Arabic|Value|الإنجليزي|العربي)\b", text,re.I):
            rows=[r[:3] for r in _csv_rows(text)]
        else:
            rows=[[line.strip()] for line in text.splitlines() if line.strip()]
    else:
        rows=[r[:3] for r in _csv_rows(_read_utf8_text(path))]
    _free=path.lower().endswith((".docx",".txt"))
    rows=_field_rows(rows,free=_free)
    rows=[r+[""]*(3-len(r)) for r in rows if any(r)]
    if rows and rows[0][0].lower() in ("field","الحقل"): rows=rows[1:]
    scal,ing=[],[]
    for f,en,ar in rows:
        f=(f or "").strip().rstrip(":").strip()
        if not f: continue
        en,ar=_script_value(en,ar)
        if (_is_ing_free if _free else _is_ing)(f): ing.append({"en":en,"ar":ar})
        else: scal.append((f,en,ar))
    if (not scal and not ing) or sum(len(str(c or "")) for r in rows for c in r)<4: raise EmptyExtract("spec")
    return {"fields":scal,"ingredients":ing}

# ---------- readers ----------
def _key():
    k=os.environ.get("GEMINI_API_KEY")
    if not k and os.path.exists(os.path.expanduser("~/.gemini_key")): k=open(os.path.expanduser("~/.gemini_key")).read().strip()
    return k
PROMPT="""You read a food product label photo. Transcribe EXACTLY what is printed, separately for English and Arabic. Never guess or correct: if a character or digit is blurred, cut off or unclear, write it as ? and give low confidence (<0.5). Keep Arabic-Indic digits as printed. 
Return JSON only: {"fields": {<field>: {"en": {"text": str|null, "conf": 0-1}, "ar": {"text": str|null, "conf": 0-1}}}, "ingredients": {"en": [str], "ar": [str]}}
text is null if the label has no such line. Fields to find (name: what to look for): %s"""
def read_gemini(img_path, spec, model="gemini-2.5-flash"):
    import requests, mimetypes
    key=_key(); assert key
    fl="; ".join(f"{f} (spec says: {en} / {ar})" for f,en,ar in spec["fields"])
    body={"contents":[{"parts":[{"text":PROMPT%fl},{"inline_data":{"mime_type":mimetypes.guess_type(img_path)[0] or "image/png","data":base64.b64encode(open(img_path,"rb").read()).decode()}}]}],
          "generationConfig":{"responseMimeType":"application/json","temperature":0}}
    r=requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",headers={"x-goog-api-key":key},json=body,timeout=120)
    r.raise_for_status()
    return parse_gemini(r.json())
def parse_gemini(resp):
    txt=resp["candidates"][0]["content"]["parts"][0]["text"]
    d=json.loads(txt)
    return {"fields":{f:{l:(v.get("text"),float(v.get("conf",0))) for l,v in langs.items()} for f,langs in d["fields"].items()},
            "ingredients":d.get("ingredients",{"en":[],"ar":[]}),"reader":"Gemini vision model"}

KW={"product":None,"net":r"net","shelf":r"shelf","tax":r"tax","origin":r"made in|product of","maker":None}
def read_tesseract(img_path, spec):
    """Fallback. English only. Arabic is NOT read (tested: unreliable on mixed labels)."""
    env=dict(os.environ); 
    out=subprocess.run(["tesseract",img_path,"-","-l","eng","--psm","11"],capture_output=True,text=True,env=env).stdout
    lines=[l.strip() for l in out.splitlines() if len(l.strip())>3 and sum(c.isascii() for c in l)/len(l.strip())>.9 and sum(c.isalnum() for c in l)>3]
    fields={}
    for f,en,ar in spec["fields"]:
        key=next((k for k in KW if k in f.lower().replace(" content","").split()[0:1] or k in f.lower()),None)
        val=None
        pat=KW.get(key) if key else None
        if pat:
            for l in lines:
                m=re.search(pat,l,re.I)
                if m:
                    seg=re.split(r"\s[—–-]\s|\s{3,}",l)[0] if ":" in l else l
                    val=re.split(r"[:]\s*",seg,1)[1] if ":" in seg and key!="origin" else seg
                    break
        else:  # best fuzzy line for plain values (name, manufacturer)
            import difflib
            best=max(lines,key=lambda l:difflib.SequenceMatcher(None,norm(l),norm(en)).ratio(),default="")
            if difflib.SequenceMatcher(None,norm(best),norm(en)).ratio()>.6: val=re.split(r"\s[—–]\s",best)[0].strip()
        if val and re.search(r"\d",val) and key=="tax": pass
        conf=0.8 if val else 0.0
        if val and re.search(r"\d\s+\d|\d\s*-\s+|\s+-\s*\d|\?",val.strip()): conf=0.3   # gap inside a number = unreadable digit
        fields[f]={"en":(val.strip() if val else None,conf),"ar":(None,None)}
    ing=[]
    for l in lines:
        if l.lower().startswith("ingredients"):
            ing=[x.strip().rstrip(".") for x in re.split(r",\s*(?![^()]*\))",l.split(":",1)[1])]
    return {"fields":fields,"ingredients":{"en":ing,"ar":[]},"reader":"Tesseract (English only, Arabic not read)","arabic_read":False}
def to_image(path):
    """Label can be a photo (png/jpg/webp/bmp/tiff) or a PDF (first page rendered)."""
    if path.lower().endswith(".pdf"):
        import fitz
        out=path+".png"; fitz.open(path)[0].get_pixmap(dpi=200).save(out); return out
    from PIL import Image
    if path.lower().endswith((".png",".jpg",".jpeg")): return path
    out=path+".png"; Image.open(path).convert("RGB").save(out); return out
DOC_EXT=(".docx",".xlsx",".xlsm",".txt",".csv")
class EmptyExtract(Exception):
    """The file carries no readable text. Nothing can be compared, so the upload is refused instead of matched."""
    def __init__(self,slot="file"): self.slot=slot; Exception.__init__(self,"no text in the %s file"%slot)
LABEL_IMG_EXT=(".jpg",".jpeg",".png",".webp",".bmp",".gif",".tif",".tiff")
LABEL_ANY=LABEL_IMG_EXT+(".pdf",)+DOC_EXT
def _decode_docx_xml(data):
    """Decode XML using its BOM/declaration; invalid byte sequences must not disappear silently."""
    if data.startswith((b"\xff\xfe",b"\xfe\xff")):
        encoding="utf-16"
    elif data.startswith(b"\x00<\x00?"):
        encoding="utf-16-be"
    elif data.startswith(b"<\x00?\x00"):
        encoding="utf-16-le"
    else:
        match=re.search(rb"<\?xml[^>]*\bencoding\s*=\s*['\"]([^'\"]+)['\"]",data[:256],re.I)
        encoding=match.group(1).decode("ascii") if match else "utf-8"
    try:
        return data.decode(encoding)
    except (LookupError,UnicodeDecodeError) as exc:
        raise ValueError("The DOCX contains XML with an invalid text encoding.") from exc
def read_label_text(path):
    """Extract plain text from a Word/Excel/CSV/TXT label file."""
    p=path.lower()
    if p.endswith(".docx"):
        import docx, zipfile, re as _x, html as _h
        doc=docx.Document(path); parts=[x.text for x in doc.paragraphs if x.text.strip()]
        for t in doc.tables:
            for r in t.rows: parts.append(" | ".join(c.text.strip() for c in r.cells))
        # headers, footers and text boxes are not in doc.paragraphs: pull their text runs straight from the XML parts
        def runs(xml): return _x.sub(r"\s+"," "," ".join(_h.unescape(t) for t in _x.findall(r"<w:t[^>]*>([^<]*)</w:t>", xml))).strip()
        with zipfile.ZipFile(path) as z:
            names=set(z.namelist())
            for n in sorted(names):
                if _x.fullmatch(r"word/(header|footer|footnotes|endnotes)\d*\.xml", n):
                    line=runs(_decode_docx_xml(z.read(n)))
                    if line: parts.append(line)
            if "word/document.xml" in names:
                x=_decode_docx_xml(z.read("word/document.xml"))
                for b in _x.findall(r"<w:txbxContent>(.*?)</w:txbxContent>", x, _x.S):
                    line=runs(b)
                    if line: parts.append(line)
        return "\n".join(parts)
    if p.endswith((".xlsx",".xlsm")):
        import openpyxl
        wb=openpyxl.load_workbook(path,data_only=True)
        return "\n".join(" | ".join("" if c is None else str(c) for c in row) for ws in wb.worksheets for row in ws.iter_rows(values_only=True))
    return _read_utf8_text(path)
def label_input(path):
    """Label as reader input: ('image', image_path) for photos and PDF, ('text', extracted_text) for office/text files."""
    if path.lower().endswith(DOC_EXT):
        t=read_label_text(path).strip()
        if not t: raise EmptyExtract("label")
        return "text",t[:20000]
    return "image",to_image(path)
def read_label(img_path, spec, prefer="auto"):
    img_path=to_image(img_path)
    if prefer=="easyocr": import reader2; return reader2.read_easyocr2(img_path,spec)
    if prefer in ("auto","gemini") and _key():
        try: return read_gemini(img_path,spec)
        except Exception as e:
            import reader2; r=reader2.read_easyocr2(img_path,spec); r["warning"]=f"Vision model call failed ({type(e).__name__}); used the free local reader instead."; return r
    import reader2; return reader2.read_easyocr2(img_path,spec)

# ---------- compare ----------
def cmp(spec,lab,conf,ocr=False):
    if conf is None: return "Unreadable","the Arabic line was not read on the label, so it was not compared","Upload the label again, or a sharper photo of this line"
    if lab is None or lab=="": return "Missing","Not found on label",f"Add: {spec}"
    if conf<.6 or "?" in lab: return "Unreadable","the label line could not be read, so it was not compared","Upload the label again, or a sharper photo of this line"
    if ocr and re.search(r"\d",norm(spec)):
        if re.sub(r"\s","",norm(spec))==re.sub(r"\s","",norm(lab)) and not re.search(r"\d\s+\d.*-|-\s+\d",lab) : return "Match","",""
        if re.search(r"\d\s+\d",lab) and re.sub(r"\s","",norm(spec))!=re.sub(r"\s","",norm(lab)): return "Unreadable","gap or missing digit in the reading, so it was not compared","Upload the label again, or a sharper photo of this line"
    if norm(spec)==norm(lab) or (lnorm(spec)==lnorm(lab) and re.search(r'[\u0600-\u06FF]',spec)): return "Match","",""
    if _loose(spec) and _loose(spec)==_loose(lab): return "Match","",""
    return "Different","",f"Label should read: {spec}"
def _zip_ing(i):
    e,a=split_ing(i.get("en")),split_ing(i.get("ar"))
    n=max(len(e),len(a),1)
    return [(e[k] if k<len(e) else "",a[k] if k<len(a) else "") for k in range(n)]
def strip_pfx(t):
    """Same label-prefix strip the label reader applies, used on BOTH sides so the same text compares equal."""
    return re.sub(r"^[^:]{1,25}:\s*","",t).strip() if t and ":" in t else t
def split_ing(t):
    """Split a printed ingredient list on commas, never inside brackets, so 'E330' style groups stay whole."""
    t=re.sub(r"^[^:,]{1,20}:\s*","",t).strip() if t and ":" in t else (t or "")
    out=[]; buf=""; depth=0
    for ch in t:
        if ch in "([{": depth+=1
        elif ch in ")]}": depth=max(0,depth-1)
        if ch in ",،;؛" and depth==0:
            out.append(buf); buf=""
        else:
            buf+=ch
    out.append(buf)
    return [x.strip(" .-") for x in out if x.strip(" .-")]


# ---------- what may be treated as "the same thing written differently" ----------
# A pure spelling or spacing difference may match (فانيليا / فانليا).
# Anything that adds or removes a qualifier, an allergen, a number or an E-number changes what the
# ingredient IS, so it is never green and never a hard miss: it goes to "Different" for a human look.
_QUAL=set("""نباتي نباتيه حيواني حيوانيه بدون غير خالي خاليه منزوع قليل منخفض مضاف طبيعي طبيعيه صناعي معدل مكرر
كامل نصف دسم دسمه مملح محلاه محلى عالي مركز مجفف سائل خام مبستر
vegetable plant animal non free without no low reduced light lite added natural artificial refined whole skim skimmed
unsalted salted sweetened unsweetened organic hydrogenated partially fortified enriched vegan pure""".split())
_STOP=set("""و and من في of the with مع its products منتجاته منتجاتها""".split())
_BENIGN=set("""صنع انتاج بلد منشا المنشا made produced origin country net صافي وزن weight محتوي حجم size""".split())
_PFX=("contains","containing","allergens","ingredients","يحتوي علي","يحتوي على","يحتوى على","يشمل","يتضمن","المكونات","مكونات","مسببات الحساسية")
# A qualifier narrows the same ingredient instead of naming a different one: لبن = لبن بقري, زبدة = زبدة بقري.
# The same rule works in both directions, so the spec may carry the qualifier or the label may.
_QSPEC=set("""بقري بقريه جاموسي جاموسيه ضاني ضانيه غنمي غنميه ماعز ماعزيه ابل جملي جمل دجاج دجاجي سمك سمكي بحري
حيواني حيوانيه نباتي نباتيه vegan plant plantbased بلدي بلديه فاخر فاخره ممتاز ممتازه اولي درجه
كامل دسم دسمه خالي خاليه منزوع قليل منخفض نصف عالي طبيعي طبيعيه صناعي صناعيه مبستر خام نقي صافي
مملح مالح
pure whole skim skimmed low light natural artificial refined raw""".split())
# qualifiers that cannot both be true of one ingredient
_QGROUPS=[{"بقري","جاموسي","ضاني","غنمي","ماعز","ابل","جمل","دجاج","سمك","بحري"},
          {"طبيعي","نباتي","صناعي"},
          {"كامل","خالي","منزوع","قليل","منخفض","نصف","عالي"},
          {"مملح","مالح"},
          {"مبستر","خام"}]
# a plant qualifier on a dairy or meat ingredient is a different product, not another way of writing the same one
_SUBST=set("""صويا سوداني فول لوز جوز هند بندق كاجو فستق شوفان ارز شعير ذره حمص عدس
بودره مجفف مجففه سائل مركز سريع
soy soya peanut groundnut almond coconut oat rice barley corn maize chickpea cashew hazelnut pistachio
powder powdered dried liquid concentrate instant""".split())
_ANIMAL_BASE=set("""لبن زبده سمن جبن حليب لحم بيض دهن شحم مخيض قشطه yogurt milk butter ghee cheese meat egg cream""".split())
_PLANT_Q=set("نباتي نباتيه vegan plant plantbased".split())
def _strip_pfx2(t):
    s=(t or "").strip(); low=s.lower()
    for q in _PFX:
        if low.startswith(q): return s[len(q):].lstrip(" :،-")
    return s
def _toks(s):
    s=_clean_fmt(s)
    s=unicodedata.normalize("NFKC",(s or "")).translate(AD)
    s=re.sub(r"[\u064B-\u0652\u0640]","",s)
    s=s.replace("أ","ا").replace("إ","ا").replace("آ","ا").replace("ى","ي").replace("ة","ه").replace("ؤ","و").replace("ئ","ي")
    out=[]
    for w in re.split(r"[^\w\u0600-\u06FF]+", s.lower()):
        if not w: continue
        if w.startswith("ال") and len(w)>3: w=w[2:]
        if w in _STOP: continue
        out.append(w)
    return out
def _codes(s): return set(re.findall(r"e\s?(\d{3,4})",_clean_fmt(s).lower()))
def _ecodes(s):
    """Every E-number in a raw ingredient string, one flat scan: no bracket depth, no atom splitting.
    Both spellings appear in real sheets: E330, E-330, E 330, and 330E / (450E)."""
    t=(s or "").translate(AD)
    t=re.sub(r"[\u200b-\u200f\u061c\u202a-\u202e\u2066-\u2069\ufeff]","",t)
    out=set(re.findall(r"[eE]\s*[-\u2013\u2014]?\s*(\d{3,4})",t))
    out|=set(re.findall(r"(\d{3,4})\s*[-\u2013\u2014]?\s*[eE](?![a-zA-Z\u0621-\u064a])",t))
    return set(x.lstrip("0") or x for x in out)
def _nums(s): return set(re.findall(r"\d+(?:\.\d+)?",(s or "").translate(AD)))
def _qual_equiv(a,b):
    """A generic name and its specified form are the same ingredient, in either direction, whatever the food is:
    لبن == لبن بقري, زبدة == زبدة بقري, عصير == عصير برتقال, دقيق == دقيق القمح.
    The rule is structural, not a list of ingredients: if one side's words are the other side's plus extra words,
    the extra words only specify it. It is a real difference when a word names another substance or physical form
    (لبن صويا, زبدة فول سوداني, لبن بودرة), when it carries a number or an E-number, or when the two sides
    contradict each other (بقري/جاموسي, طبيعي/نباتي, كامل/خالي) - and two contradictions are never a subset,
    so they fall through to the ordinary comparison and are reported as a difference."""
    ta,tb=_toks(a),_toks(b)
    if not ta or not tb: return False,""
    sa,sb=set(ta),set(tb)
    if sa==sb: return False,""
    if not (sa<=sb or sb<=sa): return False,""
    base,extra=(sa,sb-sa) if sa<=sb else (sb,sa-sb)
    if not base or not extra: return False,""
    if extra&_SUBST: return False,""
    if any(ch.isdigit() for w in extra for ch in w): return False,""
    for g in _QGROUPS:
        if len(extra&g)>1: return False,""
    if (base&_ANIMAL_BASE) and (extra&_PLANT_Q): return False,""
    return True,"same ingredient: the word %s only specifies it"%(" ".join(sorted(extra)))
def _dist(a,b):
    """Levenshtein distance, small words only."""
    if a==b: return 0
    if len(a)>len(b): a,b=b,a
    prev=list(range(len(a)+1))
    for i,y in enumerate(b,1):
        cur=[i]
        for j,x in enumerate(a,1):
            cur.append(min(prev[j]+1,cur[j-1]+1,prev[j-1]+(x!=y)))
        prev=cur
    return prev[-1]
def _fuzzy_pair(w,pool):
    """The same word with one or two characters of spelling drift, or None.
    Never for a word that carries a digit: numbers, E-numbers, percentages, weights, quantities and dates
    must match exactly. The allowance is small and only for words long enough that the distance cannot be
    a different word: one character from four letters, two characters from six."""
    if not w or re.search(r"\d",w) or len(w)<4: return None
    best=None; bd=9
    for x in pool:
        if not x or x==w or re.search(r"\d",x): continue
        if abs(len(x)-len(w))>2: continue
        d=_dist(w,x)
        if d<bd: bd=d; best=x
    if not best: return None
    lim=2 if max(len(w),len(best))>=6 else 1
    if bd<=lim: return best
    # the same allowance the app already gives a short line: four fifths of the letters in the same order
    if difflib.SequenceMatcher(None,w,best).ratio()>=0.8 and min(len(w),len(best))>=4: return best
    return None
def _flat(s):
    """The comparison spelling that a printed label and a photograph of it can be held to: accents and
    diacritics dropped on both sides, ligatures spelled out (oe, ae, ss), Arabic alef/hamza/ya/ta-marbuta
    folded, every run of spaces collapsed, and no space around a hyphen, dash, slash, comma, semicolon or
    colon. Two lines that differ only by those are the same line, not a spelling difference."""
    import unicodedata
    t=unicodedata.normalize("NFKD",(s or "").translate(AD))
    t="".join(c for c in t if not unicodedata.combining(c))
    t=(t.replace("\u0153","oe").replace("\u0152","OE").replace("\u00e6","ae").replace("\u00c6","AE")
        .replace("\u00df","ss").replace("\u1e9e","SS"))
    for a,b in (("\u0623","\u0627"),("\u0625","\u0627"),("\u0622","\u0627"),("\u0671","\u0627"),
                ("\u0649","\u064a"),("\u0629","\u0647"),("\u0624","\u0648"),("\u0626","\u064a")):
        t=t.replace(a,b)
    t=re.sub(u"[\u200b\u200e\u200f\u061c\u202a-\u202e]", "", t)
    t=re.sub(r"\s*([-\u2013\u2014/\\,;:\u060c\u061b])\s*", r"\1", t)
    t=re.sub(r"\s+", " ", t).strip().casefold()
    return t

def _flat_drift(a,b):
    """True when the two lines are word for word the same except that one word lost (or gained) its last
    letter: a photograph of a printed line does that, and it is not a difference in what the label says.
    Never for a word carrying a digit, and never for a short word where one letter is a different word."""
    x,y=_flat(a).split(" "),_flat(b).split(" ")
    if len(x)!=len(y): return False
    seen=False
    for p,q in zip(x,y):
        if p==q: continue
        if re.search(r"\d",p) or re.search(r"\d",q): return False
        if not (p.isalpha() and q.isalpha()): return False
        if len(p)==len(q)+1 and p.startswith(q): pass
        elif len(q)==len(p)+1 and q.startswith(p): pass
        else: return False
        if min(len(p),len(q))<5: return False
        seen=True
    return seen

def _value_cmp(a,b):
    """('same',note) the two readings say the same thing | ('material',reason) something a human must judge | ('no',None)."""
    a2,b2=_strip_pfx2(a),_strip_pfx2(b)
    if norm(a2)==norm(b2) or (_loose(a2) and _loose(a2)==_loose(b2)): return "same",""
    if _flat(a2)==_flat(b2): return "same",""          # accents, ligatures, spacing around punctuation
    if _flat_drift(a2,b2): return "same",""            # a word that lost its last letter in the photo
    ta,tb=_toks(a2),_toks(b2)
    if ta and ta==tb: return "same","same words in a different order"
    if ta and tb and len(ta)==len(tb):
        # A word may be spelled slightly differently; a number may not. A digit that is added, dropped or
        # changed is a different value, never spelling noise.
        def _tok_same(x,y):
            if x==y: return True
            if re.search(r"\d",x) or re.search(r"\d",y): return False
            return difflib.SequenceMatcher(None,x,y).ratio()>=0.8
        if all(_tok_same(x,y) for x,y in zip(ta,tb)):
            return "same","same ingredient, spelled slightly differently on the label"
    # nothing in common: two different things, not a wording difference (checked before codes and numbers,
    # so an unrelated line is never described as an E-number or number difference)
    if not (set(ta) & set(tb)) and not any(difflib.SequenceMatcher(None,x,y).ratio()>=0.8 for x in ta for y in tb):
        if not any(_fuzzy_pair(x,tb) for x in ta): return "no",None
    la,lb=_loose(a2),_loose(b2)
    if la and lb.startswith(la) and len(b2)<=240:   # the label prints the same line plus more: say exactly what it adds
        for cut in range(len(b2)-1,0,-1):
            if _loose(b2[:cut])==la:
                rest=b2[cut:].strip()
                if rest: return "material","the label adds: "+rest
                break
    ca,cb=_codes(a),_codes(b)
    if ca!=cb:
        add=sorted(cb-ca); miss=sorted(ca-cb); bits=[]
        if add: bits.append("the label has %s, the reference does not"%", ".join("E"+x for x in add))
        if miss: bits.append("the reference has %s, the label does not"%", ".join("E"+x for x in miss))
        note="the E-number differs: "+"; ".join(bits)
        def _w(t,o): return [w for w in t if w not in o and w not in _BENIGN and not re.match(r"^e?\d+$",w)]
        aw,mw=_w(tb,ta),_w(ta,tb)
        if add and aw: note+=" (the label adds: %s)"%", ".join(aw[:4])
        elif miss and mw: note+=" (the label is missing: %s)"%", ".join(mw[:4])
        return "material",note
    na,nb=_nums(a),_nums(b)
    if na!=nb: return "material","the number differs (%s vs %s)"%(" ".join(sorted(na)) or "—"," ".join(sorted(nb)))
    only_a=[w for w in ta if w not in tb]; only_b=[w for w in tb if w not in ta]
    for w in list(only_a):
        m=_fuzzy_pair(w,only_b)
        if m: only_a.remove(w); only_b.remove(m)
    extra=[w for w in only_b+only_a if w not in _BENIGN]
    if not extra: return "same","same value, the words are spelled slightly differently"
    q=[w for w in extra if w in _QUAL or w in _QSPEC]
    if q: return "material","a qualifier differs: %s"%(" ".join(q))
    return "material","a word is added or missing: %s"%(" ".join(extra[:6]))

def _ing_match(s, labl):
    """Find this spec ingredient in the label list.
    Returns (hit, note, material): note set when it is the same thing written differently (green);
    material set when a qualifier/number/E-number/extra word makes it a human call (not green, not missing)."""
    L=_loose(s)
    if not L: return None,None,None
    for x in labl:
        if norm(x)==norm(s) or _loose(x)==L: return x,None,None
    for x in labl:                       # generic name and its specified form are the same ingredient
        if not _loose(x): continue
        ok,note=_qual_equiv(s,x)
        if ok: return x,note,None
    ta=set(_toks(s)); best=None; bs=0.0
    for x in labl:                        # the closest label line, so a difference is reported against the right one
        if not _loose(x): continue
        tx=set(_toks(x)); sc=len(ta&tx)/float(max(1,len(ta|tx)))
        if sc>bs: bs=sc; best=x
    if best is not None and bs>=0.3:
        k,why=_value_cmp(s,best)
        if k=="same": return best,(why or "same ingredient, written differently on the label"),None
        if k=="material": return best,None,why
    return None,None,None
def _is_note_field(f):
    """His own notes row is not a label field: it is shown as a reference and never flagged."""
    k=_fkey(f)
    return k in ("\u0645\u0644\u0627\u062d\u0638\u0627\u062a","\u0645\u0644\u0627\u062d\u0638\u0647","\u0645\u0644\u0627\u062d\u0638\u0629","\u0645\u0644\u062d\u0648\u0638\u0627\u062a","notes","note")
_PIECES_FIELD="\u0639\u062f\u062f \u0627\u0644\u0642\u0637\u0639"
_PIECES_RE=r"(?:\u0639\u062f\u062f\s*\u0627\u0644\u0642\u0637\u0639|\u0639\u062f\u062f\s*\u0627\u0644\u0639\u0628\u0648\u0627\u062a|pieces?\s*per\s*box|pcs\s*per\s*box)"
def _as_text(v):
    """Ingredients arrive as a list from the picture reader and as a string from the direct file read: both become one text."""
    if isinstance(v,(list,tuple)): return " ".join(str(x) for x in v if x)
    return v or ""
_CANON_NAME={"name":"\u0627\u0644\u0627\u0633\u0645","net":"\u0627\u0644\u0648\u0632\u0646 \u0627\u0644\u0635\u0627\u0641\u064a","mfg":"\u062a\u0627\u0631\u064a\u062e \u0627\u0644\u0627\u0646\u062a\u0627\u062c","exp":"\u062a\u0627\u0631\u064a\u062e \u0627\u0644\u0627\u0646\u062a\u0647\u0627\u0621","shelf":"\u0645\u062f\u0629 \u0627\u0644\u0635\u0644\u0627\u062d\u064a\u0629","barcode":"\u0627\u0644\u0628\u0627\u0631\u0643\u0648\u062f","pieces":"\u0639\u062f\u062f \u0627\u0644\u0642\u0637\u0639","standard":"\u0627\u0644\u0645\u0648\u0627\u0635\u0641\u0629","origin":"\u0628\u0644\u062f \u0627\u0644\u0645\u0646\u0634\u0623","allergens":"\u0645\u0633\u0628\u0628\u0627\u062a \u0627\u0644\u062d\u0633\u0627\u0633\u064a\u0629"}
_MONTH_W=r"(?:\u0634\u0647\u0648\u0631|\u0634\u0647\u0631|\u0623\u0634\u0647\u0631|\u0627\u0634\u0647\u0631|months?|month)"
def _field_from_value(t):
    """A value that is really a requirement, whatever row he typed it under: a barcode, a standard number, an origin
    phrase, a shelf life, a net weight, a manufacturing or expiry date, a pieces-per-box count. A free note matches
    none of these and stays a note."""
    s=(t or "").strip()
    if not s or len(s)>90: return ""
    d=re.sub(r"[\s-]","",s)
    if re.fullmatch(r"\d{8,14}",d): return "barcode"
    if re.search(r"\u0645\s*\.?\s*\u0642\s*\.?\s*\u0645|EOS|\bstandard\b|\u0645\u0648\u0627\u0635\u0641\u0629|\u0642\u064a\u0627\u0633\u064a",s,re.I): return "standard"
    if re.search(r"^\s*\(?\s*\d{3,4}\s*/\s*\d{3,4}",s): return "standard"
    if re.search(r"\u0635\u0646\u0639\s*(\u0641\u064a|\u0641\u0649)|\u0645\u0646\u062a\u062c\s*(\u0641\u064a|\u0641\u0649)|made\s+in|product\s+of",s,re.I): return "origin"
    if re.search(r"(\u062a\u0627\u0631\u064a\u062e\s*(?:\u0627\u0644)?\u0627\u0646\u062a\u0627\u062c|\u062a\u0627\u0631\u064a\u062e\s*(?:\u0627\u0644)?\u0625\u0646\u062a\u0627\u062c|\u062a\u0627\u0631\u064a\u062e\s*\u0627\u0644\u062a\u0635\u0646\u064a\u0639|manufactur|production\s*date|\bmfg\b)",s,re.I): return "mfg"
    if re.search(r"(\u062a\u0627\u0631\u064a\u062e\s*(?:\u0627\u0644)?\u0627\u0646\u062a\u0647\u0627\u0621|\u0627\u0646\u062a\u0647\u0627\u0621\s*\u0627\u0644\u0635\u0644\u0627\u062d\u064a\u0629|expiry|expiration|best\s*before|exp\s*date)",s,re.I): return "exp"
    if re.fullmatch(r"[\(\s]*(?:\u0645\u062f\u0629\s*\u0627\u0644\u0635\u0644\u0627\u062d\u064a\u0629[:\s]*)?\d{1,3}\s*"+_MONTH_W+r"\s*[\)]*",s,re.I): return "shelf"
    if re.fullmatch(r"[\(\s]*(?:\u0627\u0644\u0648\u0632\u0646\s*\u0627\u0644\u0635\u0627\u0641\u064a[:\s]*)?\d+(?:[.,]\d+)?\s*(?:\u0643\u062c\u0645|\u0643\u062c|\u062c\u0645|\u062c\u0631\u0627\u0645|\u0643\u064a\u0644\u0648|\u0643\u064a\u0644\u0648\u062c\u0631\u0627\u0645|kg|g|gram|grams|\u0645\u0644|\u0644\u062a\u0631|ml|l|liter|litre)\s*[\)]*",s,re.I): return "net"
    if _is_pieces_value(s): return "pieces"
    return ""
def _lab_blob(lab):
    """All the label text as one string: its ingredient list plus every field value, so a requirement printed inside
    a paragraph can still be found."""
    gi=lab.get("ingredients") or {}
    vals=[]
    for v in (lab.get("fields") or {}).values():
        if not isinstance(v,dict): continue
        for l in ("ar","en"):
            t=v.get(l)
            vals.append(_as_text(t[0]) if isinstance(t,(list,tuple)) and t else _as_text(t))
    return " ".join([_as_text(lab.get("text")),_as_text(gi.get("ar")),_as_text(gi.get("en"))]+vals)
def _pieces_num(t):
    """The pieces-per-box count out of a clause like the Arabic 'number of pieces inside the box 50' or 'Pieces per box: 50'."""
    if not t: return ""
    m=re.search(_PIECES_RE+r"[^\d]{0,20}(\d+)",t,re.I)
    if m: return m.group(1)
    m=re.search(r"(\d+)\s*(?:\u0642\u0637\u0639\u0647|\u0642\u0637\u0639\u0629|\u062d\u0628\u0647|\u062d\u0628\u0629|pcs|pieces?)",t,re.I)
    return m.group(1) if m else ""
def _pieces_clause(t):
    """The whole pieces-per-box clause as printed, so the row can show what the label really says."""
    if not t: return ""
    m=re.search(_PIECES_RE+r"[^\n\u2022|]{0,40}?\d+\s*(?:\u0642\u0637\u0639\u0647|\u0642\u0637\u0639\u0629|\u062d\u0628\u0647|\u062d\u0628\u0629|pcs|pieces?)?",t,re.I)
    return m.group(0).strip() if m else ""
def _is_pieces_value(t):
    """A value that is really the pieces-per-box requirement, wherever he wrote it (often under a notes row)."""
    if not t: return False
    if re.search(_PIECES_RE,t,re.I): return True
    return bool(re.match(r"^\s*\(?\s*\d+\s*(?:\u0642\u0637\u0639\u0647|\u0642\u0637\u0639\u0629|\u062d\u0628\u0647|\u062d\u0628\u0629|pcs|pieces?)\b",t,re.I))
_CANON=[("name",["الاسم","اسم","product name","name","product","الصنف"]),
 ("ingredients",["المكونات","مكونات","ingredients","ingredient","ingrédients","ingrédient"]),
 ("allergens",["مسببات الحساسية","مسببات الحساسيه","الحساسية","allergens","allergen"]),
 ("net",["الوزن الصافي","الوزن الصافى","وزن صافي","الوزن","net weight","net wt","weight"]),
 ("mfg",["تاريخ الانتاج","تاريخ الإنتاج","تاريخ التصنيع","manufacturing date","production date","mfg date","mfg","dom"]),
 ("exp",["تاريخ الانتهاء","تاريخ انتهاء الصلاحية","expiry date","expiration date","best before","exp date","exp"]),
 ("shelf",["مدة الصلاحية","مده الصلاحيه","الصلاحية","shelf life","shelf","validity","valid","valable","validité"]),
 ("storage",["storage","storage information","stockage","information de stockage","conservation","conditions de conservation"]),
 ("origin",["بلد المنشأ","بلد المنشا","المنشأ","origin","country of origin","made in","fabriqué en","fabrique en","origine"]),
 ("pieces",["عدد القطع","عدد القطع داخل العبوة","pieces per box","pieces","pcs per box","count","pièces","piece"]),
 ("barcode",["الباركود","باركود","barcode","bar code","ean","gtin"]),
 ("pieces",["عدد القطع","عدد القطع داخل العبوة","pieces per box","pieces","pcs per box","count"]),
 ("standard",["المواصفة","المواصفه","standard","specification","standard no"]),
 ("origin",["بلد المنشأ","بلد المنشا","المنشأ","origin","country of origin","made in"]),
 ("notes",["ملاحظات","ملاحظة","notes","note"])]
def _ckey(f):
    k=_fkey(f)
    if not k: return ""
    for canon,names in _CANON:
        for n in names:
            if _fkey(n)==k: return canon
    return ""
def _strip_pack(t):
    """Packaging counts are not ingredients: drop a pieces-per-box clause and parenthetical piece-count lists."""
    if not t: return t
    t=re.sub(r"[\(\[]?\s*(?:\u0639\u062f\u062f\s*\u0627\u0644\u0642\u0637\u0639|\u0639\u062f\u062f\s*\u0627\u0644\u0639\u0628\u0648\u0627\u062a|pieces?\s*per\s*box)[^)\]]*[)\]]?","",t,flags=re.I)
    t=re.sub(r"[\(\[]\s*\d+\s*(?:\u0642\u0637\u0639\u0647|\u0642\u0637\u0639\u0629|\u062d\u0628\u0647|\u062d\u0628\u0629|pcs?|pieces?)[^()\[\]]*(?:[-\u2013\u060c,]\s*\d+\s*(?:\u0642\u0637\u0639\u0647|\u0642\u0637\u0639\u0629|\u062d\u0628\u0647|\u062d\u0628\u0629|pcs?|pieces?)[^()\[\]]*)*\s*[)\]]","",t,flags=re.I)
    return t
def _lab_field(lab,f):
    """Find this spec field in the label: exact name, then same name after normalising, then one containing the other."""
    d=(lab or {}).get("fields") or {}
    if f in d: return d[f]
    k=_fkey(f)
    for name,v in d.items():
        if _fkey(name)==k: return v
    for name,v in d.items():
        nk=_fkey(name)
        if nk and k and (nk in k or k in nk): return v
    ck=_ckey(f)
    if ck:
        for name,v in d.items():
            if _ckey(name)==ck: return v
    return {}
def has_field(lab,f):
    return bool(_lab_field(lab,f))
_W="{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
def _p_text(p):
    """The paragraph's text in order. A line break or a tab inside it is a space: joining runs blindly glues
    two words together ('chocolate' + break + 'white') and the word-by-word comparison then sees a word that is not there."""
    buf=[]
    for el in p.iter():
        if el.tag==_W+"t": buf.append(el.text or "")
        elif el.tag in (_W+"br",_W+"cr",_W+"tab"): buf.append(" ")
    return " ".join("".join(buf).split())
def _docx_blocks(path):
    """Every text block of a Word file in reading order: headers, body, then footers.
    Word keeps label text in a header surprisingly often and a text box is not in the body's paragraph list,
    so reading the body alone can lose the whole label - and an empty read is not a match."""
    import zipfile
    from xml.etree import ElementTree as ET
    out=[]
    try:
        z=zipfile.ZipFile(path)
    except Exception as exc:
        raise ValueError("The DOCX file is damaged or unreadable. Save it again as .docx and upload it again.") from exc
    with z:
        names=set(z.namelist())
        if "word/document.xml" not in names:
            raise ValueError("The DOCX file is missing its main document content.")
        order=[]
        for pat in (r"^word/header\d*\.xml$", r"^word/document\.xml$", r"^word/footer\d*\.xml$"):
            order+=[n for n in sorted(names) if re.match(pat,n)]
        for n in order:
            try:
                root=ET.fromstring(z.read(n))
            except Exception as exc:
                raise ValueError("Could not read DOCX content part %s; the document may be incomplete."%n) from exc
            if n=="word/document.xml" and (root.tag!=_W+"document" or root.find(_W+"body") is None):
                raise ValueError("Could not read DOCX content part word/document.xml: invalid document structure.")
            host=root.find(_W+"body")
            if host is None: host=root
            for ch in list(host):
                if ch.tag==_W+"p":
                    t=_p_text(ch)
                    if t: out.append([t])
                elif ch.tag==_W+"tbl":
                    for tr in ch.findall(_W+"tr"):
                        cells=[]
                        for tc in tr.findall(_W+"tc"):
                            cells.append(" ".join(_p_text(q) for q in tc.findall(_W+"p")).strip())
                        if any(cells): out.append(cells)
    seen=set(); uniq=[]
    for b in out:
        k=" ".join(" ".join(x.split()) for x in b).strip()
        if k and k in seen: continue
        seen.add(k); uniq.append(b)
    return uniq
def _field_rows(rows,free=False):
    """Turn raw blocks into (field, value) rows. 'Name: value' splits on the colon. A free-form line with no field
    name is named by what it says (Product name, Ingredient, Allergens, Standard, Origin) and otherwise by its
    position, so the same line on both sides meets itself instead of disappearing."""
    out=[]; n=0; section=""
    for r in rows:
        if not any((c or "").strip() for c in r): continue
        if len(r)>=2 and any((c or "").strip() for c in r[1:]):
            out.append([(c or "").strip() for c in r]); continue
        line=(r[0] or "").strip()
        if not line: continue
        if not free:
            out.append([line]+[""]*(max(len(r),1)-1)); continue
        # A line may be bilingual, separated by a slash. Split only when each side is independently
        # classifiable as a different language; keep each printed line separate and unmodified.
        halves=re.split(r"\s+\/\s+",line,maxsplit=1)
        if len(halves)==2:
            import langkit as _lkpair
            sublines=halves if _lkpair.lang_of(halves[0])!=_lkpair.lang_of(halves[1]) else [line]
        else: sublines=[line]
        for subline in sublines:
            subline=subline.strip()
            head=subline.split(":",1)[0]
            if ":" in subline and len(head)<=45 and "(" not in head:
                nm=_german_field_name(head) or ("Ingredients" if (_is_ing_free if free else _is_ing)(head) else head.strip())
                out.append([nm,subline.split(":",1)[1].strip()])
                section="manufacturer" if nm.lower()=="manufacturer" else ""
                continue
            n+=1
            import langkit as _lkline
            lang=_lkline.lang_of(subline)
            value=subline
            if (_is_ing_free if free else _is_ing)(head) or re.search(r"\bingr[eé]dients?\b",subline,re.I): nm="Ingredients"
            elif re.search(r"يحتوي|يحتوى|allergen",subline,re.I): nm="Allergens"
            elif re.search(r"م\s*\.?\s*ق\s*\.?\s*م|EOS|\bstandard\b|مواصفة|قياسي|\bnorme\b",subline,re.I) or re.match(r"^\s*\d{3,4}\s*/",subline): nm="Standard"
            elif re.search(r"صنع\s*(في|فى)|منتج\s*(في|فى)|made in|product of|origin|fabriqu[eé] en|\borigine\b|hergestellt in|\bherkunft\b|ursprungsland",subline,re.I):
                nm="Origin"
                value=re.sub(r"^\s*[.,;:–-]*\s*(?:hergestellt in|\bherkunft\b|ursprungsland)\s*","",subline,flags=re.I)
            elif re.search(r"\ban einem kühlen\b|\baufbewahrung\b|\blagerung\b|\bkühl und trocken\b",subline,re.I):
                nm="storage"
                # On an unheaded German line these words open the instruction itself; they are not a field label.
                value=re.sub(r"^\s*[.,;:–-]+\s*", "", subline)
            elif re.search(r"\bimport\s+durch\b|\bimporteur\b|\bhersteller\b",subline,re.I):
                nm="manufacturer"
                value=re.sub(r"^\s*(?:import\s+durch|importeur|hersteller)\s*[:：-]?\s*","",subline,flags=re.I)
            elif re.search(r"\bstück(?:e)?\b|\bstueck(?:e)?\b",subline,re.I): nm="Pieces per box"
            elif re.search(r"\bstorage\b|\bstockage\b|\bconservation\b",subline,re.I): nm="Storage information" if lang=="en" else "Information de stockage"
            elif re.search(r"\bvalid\b|\bvalable\b|\bshelf life\b|\bvalidity\b",subline,re.I): nm="Validity" if lang=="en" else "Validité"
            elif re.search(r"\bpieces?\b|\bpi[eè]ces?\b|\bpcs\b",subline,re.I): nm="Pieces" if lang=="en" else "Pièces"
            elif section: nm=section
            elif n==1: nm="Product name"
            else: nm="Line %d"%n
            if nm.lower()=="manufacturer": section="manufacturer"
            elif not (section=="manufacturer" and nm==section): section=""
            out.append([nm,value])
    fin=[]
    for row in out:                       # one ingredient list, however many lines carried it
        nm=row[0]; val=row[1] if len(row)>1 else ""
        if len(row)<=2 and _is_ing(nm):
            import langkit as _lking
            lang=_lking.lang_of(val or "")
            prior=next((x for x in fin if len(x)<=2 and _is_ing(x[0]) and _lking.lang_of(x[1] or "")==lang),None)
            if prior is not None:
                if val: prior[1]=((prior[1]+" ، "+val) if prior[1] else val)
            else: fin.append([nm,val])
        elif nm.lower()=="manufacturer" and fin and fin[-1][0].lower()=="manufacturer":
            if val: fin[-1][1]=((fin[-1][1]+" "+val).strip())
        else: fin.append(row)
    return fin
def _file_rows(path):
    """Rows of a Word/Excel/CSV/TXT label file, exactly as printed."""
    p=path.lower(); rows=[]
    if p.endswith(".docx"):
        rows=[list(r) for r in _docx_blocks(path)]
    elif p.endswith((".xlsx",".xlsm")):
        import openpyxl
        wb=openpyxl.load_workbook(path,data_only=True)
        for ws in wb.worksheets:
            for r in ws.iter_rows(values_only=True):
                rows.append(["" if c is None else str(c).strip() for c in r])
    else:
        rows=_csv_rows(_read_utf8_text(path))
    return [r for r in rows if any(c for c in r)]
def parse_label_file(path):
    """Read a label given as a table/text file. The same text the spec was read from compares equal: nothing is guessed.
    The whole label text is kept on the reading too, so a value the rows did not pick up can still be found in it."""
    _full=""
    if path.lower().endswith((".docx",".xlsx",".xlsm",".csv",".txt")):
        _full=read_label_text(path)
    rows=_field_rows(_file_rows(path),free=path.lower().endswith((".docx",".txt")))
    if not rows: raise EmptyExtract("label")
    h=rows[0]
    if _loose(h[0]) in ("field","الحقل") or (len(h)>=3 and _loose(h[1]) in ("english","en","الانجليزي","العربي","arabic","ar")):
        rows=rows[1:]
    fields={}; ing={"en":[],"ar":[]}
    for r in rows:
        if len(r)>=3: f,en,ar=r[0],r[1],r[2]
        elif len(r)==2: f,en,ar=r[0],r[1],""
        else:
            line=r[0]
            if ":" in line: f,val=line.split(":",1); f=f.strip(); en,ar=val.strip(),""
            else: continue
        f=(f or "").strip().rstrip(":").strip(); en=(en or "").strip(); ar=(ar or "").strip()
        if not f or not (en or ar): continue
        en,ar=_script_value(en,ar)
        if _is_ing(f):
            for value in (en,ar):
                if not value: continue
                import langkit as _lkv
                language=_lkv.lang_of(value)
                slot=language if language in ("ar","fr") else "en"
                ing.setdefault(slot,[]).extend(split_ing(value))
            continue
        if en and not ar and __import__("langkit").lang_of(en)=="fr": en,ar="",en
        cur=fields.get(f)
        if cur is None: fields[f]={"en":(en,1.0),"ar":(ar,1.0)}
        else:
            _taken=False
            if not cur["en"][0] and en: cur["en"]=(en,1.0); _taken=True
            if not cur["ar"][0] and ar: cur["ar"]=(ar,1.0); _taken=True
            if not _taken and (en or ar):
                # the same field name printed twice with two different values: the second one is not
                # invisible, it is a second row
                n=2
                while (f+" "+str(n)) in fields: n+=1
                fields[f+" "+str(n)]={"en":(en,1.0),"ar":(ar,1.0)}
    if not fields and not any(ing.values()): raise EmptyExtract("label")
    return {"fields":fields,"ingredients":ing,"text":_full,"reader":"قراءة مباشرة من الملف / direct file read (nothing guessed)"}
_UNIT_WORDS={"\u0634\u0647\u0648\u0631":"month","\u0634\u0647\u0631":"month","\u0627\u0634\u0647\u0631":"month","\u0623\u0634\u0647\u0631":"month","month":"month","months":"month",
"\u064a\u0648\u0645":"day","\u0627\u064a\u0627\u0645":"day","\u0623\u064a\u0627\u0645":"day","day":"day","days":"day",
"\u0633\u0646\u0647":"year","\u0633\u0646\u0629":"year","\u0633\u0646\u0648\u0627\u062a":"year","year":"year","years":"year",
"\u062c\u0645":"mass","\u062c\u0631\u0627\u0645":"mass","\u062c\u0631\u0627\u0645\u0627\u062a":"mass","g":"mass","gram":"mass","grams":"mass","\u0643\u062c\u0645":"mass","\u0643\u064a\u0644\u0648":"mass","\u0643\u064a\u0644\u0648\u062c\u0631\u0627\u0645":"mass","kg":"mass","kgs":"mass",
"\u0645\u0644":"vol","\u0645\u0644\u0644":"vol","ml":"vol","\u0644\u062a\u0631":"vol","l":"vol","liter":"vol","litre":"vol",
"\u0633\u0645":"len","cm":"len","\u0645\u0645":"len","mm":"len",
"\u0642\u0637\u0639\u0647":"pc","\u0642\u0637\u0639\u0629":"pc","\u0642\u0637\u0639":"pc","pcs":"pc","pc":"pc","piece":"pc","pieces":"pc","\u062d\u0628\u0647":"pc","\u062d\u0628\u0629":"pc"}
def _unit_of(t):
    for w in re.findall(r"[A-Za-z\u0600-\u06FF]+",t or ""):
        u=_UNIT_WORDS.get(w.strip().lower())
        if u: return u
    return ""
def _num_eq(a,b):
    """'4' and '4 شهور' are the same value: the number carries it and the unit is written on one side only. 500 g and 500 ml are not the same."""
    na=re.findall(r"\d+(?:[.,]\d+)?",a or ""); nb=re.findall(r"\d+(?:[.,]\d+)?",b or "")
    if not na or na!=nb: return False
    ua,ub=_unit_of(a),_unit_of(b)
    return not (ua and ub and ua!=ub)
def _name_of(s):
    """The ingredient name without its bracketed sub-list: '\u0645\u0631\u0628\u0649 \u0645\u0634\u0645\u0634 (\u0645\u0634\u0645\u0634\u060c \u0633\u0643\u0631)' -> '\u0645\u0631\u0628\u0649 \u0645\u0634\u0645\u0634'."""
    t=(s or "").strip()
    m=re.match(r"^([^\(\[]+?)\s*[\(\[]",t)
    return (m.group(1).strip(" \u060c,.-") if m else "")
def _fuzzy_collapse(a,b):
    """Drop the pairs that are the same word with a small spelling drift, so only real differences remain.
    Never for a token carrying a digit: numbers, E-numbers, weights, quantities and dates stay exact."""
    a=list(a); b=list(b)
    for w in list(a):
        m=_fuzzy_pair(w,b)
        if m: a.remove(w); b.remove(m)
    return a,b

_WEAK = "\u0627\u0648\u064a"          # ا و ي
def _skel(w):
    """The consonant skeleton of a word: short vowels and the weak letters dropped, hamza forms and
    ta-marbuta folded, so a spelling variant of the same word lands on one skeleton."""
    w=(w or "")
    w=re.sub(r"[\u064b-\u0652\u0670\u0640]","",w)
    for a,b in (("\u0623","\u0627"),("\u0625","\u0627"),("\u0622","\u0627"),("\u0649","\u064a"),("\u0626","\u064a"),("\u0624","\u0648"),("\u0629","\u0647")):
        w=w.replace(a,b)
    return "".join(ch for ch in w if ch not in _WEAK)

def _spell_pair(a,b):
    """True when the two words are the same word written with a spelling difference: a prefix or suffix
    relation, or a morphological variant (nakhil/nakhl, raqa'iq/raqaqat, mathun/tahun).
    Never for a token carrying a digit: numbers, E-numbers, percentages, weights, quantities and dates
    stay exact."""
    if not a or not b or a==b: return False
    if re.search(r"\d",a) or re.search(r"\d",b): return False
    if lnorm(a)==lnorm(b): return True          # the same word with a letter doubled: مائل / ممائل
    if _AR.search(a) or _AR.search(b):
        sa,sb=_skel(a),_skel(b)
        if len(sa)<2 or len(sb)<2: return False
        if sa==sb: return True
        short,long=(sa,sb) if len(sa)<=len(sb) else (sb,sa)
        if len(long)-len(short)<=1 and (long.startswith(short) or long.endswith(short)): return True
        if len(short)<3: return False
        if short[0]!=long[0]: return False
        return _dist(sa,sb)<=1
    if min(len(a),len(b))<4 or abs(len(a)-len(b))>2: return False
    short,long=(a,b) if len(a)<=len(b) else (b,a)
    if long.startswith(short) and len(short)>=4: return True
    if short[0]!=long[0]: return False
    return _dist(a,b)<=2
def _short_read(only_ref,spec_str,lab_str):
    """A reading that is materially shorter than the line it is supposed to carry, with a run of words gone
    from it: that is a read that dropped something, not a product missing an ingredient. One word gone
    (a deleted E471) is a finding and stays one; three or more words gone together, with the reading well
    short of the reference, is the reader's own gap."""
    if not only_ref: return False
    # positive evidence that the reading lost a piece of the line: a bracket group it closes but never opens
    _l=lab_str or ""
    if _l.count(")")>_l.count("(") or _l.count("]")>_l.count("[") or _l.count("}")>_l.count("{"): return True
    if len(only_ref)<3: return False
    if any(re.search(r"\d",w) for w in only_ref): return False
    swc=len([x for x in re.split(r"[\s\u060c,;]+",spec_str or "") if x])
    lwc=len([x for x in re.split(r"[\s\u060c,;]+",lab_str or "") if x])
    return bool(swc and lwc and lwc<0.85*swc)
def _gap_run(only_ref,only_lab,sw,lw):
    """True when one side simply never returned a run of words that the other side did: a read gap, not a
    finding about the product. Only when the run is at least two words, carries no digit or E-number, and
    what is left over on both sides is at most two words (spelling-level noise)."""
    for ones,other,long_side in ((only_ref,only_lab,sw),(only_lab,only_ref,lw)):
        if len(ones)<2 or any(re.search(r"\d",w) for w in ones): continue
        best=(0,0)
        for i,w in enumerate(long_side):
            if w not in set(ones): continue
            j=i
            while j+1<len(long_side) and long_side[j+1] in set(ones) and long_side[j+1]!=long_side[j]: j+=1
            if j-i+1>best[1]-best[0]: best=(i,j+1)
        run=long_side[best[0]:best[1]]
        if len(run)<2: continue
        rest=[w for w in ones if w not in set(run)]
        if len(rest)<=2 and len(other)<=2: return True
    return False
def _doc_langs(lab):
    """The languages the label itself prints, from all of its own lines. A label is one document in one or
    two languages, so the document is stronger evidence than a single short line."""
    import langkit
    vals=[]
    for _n,_d in ((lab or {}).get("fields") or {}).items():
        if isinstance(_d,dict):
            for k in ("en","ar"):
                v=_d.get(k)
                t=v[0] if isinstance(v,(list,tuple)) and v else v
                if isinstance(t,str) and t.strip(): vals.append(t)
    if isinstance((lab or {}).get("text"),str): vals.append(lab["text"])
    out=[]
    for v in vals:
        if len(str(v).split())<=2 and not any(ord(ch)>127 for ch in str(v)): continue   # no evidence in it
        for c in str(langkit.lang_of(v)).split("/"):
            c=c.strip()
            if c and c!="und" and c not in out: out.append(c)
    return out


def _label_lang(v,slot,docs=None):
    """The language of a line as printed, from its own text. The slot the reader put it in is only a hint:
    a French line read into the English slot is French. When the line is too short to tell (a bare "Lait"),
    the label's other lines decide, because the document is one language or two and nothing else."""
    import langkit
    try:
        l=langkit.lang_of(v)
    except Exception as exc:
        raise ValueError("Could not determine the language of a label field.") from exc
    known=("ar","en","fr","de","es","it","pt","nl","tr","ru","pl")
    # A short Latin line with no accent of its own ("Lait", "Cafe") carries no language evidence at all:
    # the reader's slot is not evidence either. Only the rest of the label can decide that one.
    _short=len(str(v or "").split())<=2 and not any(ord(c)>127 for c in str(v or ""))
    if l in known and not _short: return l
    docs=[d for d in (docs or []) if d in known]
    latin=[d for d in docs if d!="ar"]
    if docs:
        if len(docs)==1: return docs[0]
        if len(latin)==1 and slot!="ar": return latin[0]
        if slot in docs: return slot
    return "ar" if slot=="ar" else "en"


def compare(spec,lab):
    rows=[]
    if not isinstance(spec,dict) or not isinstance(spec.get("fields"),(list,tuple)) or not isinstance(spec.get("ingredients"),(list,tuple)):
        raise ValueError("The reference data is incomplete or invalid; read the specification again.")
    if not isinstance(lab,dict) or not isinstance(lab.get("fields") or {},dict) or not isinstance(lab.get("ingredients"),dict):
        raise ValueError("The label reading is incomplete or invalid; read the label again.")
    for _name,_values in (lab.get("fields") or {}).items():
        if not isinstance(_values,dict):
            raise ValueError("The label reading for field %s is invalid; read the label again."%_name)
    _orig=spec                     # his own notes must land on the spec the caller holds, not on the copy
    spec={**spec,"ingredients":[{"en":p,"ar":q} for i in spec["ingredients"] for p,q in _zip_ing(i)]}
    # Keep language evidence local: this function runs in concurrent Flask requests.
    _docs=_doc_langs(lab)
    # A reference may carry the same field twice, once per language (a French "Information de stockage" row
    # and an English "Storage information" row). Both name one field, so the two must not each expand into a
    # row for every language: that is what left one language of the pair matched and the other orphaned with
    # "the reference has no line in this language" while the reference plainly had it.
    _canon_langs={}; _emitted=set()
    try:
        for _f,_en,_ar in spec["fields"]:
            _ck=_ckey(_f) or _fkey(_f)
            for _slot,_val in (("en",_en),("ar",_ar)):
                if _val and str(_val).strip():
                    _canon_langs.setdefault(_ck,set()).add(_label_lang(_val,_slot,_docs))
    except Exception as exc:
        raise ValueError("Could not determine field languages for comparison.") from exc
    for f,en,ar in spec["fields"]:
        # The label decides which languages this field is compared in: the reference is only read in a
        # language the label already prints, so a language that appears only in the reference never enters
        # the report. A label that prints two languages gives two rows for the field, one per language, and
        # each side only ever meets text in its own language.
        _pairs=[]
        try:
            _target=_ckey(f)
            _candidates=[]
            for _name,_values in ((lab or {}).get("fields") or {}).items():
                if _name==f or _fkey(_name)==_fkey(f) or (_target and _ckey(_name)==_target):
                    _candidates.append((_name,_values))
            _seenl=set()
            for _name,_lfd in _candidates:
                for _slot in ("en","ar"):
                    _cell=_lfd.get(_slot) or (None,0.0)
                    _v,_c=_cell if isinstance(_cell,(tuple,list)) else (_cell,1.0)
                    if not _v: continue
                    _dl=_label_lang(_v,_slot,_docs)
                    if _dl in _seenl: continue
                    _seenl.add(_dl)
                    _sv=None
                    for _cand in (en,ar):
                        if _cand and _dl in str(_label_lang(_cand,None,_docs)).split("/"):
                            _sv=_cand; break
                    if _dl not in ("ar","en"):
                        for _cand in (en,ar):
                            if _cand and __import__("langkit").lang_of(_cand)==_dl: _sv=_cand; break
                    if _sv is None and not any(ch.isalpha() for ch in str(_v or "")):
                        # A value with no letters - a number, a date, a code - has no language of its own: the
                        # same digits printed in Arabic-Indic or in Latin are one value. Pair it with the
                        # reference line whatever script either side used, so the reference row keeps its
                        # value instead of turning into a "label only" line.
                        _sv=en or ar
                    _pairs.append((_dl,_sv,_v,_c,_name))
        except Exception as exc:
            raise ValueError("Could not match the label fields for comparison.") from exc
        if not _pairs:
            _pairs=[("en",en,None,None,f),("ar",ar,None,None,f)]
        _ck=_ckey(f) or _fkey(f)
        for lang,sv,_lv0,_lc0,*_rest in _pairs:
            if sv is None and lang in (_canon_langs.get(_ck) or ()):
                continue                       # another row of the same field carries this language
            if (_ck,lang) in _emitted:
                continue                       # this field and language are already in the table
            _emitted.add((_ck,lang))
            if sv is None:
                if _is_note_field(f):
                    continue                  # his own note is not a compared field: it gets no row
                _line_name=_rest[0] if _rest else f
                rows.append(dict(field=_line_name,lang=lang,spec="—",label=_lv0 or "—",status="Missing",
                                 note="only on the label: the reference has no line in this language",fix="",conf=_lc0))
                continue
            sv=strip_pfx(sv)
            if not sv: continue
            recl=False
            if _is_note_field(f):
                cf=_field_from_value(sv)
                if cf:
                    f=_CANON_NAME.get(cf) or f; recl=True
                    if any(_ckey(r.get("field",""))==cf and r.get("lang")==lang for r in rows): continue
            if _ckey(f)=="pieces":
                f=_PIECES_FIELD
                if any(r.get("_pieces") and r.get("lang")==lang for r in rows): continue
                lf=_lab_field(lab,f); lv=None; conf=1.0
                for kk in (lang,"en","ar"):
                    t0=lf.get(kk)
                    if t0 and t0[0]: lv=t0[0]; conf=t0[1]; break
                if not lv:
                    cl=_pieces_clause(_lab_blob(lab))
                    if cl: lv=cl; conf=1.0
                sn=_pieces_num(sv); ln=_pieces_num(lv) if lv else ""
                if not lv: st,note,fix="Missing","Not found on label",f"Add: {sv}"
                elif sn and ln and sn==ln: st,note,fix="Match","",""
                elif sn and ln: st,note,fix="Different","",f"Label should read: {sv}"
                else: st,note,fix=cmp(sv,lv,conf,lab.get('ocr',False))
                r=dict(field=f,lang=lang,spec=sv,label=lv or "\u2014",status=st,note=note,fix=fix,guess=False,conf=conf,pieces=True)
                r["_pieces"]=True
                rows.append(r); continue
            if _is_note_field(f):
                # his own note is not a field of the label: it does not belong in the comparison table.
                # It is kept aside and shown once, on its own, above the table.
                try:
                    _orig.setdefault("own_notes", []).append((f, sv))
                except Exception:
                    pass
                continue
            if f in (spec.get("unclear_fields") or ()):
                rows.append(dict(field=f,lang=lang,spec=sv,label="",status="Unreadable",note="the spec line could not be read clearly, so it was not compared",fix="Upload the spec again, or the original Excel/CSV/PDF",guess=False,conf=None,specside=True)); continue
            lf=_lab_field(lab,f)
            if _lv0 is not None: lv,conf=_lv0,_lc0
            else: lv,conf=lf.get(lang,(None,0.0))
            if not lv and (recl or lab.get("text")):
                _cands=[_as_text(lab.get("text")),_as_text((lab.get("ingredients") or {}).get("ar")),_as_text((lab.get("ingredients") or {}).get("en"))]
                for _v in (lab.get("fields") or {}).values():
                    if isinstance(_v,dict):
                        for _l in ("ar","en"):
                            _t=_v.get(_l)
                            _cands.append(_as_text(_t[0]) if isinstance(_t,(list,tuple)) and _t else _as_text(_t))
                    else:
                        _cands.append(_as_text(_v))
                _ls=_loose(sv)
                for _can in _cands:
                    if not _can: continue
                    _lc=_loose(_can)
                    if _ls and _ls in _lc: lv=_can; conf=0.8; break    # the label's own text, never the spec's
                    if _ls and _lc and _lc in _ls: lv=_can; conf=1.0; break
                if not lv:
                    _blob=" ".join(_cands); _nums=re.findall(r"\d+",sv)
                    if len(_nums)>=2:
                        _m=re.search(r"\D{0,8}".join(re.escape(_n) for _n in _nums),_blob)
                        if _m: lv=_m.group(0).strip(" :|\u2022-"); conf=1.0
            if not lv:
                other="ar" if lang=="en" else "en"
                ov,oc=lf.get(other,(None,0.0))
                if ov and (bool(_AR.search(sv))==bool(_AR.search(ov)) or _num_eq(sv,ov)): lv,conf=ov,oc
            lvd=lv
            lv=strip_pfx(lv) if lv else lv      # the same prefix strip on both sides, so 'Allergens: x' meets 'x'
            st,note,fix=cmp(sv,lv,conf,lab.get('ocr',False))
            guess=False
            if st=="Unreadable": lv=""   # a line that was not read is never shown as a reading
            if st=="Different" and lv:
                _k,_why=_value_cmp(sv,lv)
                if _k=="same": st,note,fix="Match",(_why or "same value, the label adds words"),""
                elif _k=="material": note=_why
            if st=="Different" and lv and lab.get("text"):
                # The reference's whole wording is printed on the label, word for word, on a line next to the one
                # placed under this field: one side attached that line to the field above it and the other did not.
                # The label does say it, so this is not a difference.
                _ls=_loose(sv); _lt=_loose(_as_text(lab.get("text")))
                if len(_ls)>=12 and _ls in _lt:
                    st,note,fix="Match","the label prints this wording, on a neighbouring line",""
            if st=="Different" and lv and _num_eq(sv,lv):
                st,note,fix="Match","same value, the unit is only written on one side",""
            if st=="Different":
                a=re.findall(r"[\d.]+|[^\d.\s]+",norm(sv)); b=re.findall(r"[\d.]+|[^\d.\s]+",norm(lv))
                if a and b and re.match(r'[\d.]+$',a[0]) and a[0]==b[0] and a[-1]!=b[-1]: note=f"Same number, different unit: spec {a[-1]}, label {b[-1]}"
            rows.append(dict(field=f,lang=lang,spec=sv,label=lvd or "—",status=st,note=note,fix=fix,guess=guess,conf=conf))
    # origin cross-language
    o=_lab_field(lab,next((f for f,_,_ in spec["fields"] if "origin" in f.lower() or "منشأ" in f),""))
    if o.get("en") and o.get("ar") and o["ar"][1] is not None and o["ar"][1]>=.6 and o["en"][1]>=.6 and o["en"][0] and o["ar"][0]:
        e="egypt" in o["en"][0].lower(); a="مصر" in o["ar"][0]
        if e!=a and __import__("langkit").lang_of(o["ar"][0])=="ar":
            for r in rows:
                if "origin" in r["field"].lower() and r.get("lang")=="ar": r["note"]=f"English and Arabic origin lines disagree (EN: {o['en'][0]}, AR: {o['ar'][0]})"
    pairs=spec["ingredients"]
    if pairs:
        _lab_langs=[_l for _l in ("en","ar","fr") if any((x or "").strip() for x in (lab["ingredients"].get(_l) or []))]
        for lang in ("en","ar","fr"):
            s_parts=[(p.get(lang) or "").strip() for p in pairs if (p.get(lang) or "").strip()]
            if not s_parts: continue
            if _lab_langs and lang not in _lab_langs: continue     # the label does not print this language
            labl=lab["ingredients"].get(lang,[])
            spec_str="\u060c ".join(s_parts)
            lab_str="\u060c ".join((x or "").strip() for x in labl if (x or "").strip())
            if lang=="ar" and lab.get("arabic_read") is False:
                st,note,fix=cmp(spec_str,None,None)
                rows.append(dict(field="Ingredients",lang=lang,spec=spec_str,label="\u2014",status=st,note=note,fix=fix,guess=False,conf=None))
                continue
            spec_str=_strip_pack(spec_str); lab_str=_strip_pack(lab_str)
            sw=_words(spec_str); lw=_words(lab_str)
            sset,lset=set(sw),set(lw)
            # every pass the reader made is a witness: a word is on the label when ANY pass saw it, and it is
            # only absent when no pass did. One pass dropping a chunk is not the product missing it.
            _alt=set()
            for _a in (((lab.get("alt_ings") or {}).get(lang)) or []):
                try: _alt.update(_words(_strip_pack(_a)))
                except Exception: pass
            lset=lset|_alt
            # words the two independent readings did not agree on are refused: they are unread, never a
            # difference, so they are taken off both sides before anything is compared.
            _ref=set()
            for _w in (lab.get("refused_words") or []):
                try:
                    for _x in _words(_strip_pack(str(_w))): _ref.add(_x)
                except Exception: pass
            if _ref:
                sw=[w for w in sw if w not in _ref]; sset=set(sw)
                lw=[w for w in lw if w not in _ref]; lset=set(lw)|_alt
                sblob="".join(sw); lblob="".join(lw)+"".join(sorted(_alt))
            # a word is only absent when it is nowhere in the other line: not as a token, and not inside a longer
            # word either. A fragment such as 'مالت' out of 'مالتوديكسترين', or a code whose brackets and commas
            # were cut, is present, not missing.
            sblob="".join(sw); lblob="".join(lw)+"".join(sorted(_alt))
            def _present(w,tokens,blob):
                if w in tokens: return True
                if len(w)>=3 and w in blob: return True                  # inside a longer word of the other line
                return len(w)>=5 and any(len(t)>=3 and t in w for t in tokens)   # a long word that grew a tail (دقيقون/دقيق)
            # a word no reading kept, but that a reading came close to, is a word the photo did not give:
            # it is unread, never a difference. Nothing unread may enter a difference list.
            _reads=[]
            for _a in (((lab.get("alt_ings") or {}).get(lang)) or []):
                try:
                    _rs=set(_words(_strip_pack(_a)))
                    if _rs and _rs not in _reads: _reads.append(_rs)
                except Exception: pass
            if lset and lset not in _reads: _reads.append(lset)
            def _near(w):
                if len(w)<3: return False
                for _r in _reads:
                    for _t in _r:
                        if _t==w: continue
                        if len(_t)>=3 and (w.startswith(_t) or _t.startswith(w)) and abs(len(w)-len(_t))<=2: return True
                        if _spell_pair(w,_t): return True
                return False
            only_lab=[]; only_ref=[]; unread=[]; review=[]; sep_diff=False
            for w in lw:
                if not _present(w,sset,sblob) and w not in only_lab: only_lab.append(w)
            # when the two readings disagreed anywhere on this line, a word the label did not produce is not
            # evidence that the product dropped it: it goes to manual review with the crop, never to a missing
            # list. Only a line both readings produced cleanly may assert an absence.
            _ambig=bool(_ref)
            for w in sw:
                if _present(w,lset,lblob): continue
                if _near(w):
                    if w not in unread: unread.append(w)
                elif _ambig:
                    if w not in review: review.append(w)
                elif w not in only_ref: only_ref.append(w)
            _ref_all=only_ref+review     # what the label did not produce, asserted or ambiguous: the noise tests see both
            # a word one letter away from a word the label does have is a spelling difference, not a miss
            spell=[]
            if only_ref and lset:
                _rest=[]
                for w in only_ref:
                    if re.search(r"\d",w): _rest.append(w); continue
                    cand=next((t for t in sorted(lset) if t and t!=w and abs(len(t)-len(w))<=1 and (t in w or w in t) and not re.search(r"\d",t)),None)
                    if cand is None: _rest.append(w)
                    else: spell.append((w,cand))
                only_ref=_rest
            if only_lab or only_ref:
                only_ref,only_lab=_fuzzy_collapse(only_ref,only_lab)
            if only_lab and only_ref:
                _rest=[]
                for w in only_ref:
                    m=next((x for x in only_lab if _spell_pair(w,x)),None)
                    if m is None: _rest.append(w)
                    else:
                        spell.append((w,m)); only_lab.remove(m)
                only_ref=_rest
            if not only_lab and not only_ref and not spell and review:
                st="Review"
                note="the label reads these words differently, so their absence is not proven - check them by eye: "+", ".join(review[:12])+((" +%d more"%(len(review)-12)) if len(review)>12 else "")
                fix=""
            elif not only_lab and not only_ref and not spell:
                # The words are all there. A list is also its separators: a comma that went missing merges two
                # ingredients into one, which is a difference on the printed line even though every word survived.
                _ns=len(re.findall(r"[\u060c,;]",spec_str)); _nl=len(re.findall(r"[\u060c,;]",lab_str))
                if _ns!=_nl:
                    st="Different"; sep_diff=True
                    note="a separator is missing or added: the reference has %d, the label has %d" % (_ns,_nl)
                    fix=""
                else:
                    st,note,fix="Match","",""
            elif not only_lab and not only_ref:
                st="Spelling"
                note="spelling only (reference/label): "+", ".join("%s/%s"%(a,b) for a,b in spell[:12])+((" +%d more"%(len(spell)-12)) if len(spell)>12 else "")
                fix=""
            elif _gap_run(_ref_all,only_lab,sw,lw):
                st="Unreadable"; note="the label line could not be read, so it was not compared"; fix="Upload the label again, or a sharper photo of this line"
            elif (len(_ref_all)>=3 and len(only_lab)>=3) or (len(unread)>=2 and not _ref_all):
                # words missing from the label AND words on the label that belong to nothing: a reading this
                # noisy is a photograph that did not carry the print, not a list of findings about the product
                st="Unreadable"; note="part of this line could not be read with confidence, so it was not compared"; fix="Take the photo again: fill the frame with the label, straight on, no flash"
            elif _short_read(_ref_all,spec_str,lab_str):
                st="Unreadable"; note="part of the label line could not be read, so it was not compared"; fix="Take the photo again: fill the frame with the label, no flash"
            elif (len(only_ref)==1 and len(only_lab)==1 and len(_ref_all)<=3
                  and not re.search(r"[\u060c,;]", spec_str or "") and not re.search(r"[\u060c,;]", lab_str or "")):
                # One word on each side and nothing else: the two sides name the same field with different
                # values (6 months against 7 months). That is the difference he is hunting, not a reading
                # failure and not a question for him. It is still never reported from one read: needs_second
                # sends it through the confirmation the app already runs.
                st="Different"
                note="the reference says %s, the label says %s" % (only_ref[0], only_lab[0])
                fix=""
                needs_second=True
            else:
                st="Review"; bits=[]
                _swc=len([x for x in re.split(r"[\s\u060c,;]+",spec_str or "") if x])
                _lwc=len([x for x in re.split(r"[\s\u060c,;]+",lab_str or "") if x])
                # a shorter reference list is context, not a verdict: saying the extra words are "missing from the
                # reference" is the same categorical claim the candidate lists avoid, so it is not said at all.
                def _lst(v):
                    more=len(v)-12
                    return ", ".join(v[:12])+(" +%d more"%more if more>0 else "")
                # neither list is a finding: a photo reading cannot prove a word is absent, so the words are
                # put up as candidates for a person to check, never as "extra" or "missing".
                if only_lab: bits.append("words the label read that the reference does not contain - not proven extra (manual review): "+_lst(only_lab))
                if only_ref: bits.append("reference words the label did not produce - not proven missing (manual review): "+_lst(only_ref))
                if spell: bits.append("spelling differences: "+", ".join("%s/%s"%(a,b) for a,b in spell[:12])+((" +%d more"%(len(spell)-12)) if len(spell)>12 else ""))
                if review: bits.append("words the label reads differently, so their absence is not proven (manual review): "+_lst(review))
                note=" | ".join(bits); fix=""
            _chip_src=" ".join(str(x) for x in (labl or []) if str(x).strip()) or spec_str.replace("\u060c",",")
            _rlang=_label_lang(_chip_src,lang,_docs)   # the chip names the language the line is printed in
            rows.append(dict(field="Ingredients",lang=_rlang,spec=spec_str,label=lab_str or "\u2014",status=st,note=note,fix=fix,guess=False,conf=1.0,hl_ref=only_ref,hl_lab=only_lab,spell=[list(x) for x in spell],review_words=(only_lab+only_ref+review),sep_diff=sep_diff))
    return rows

def ref_warning(spec, lab):
    """Reasons the REFERENCE side looks damaged, so the reader can say so instead of showing noise.
    Returns codes: 'unclosed_bracket', 'cut:<tail>', 'count:<ref>:<label>'. Empty when it looks healthy."""
    out=[]
    for lang in ("ar","en"):
        s_parts=[(p.get(lang) or "").strip() for p in (spec.get("ingredients") or []) if (p.get(lang) or "").strip()]
        if not s_parts: continue
        sv=" ".join(s_parts)
        lv=" ".join((lab.get("ingredients",{}) or {}).get(lang) or [])
        if not lv: continue
        if sv.count("(")+sv.count("[")+sv.count("{") > sv.count(")")+sv.count("]")+sv.count("}"):
            out.append("unclosed_bracket")
        tail=[x for x in re.split(r"[\s\u060c,]+",sv.strip()) if x]
        if tail and len(tail[-1])<=2 and len(sv)>25: out.append("cut:"+tail[-1])
        na=len(split_ing(sv)); nb=len(split_ing(lv))
        if nb>=6 and na+3<=nb: out.append("count:%d:%d"%(na,nb))
    seen=set(); uniq=[]
    for x in out:
        if x in seen: continue
        seen.add(x); uniq.append(x)
    return uniq

_STRIP_CHARS = "()[]{}\u3008\u3009<>\u00ab\u00bb\"'\u2018\u2019\u201c\u201d.,\u060c;\u061b:!?\u061f-\u2013\u2014_/\\|\u2022*+=~^%$#@&\u2026"
_INVIS = re.compile("[\u200b-\u200f\u061c\u202a-\u202e\u2066-\u2069\ufeff\u0640]")
def _wnorm(w):
    """One word, spelled one way: alef in any form -> bare alef, hamza dropped, ta marbuta -> ha,
    alef maqsura -> ya, diacritics dropped. Repeated letters are left alone. Digits stay exact."""
    import langkit
    return langkit.word(w)
def _words(s):
    """The words of a line, structure thrown away first: brackets of every kind, commas, stops, colons,
    dashes, tatweel and the RTL marks are separators, never content. E-numbers survive as one exact token."""
    t=(s or "").translate(AD)
    t=_INVIS.sub("",t)
    t=re.sub(r"[eE]\s*[-\u2013\u2014]?\s*(\d{3,4})|(?<![eE\d])(\d{3,4})\s*[-\u2013\u2014]?\s*[eE](?![a-zA-Z\u0621-\u064a])",lambda m:" E"+(m.group(1) or m.group(2))+" ",t)
    t=re.sub(r"^[^:\n]{1,20}:\s*","",t)
    for ch in _STRIP_CHARS:
        t=t.replace(ch," ")
    return [x for x in (_wnorm(w) for w in t.split()) if x]

# ---------- local free reader: EasyOCR (Arabic + English, no key, no internet at run time after first model download) ----------
import difflib, unicodedata
def lnorm(s):
    s=unicodedata.normalize("NFKD",(s or "").translate(AD))
    s="".join(c for c in s if not unicodedata.combining(c))
    s=re.sub(r"[ـ\s\.\,،:;()\[\]%٪\-]","",s).lower()
    s=s.replace("أ","ا").replace("إ","ا").replace("آ","ا").replace("ى","ي").replace("ة","ه")
    return re.sub(r"(.)\1+",r"\1",s)
_EO=None
def _eo():
    global _EO
    import easyocr
    if _EO is None: _EO=easyocr.Reader(["ar","en"],gpu=False,verbose=False)
    return _EO
def _segs_v1(img_path):
    res=_eo().readtext(img_path)
    items=sorted([(sum(p[1] for p in b)/4,sum(p[0] for p in b)/4,t,c) for b,t,c in res])
    rows=[]
    for y,x,t,c in items:
        if rows and abs(rows[-1][0]-y)<18: rows[-1][1].append((x,t,c))
        else: rows.append([y,[(x,t,c)]])
    AR=re.compile(r"[\u0600-\u06FF]")
    segs=[]   # (lang, text, conf)
    for y,its in rows:
        en=[i for i in sorted(its) if not AR.search(i[1]) or re.search(r"[A-Za-z]{3}",i[1])]
        ar=[i for i in sorted(its,reverse=True) if AR.search(i[1]) and not re.search(r"[A-Za-z]{3}",i[1])]
        if en: segs.append(("en"," ".join(i[1] for i in en),min(i[2] for i in en)))
        if ar: segs.append(("ar"," ".join(i[1] for i in ar),min(i[2] for i in ar)))
    return segs
def _build(segs,spec,reader):
    AR=re.compile(r"[\u0600-\u06FF]")
    def strip(t): return re.sub(r"^[^:]{1,25}:\s*","",t).strip() if ":" in t else t
    fields={}
    for f,en,ar in spec["fields"]:
        fields[f]={}
        for lang,sv in (("en",en),("ar",ar)):
            cands=[(difflib.SequenceMatcher(None,lnorm(strip(t)),lnorm(sv)).ratio(),strip(t),c) for l,t,c in segs if l==lang]
            best=max(cands,default=(0,None,0))
            fields[f][lang]=(best[1],best[2]) if best[0]>=.5 else (None,1.0)
            if best[0]>=.5 and best[0]<.999 and lnorm(best[1])==lnorm(sv): fields[f][lang]=(sv,best[2])
    ing={"en":[],"ar":[]}
    for l,t,c in segs:
        if l=="en" and t.lower().startswith("ingredients"): ing["en"]=[x.strip() for x in re.split(r",\s*(?![^()]*\))",t.split(":",1)[-1].strip())]
        if l=="ar" and "المكونات" in t: ing["ar"]=[x.strip() for x in re.split(r"[،,.]\s*(?![^()]*\))",strip(t)) if x.strip()]
    def present(sv,line):
        a=lnorm(sv); b=lnorm(line)
        if a in b: return True
        L=len(a); return any(difflib.SequenceMatcher(None,a,b[i:i+L+2]).ratio()>=.85 for i in range(0,max(1,len(b)-L+3)))
    for lang in ("en","ar"):
        line=next((t for l,t,c in segs if l==lang and (t.lower().startswith("ingredients") or "المكونات" in t)),"")
        if line: ing[lang]=[i[lang] for i in spec["ingredients"] if i[lang] and present(i[lang],strip(line))]
    return {"fields":fields,"ingredients":ing,"ocr":True,"reader":reader,"segs":segs}

def read_easyocr(img_path, spec):
    return _build(_segs_v1(img_path),spec,"EasyOCR local (single pass)")
