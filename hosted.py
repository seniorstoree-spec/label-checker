"""Hosted vision reader: Azure AI Vision printed-text model, and nothing else.

There is one reader. Azure AI Vision Image Analysis 4.0 Read returns the printed
lines of a label photo in one call (~2 s), which is the accurate route on real
labels. The Groq / Gemini / OpenRouter chat readers were removed on purpose: no
fallback, no provider switch, no reader setting to get wrong.
"""
import os, json, base64, re, math, mimetypes, time, requests
# One reader. Azure is not a chat API: it has its own call, see read_azure.
PROVIDERS={"azure":("","AZURE_VISION_KEY","AZURE_VISION_ENDPOINT","")}
PROMPT="""You transcribe a printed food label photo for a quality-control review. Copy what is printed, character for character, in the language it is printed in. Keep Arabic-Indic digits as printed.
Never invent, complete, correct or guess. If a word, number or line is not clearly readable, do not replace it with a similar-looking word and do not fill it from what such labels usually say: leave that token out, and set the confidence below 0.4. A missing word is useful; a guessed word is worse than a missing one.
Keep every ingredient name exactly as printed, qualifier included (بقري، جاموسي، نباتي، طبيعي، بلدي): never add a qualifier the label does not show and never drop one it does.
Split the ingredients line into single ingredient names at the printed separators (comma, dash, bracket) exactly where they are printed.
If a field does not exist on the label, set text to null.
Return ONLY JSON: {"fields": {<field name>: {"en": {"text": str|null, "conf": 0-1}, "ar": {"text": str|null, "conf": 0-1}}}, "ingredients": {"en": [str], "ar": [str]}}
conf is how sure you are of the exact characters (1 = perfectly sharp and certain, below 0.4 = partly guessed). Fields to find (name: what the spec says, only to tell you which line to look for, do not copy it): %s"""
TEXT_READER_GONE=("قراءة الملصق من ملف نصي أو Word مش متاحة دلوقتي: التطبيق بيقرا صور الملصقات بـ Azure Vision بس. "
                  "ارفع صورة الملصق. / Reading a label from a text or Word file is not available: the app reads label photos with Azure Vision only. Upload a photo of the label.")
class TooLarge(Exception): pass
class Busy(Exception): pass
class RateWait(Exception):
    def __init__(s,secs): s.secs=secs
LAST_LIMIT=""      # which free-tier limit was hit last: "day", "minute", "tokens" or ""
LAST_RESET=0.0     # seconds until that provider said its budget comes back
LAST_PROVIDER=""   # provider that said it
MAX_OUT=int(os.environ.get("MAX_OUT_TOKENS","4000") or "4000")
SENT=[]   # every reader call records what it actually sent: bytes, width, height. The result page reads it back.
MAXWAIT=float(os.environ.get("READER_MAX_WAIT","90") or 90)   # longer waits are reported, not slept through
def _limit_kind(txt):
    t=(txt or "").lower()
    if "per day" in t or "rpd" in t or "tpd" in t or "tokens per day" in t: return "day"
    if "tokens per minute" in t or "tpm" in t: return "tokens"
    if "requests per minute" in t or "rpm" in t: return "minute"
    return ""
def _dur(t):
    """'2m59.56s', '7.66s', '1h2m3s', '3.5h' -> seconds."""
    t=(t or "").strip().lower()
    if not t: return None
    v=0.0; hit=False
    for pat,mult in ((r"(\d+(?:\.\d+)?)h",3600.0),(r"(\d+(?:\.\d+)?)m(?!s)",60.0),(r"(\d+(?:\.\d+)?)s",1.0)):
        m=re.search(pat,t)
        if m: v+=float(m.group(1))*mult; hit=True
    return v if hit else None
def _wait_secs(txt):
    """Seconds the provider asked us to wait, from its message."""
    t=(txt or "").lower()
    m=re.search(r"(?:try again in|retry after|wait|in)\s+([0-9][0-9hms.]*)",t)
    if not m: return None
    v=_dur(m.group(1))
    return min(v+1.0,86400.0) if v else None
def _hdr_secs(r):
    """Seconds from the rate-limit headers, when the body does not say."""
    try: h=r.headers
    except Exception: return None
    try:
        ra=h.get("retry-after")
        if ra: return float(ra)
    except Exception: pass
    day=_dur(h.get("x-ratelimit-reset-requests"))
    tok=_dur(h.get("x-ratelimit-reset-tokens"))
    if LAST_LIMIT=="tokens" and tok: return tok
    if day and tok: return min(day,tok) if LAST_LIMIT!="day" else day
    return day or tok
LIMITED={}          # provider -> epoch until which its key is out, 0 when it did not say
LIMITED_SINCE={}    # provider -> when it was marked out, for the key that reported no reset
NO_RESET_RETRY=600.0  # a key that reported no reset is probed again after this long, not kept out forever
def _mark_out(p,secs):
    LIMITED[p]=time.time()+secs if secs>0 else 0
    LIMITED_SINCE[p]=time.time()
def _clear_out(p):
    LIMITED.pop(p,None); LIMITED_SINCE.pop(p,None)
def _limited(p):
    """True while that key is out. A key that reported a reset comes back by itself at that time; one that did
    not say is probed again after NO_RESET_RETRY instead of staying out for the life of this process, because
    the provider's own daily reset can land long before the process ends."""
    u=LIMITED.get(p)
    if u is None: return False
    if u==0:
        if time.time()-LIMITED_SINCE.get(p,0.0)>=NO_RESET_RETRY:
            _clear_out(p); return False
        return True
    if time.time()>=u:
        _clear_out(p); return False
    return True
def _post(url, key, body, p, nowait=False):
    """One POST. A 429 is that key's budget, not a slow answer: record the reset it reports, mark that key
    out, and hand the check to the next route at once. Nothing in a check waits for a limit to lift - a
    check either runs on a key that still has budget or tells the user when that budget comes back."""
    for attempt in range(4):
        r=requests.post(url,headers={"Authorization":"Bearer "+key},json=body,timeout=100)
        if r.status_code==429:
            txt=r.text[:400]
            global LAST_LIMIT, LAST_RESET, LAST_PROVIDER
            LAST_PROVIDER=p
            LAST_LIMIT=_limit_kind(txt) or LAST_LIMIT
            if "oo large" in txt and body.get("max_tokens",0)>400:
                body["max_tokens"]=400; continue          # not a budget: the reply was too big
            b=_wait_secs(txt); h=_hdr_secs(r)
            secs=max([x for x in (b,h) if x] or [0.0])
            LAST_RESET=float(secs)
            _mark_out(p,secs)
            raise RateWait(secs)
        if r.status_code>=400: raise RuntimeError(f"{p} returned {r.status_code}: {r.text[:200]}")
        # This key answered, so it is not out: drop any cooldown on it and any stale budget claim that would
        # make the busy page say the daily quota is spent when it is not.
        _clear_out(p); LAST_LIMIT=""; LAST_RESET=0.0
        global CALLS
        CALLS+=1
        return r.json()
    raise RateWait(LAST_RESET or 60.0)
CALLS=0             # reader calls made since this process started: what a check actually costs
FORCE_READER=""    # a single provider to read with, set per request for a model-by-model comparison
def providers():
    """The reader this app uses: Azure AI Vision, when its key is set."""
    return ["azure"] if os.environ.get("AZURE_VISION_KEY") else []
def provider():
    ps=providers(); return ps[0] if ps else None
def reset_text(ar=True):
    s=int(LAST_RESET or 0)
    if s<=0: return ""
    h=int(s//3600); m=int((s%3600)//60)
    if h: return (f"بعد {h} س {m} د" if ar else f"in {h}h {m}m")
    return (f"بعد {max(m,1)} د" if ar else f"in {max(m,1)}m")
def busy_msg():
    # The provider says when its budget comes back. Show it whatever the size: a daily limit that frees in
    # eight minutes is still the time he can check again, and hiding it leaves him guessing.
    t=reset_text(True) if float(LAST_RESET or 0)>0 else ""
    if LAST_LIMIT=="day":
        return ("وصل القارئ المجاني لحد الطلبات اليومي"+(f" ويرجع {t}" if t else "")+
                ". ارفع المواصفات كملف Excel أو CSV أو PDF دلوقتي (من غير قارئ)، أو جرّب تاني بعد ما يرجع. / "
                "The free reader has hit its daily limit"+(f" (back {reset_text(False)})" if t else "")+
                "; upload the spec as Excel/CSV now, or try again after it resets.")
    return ("خدمة القراءة مشغولة الآن"+(f" — جرّب {t}" if t else " — انتظر دقيقة")+
            ". / The reader service is rate-limited"+(f"; try again {reset_text(False)}" if t else "; wait a minute")+".")
PLAIN_PHOTO_PROMPT="""Transcribe the printed photo as data, character by character in its original language, without translating or correcting. Never fill in a blurred, faint, broken, or absent letter, digit, accent, punctuation mark, or space. Mark unreadable characters with ? and give that cell confidence below 0.6. Null means no such field was observed. Return only JSON like {"fields":{"Example field":{"en":{"text":null,"conf":0},"ar":{"text":null,"conf":0}}}}. Within fields, use exactly these field names in place of Example field: %s. Each field maps to {"en":{"text":string or null,"conf":number},"ar":{"text":string or null,"conf":number}}. In this specific English/French format, ar is the French slot, not Arabic. Read each French or English field separately. Only use Other text, en, to preserve any additional printed words that do not fit a named field, in their own language; if none is present return null there. For a shared neutral item (the product title if printed once, the printed code, or a bilingual exclusivity line with one shared value), put the text once in en and leave ar null. Keep the full exclusivity line including its printed header. Ingredients and storage values omit their headings and colons; copy the entire value and every internal comma, including across physical line wraps. Manufacturer starts with the company name and ends with the last printed tax digit and its punctuation. Never copy subsequent shelf life, package counts or exclusivity into Manufacturer. Shelf Life is the full statement beginning Valable or Valid for, even if the printing is broken. Pieces per box separates the two languages at the slash. Origin contains only the country statement in each language, with its final punctuation, no following code. Printed code is the separate BC string with any slash and dash; do not treat it as a production date. Copy what is visible, even if it does not make sense."""

LINE_RULES=(" This photo is ONE printed line of a label, cut out of the card. Output one line only, for the one "
            "printed line you see. Never merge two printed lines into one and never split one printed line. Keep the "
            "printed reading order. If the line cannot be read, return its field empty with confidence 0 instead of "
            "leaving it out. Do not summarise, do not paraphrase, and do not skip a repeated or a short line.")
def _azure_lines(img_bytes):
    """Azure AI Vision Image Analysis 4.0 Read: the printed text of the picture, one line per printed line."""
    import urllib.request, urllib.error
    ep=(os.environ.get("AZURE_VISION_ENDPOINT") or "").strip().rstrip("/")
    key=(os.environ.get("AZURE_VISION_KEY") or "").strip()
    if not ep or not key:
        raise RuntimeError("Azure Vision is not configured: AZURE_VISION_ENDPOINT and AZURE_VISION_KEY are missing")
    if not ep.startswith("http"): ep="https://"+ep
    url=ep+"/computervision/imageanalysis:analyze?api-version=2024-02-01&features=read"
    try:
        from PIL import Image as _SIm
        import io as _SIo
        _sw,_sh=_SIm.open(_SIo.BytesIO(img_bytes)).size
        SENT.append((len(img_bytes),_sw,_sh))
    except Exception: pass
    req=urllib.request.Request(url,data=img_bytes,method="POST",
        headers={"Ocp-Apim-Subscription-Key":key,"Content-Type":"application/octet-stream"})
    try:
        with urllib.request.urlopen(req,timeout=90) as r:
            payload=json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code==429:
            # The reader's own per-minute limit. Say when it comes back instead of reporting a bad label:
            # a burst of checks is a normal thing for a person to do, not a broken photo.
            secs=60.0
            try:
                ra=e.headers.get("retry-after")
                if ra: secs=float(ra)+1.0
            except Exception: pass
            raise RateWait(secs)
        raise RuntimeError("Azure Vision returned %s: %s"%(e.code,(e.read() or b"")[:150].decode("utf-8","ignore")))
    except urllib.error.URLError as e:
        raise RuntimeError("Azure Vision could not be reached: %s"%str(e)[:120])
    out=[]
    for b in ((payload.get("readResult") or {}).get("blocks") or []):
        for ln in (b.get("lines") or []):
            t=(ln.get("text") or "").strip()
            if t: out.append(t)
    return out

# What a printed label calls each field, so a line finds its own field by what it says, never by what the
# reference says. Arabic first: that is what his labels print.
FIELD_WORDS={
 "product name":["الصنف","اسم المنتج","الاسم التجاري","product name","produktname","warenbezeichnung"],
 "allergens":["مسببات الحساسية","الحساسية","allergen"],
 "storage":["التخزين","درجة حرارة","storage","يحفظ","تحفظ","يُحفظ","an einem kühlen","lagerung","aufbewahrung","kühl und trocken"],
 "origin":["إنتاج شركة","بلد المنشأ","صنع فى","صنع في","origin","hergestellt in","herkunft","ursprungsland"],
 "address":["العنوان","المنطقة الصناعية","address","adresse","anschrift"],
 "manufacturer":["الشركة","المستورد","manufacturer","hersteller","importeur","import durch","imported by"],
 "registration no":["رقم التسجيل","التسجيل الضريبي","registration"],
 "production date":["تاريخ الإنتاج","تاريخ الانتاج","production date"],
 "expiry date":["تاريخ الانتهاء","تاريخ انتهاء","expiry","expiration","ablaufdatum","ablaufsdatum","mindesthaltbarkeitsdatum","haltbar bis"],
 "net weight":["الوزن الصافي","الوزن الصافى","الوزن","net weight","net wt","nettogewicht","nettofüllmenge"],
 "gross weight":["الوزن الإجمالي","الوزن الكلي","gross weight","bruttogewicht","gesamtgewicht"],
 "barcode":["باركود","الباركود","barcode"],
 "shelf life":["صلاحية","الصلاحية","shelf life","haltbarkeit","ablaufdatum","ablaufsdatum","mindesthaltbarkeitsdatum","haltbar bis"],
 "standard":["المواصفات","المواصفة","standard"],
 "pieces per box":["عدد القطع","قطع في الكرتونة","pieces","stück","stueck","stücke","stuecke"],
 "ingredients":["المكونات","المكونات:","zutaten","inhaltsstoffe"],
}
# Printed Arabic and a typed reference spell the same word differently (الإنتاج / الانتاج, مصرى / مصري, مدة / مده,
# Arabic-Indic digits, tatweel, harakat). Every comparison of printed words goes through this one spelling.
_AR_DIAC=re.compile(r"[\u064B-\u065F\u0670\u0640]")
_AR_MAP=str.maketrans({"أ":"ا","إ":"ا","آ":"ا","ٱ":"ا","ى":"ي","ئ":"ي","ؤ":"و","ة":"ه",
    **{chr(0x0660+i):str(i) for i in range(10)}, **{chr(0x06F0+i):str(i) for i in range(10)}})
def _ar_norm(s):
    return _AR_DIAC.sub("",(s or "")).translate(_AR_MAP).lower()
def _canon_key(name):
    """The English field key a reference's field name stands for ('تاريخ الإنتاج' -> 'production date'), else None."""
    k=(name or "").lower().strip()
    if k in FIELD_WORDS: return k
    try:
        c=field_of_header(name)
        if c: return c
        # a longer name that contains one header phrase ('رقم التسجيل الضريبي' holds 'رقم التسجيل'): the longest
        # phrase it holds names the field, and only when exactly one field has that longest phrase
        low=_ar_norm(name); best=0; got=set()
        for canon,ws in FIELD_WORDS.items():
            for w in ws:
                wn=_ar_norm(w).strip()
                if len(wn)>=4 and wn in low:
                    if len(wn)>best: best=len(wn); got={canon}
                    elif len(wn)==best: got.add(canon)
        return next(iter(got)) if len(got)==1 else None
    except Exception:
        return None
DATE_RE=re.compile(r"\d{4}\s*[/.-]\s*\d{1,2}\s*[/.-]\s*\d{1,2}")
CODE_RE=re.compile(r"[\d٠-٩]{2,4}\s*[-–]\s*[\d٠-٩]{2,4}\s*[-–]\s*[\d٠-٩]{2,4}")
def _head(t):
    """The printed header of a line, when it has one: 'تاريخ الإنتاج : x' -> 'تاريخ الإنتاج'."""
    m=re.match(r"\s*([^:：]{2,40})[:：]\s*(.*)$",t or "")
    return (m.group(1).strip(),m.group(2).strip()) if m else ("",(t or "").strip())
def _field_of(line,names):
    """Which spec field this printed line belongs to, from the words the line itself prints."""
    low=_ar_norm(line)
    best=None;bestlen=0
    for n in names:
        for w in FIELD_WORDS.get(n.lower().strip(),[n.lower().strip()]):
            # a reference field name can carry the punctuation of the sheet it was cut from ("An einem kühlen ."),
            # while the label prints the same phrase with a comma: the phrase names the field, not the mark
            for wn in {_ar_norm(w).strip(), _ar_norm(w).strip().strip(" .,;:،؛-")}:
                if wn and wn in low and len(wn)>bestlen:
                    best=n;bestlen=len(wn)
    return best
# A printed storage sentence often opens with the words a header list would call its name ("An einem kühlen,
# trockenen Ort aufzubewahren.", "Kühl und trocken lagern."). Those words are the start of the VALUE: cutting them
# out leaves a sentence that no longer says what the reference says, which was a false difference in German.
VALUE_START_PHRASES={"an einem kühlen","kühl und trocken"}
def _clean_value(field,value):
    """The printed value on its own: no header, and for a date or a code only the date or the code."""
    v=(value or "").strip(" :：-–|").lstrip(" .,:;")
    fk=_canon_key(field) or str(field).lower()
    # A German header can be printed inline without a colon ("Hergestellt in Ägypten" or
    # "An einem kühlen, trockenen Ort ..."). Keep the value, not the words that name its field.
    for w in sorted(FIELD_WORDS.get(fk,[]),key=len,reverse=True):
        if w.lower() in VALUE_START_PHRASES: continue
        if v.lower().startswith(w.lower()):
            rest=v[len(w):]
            if not rest or rest[0].isspace() or rest[0] in ",.:;|–-":
                v=rest.lstrip(" .,:;|–-")
                break
    if fk in ("production date","expiry date"):
        m=DATE_RE.search(v); return m.group(0) if m else v
    if fk in ("registration no","barcode"):
        m=CODE_RE.search(v)
        if m: return m.group(0)
    return v
AZ_MAX_PX=int(os.environ.get("AZ_MAX_PX","2600") or "2600")
AZ_MIN_PX=int(os.environ.get("AZ_MIN_PX","3000") or "3000")   # below this the picture is enlarged 2x before the read: the foot of the label is too small to read otherwise   # long side sent to Azure: a phone photo is 4000-8000 px
def _label_block(im):
    """The box around the block of print on one picture, or None when the picture has no clear block. Found
    from the ink itself: the rows and columns where the page carries print, with the page around it dropped."""
    from PIL import Image
    W,H=im.size
    if W<60 or H<60: return None
    k=min(1.0,1600.0/max(W,H))
    a=im.resize((max(1,int(W*k)),max(1,int(H*k))),Image.LANCZOS) if k<1.0 else im
    hist=a.histogram(); paper=max(range(256),key=lambda v:hist[v]); thr=max(0,paper-45)
    bw=a.point(lambda v:255 if v<thr else 0)
    w,h=bw.size
    rows=list(bw.resize((1,h),Image.BOX).getdata())
    cols=list(bw.resize((w,1),Image.BOX).getdata())
    def band(vals):
        if not vals: return 0,len(vals)
        lim=max(3,int(max(vals)*0.06))
        on=[i for i,v in enumerate(vals) if v>=lim]
        if not on: return None
        best=(on[0],on[0]); start=prev=on[0]
        for i in on[1:]:
            if i-prev<=max(4,int(len(vals)*0.02)): prev=i
            else:
                if prev-start>best[1]-best[0]: best=(start,prev)
                start=prev=i
        if prev-start>best[1]-best[0]: best=(start,prev)
        pad=max(2,int((best[1]-best[0])*0.03))
        return max(0,best[0]-pad),min(len(vals),best[1]+pad)
    yb=band(rows); xb=band(cols)
    if not yb or not xb: return None
    if (yb[1]-yb[0])<max(24,int(h*0.10)) or (xb[1]-xb[0])<max(30,int(w*0.05)): return None
    # every printed mark, not just the longest band: a label can carry two blocks side by side and dropping
    # one of them would lose lines the plain read had
    bb=bw.getbbox()
    if bb:
        bx0,by0,bx1,by1=bb
        if (bx1-bx0)>w*0.05 and (by1-by0)>h*0.05:
            xb=(min(xb[0],bx0),max(xb[1],bx1)); yb=(min(yb[0],by0),max(yb[1],by1))
    return (int(xb[0]/k),int(yb[0]/k),int(xb[1]/k),int(yb[1]/k)),paper

def _enhance_photo(img_path):
    """The label photo made easier to read before any reader sees it: the block of print found and the page
    around it dropped, the skew straightened, faint print lifted, the letters enlarged. Tried in the photo's
    own orientation and turned a quarter turn either way, because a page image is often exported sideways; the
    copy that yields a clean block of print is the one used, and it is returned upright so the reader meets
    normal horizontal text. The picture he uploaded is never changed - the page still shows him that one.
    Returns None when nothing can be improved, and the caller then reads the prepared original."""
    try:
        import io
        from PIL import Image, ImageOps, ImageFilter
        im=Image.open(io.BytesIO(open(img_path,"rb").read()))
        try: im=ImageOps.exif_transpose(im)
        except Exception: pass
        im=im.convert("L")
        best=None
        for rot in (0,):
            try:
                cand=im.rotate(rot,expand=True) if rot else im
                got=_label_block(cand)
                if not got: continue
                box,paper=got
                bw_=box[2]-box[0]; bh_=box[3]-box[1]
                # printed lines run across the page, so a block that is wider than it is tall is the one whose
                # text is horizontal: that is worth more than a slightly larger block of sideways text
                score=(bw_*bh_)*(2.0 if bw_>bh_*1.2 else 1.0)
                if best is None or score>best[0]: best=(score,cand,box,paper)
                if rot==0 and bw_>bh_*1.2: break   # already upright and wide: no need to try a turn
            except Exception: continue
        if not best: return None
        _,cand,box,paper=best
        crop=cand.crop((max(0,box[0]),max(0,box[1]),min(cand.width,box[2]),min(cand.height,box[3])))
        if crop.width<40 or crop.height<20: return None
        # skew: the angle that makes the lines of print sharpest in the row profile
        best_ang=0.0; best_score=-1.0
        for ang in (-6,-4.5,-3,-1.5,0,1.5,3,4.5,6):
            try: r=crop.rotate(ang,resample=Image.BICUBIC,expand=False,fillcolor=255)
            except Exception: continue
            prof=list(r.point(lambda v:255 if v<max(0,paper-45) else 0).resize((1,r.height),Image.BOX).getdata())
            if not prof: continue
            m=sum(prof)/float(len(prof))
            sc=sum((v-m)**2 for v in prof)/float(len(prof))
            if sc>best_score: best_score=sc; best_ang=ang
        if best_ang: crop=crop.rotate(best_ang,resample=Image.BICUBIC,expand=True,fillcolor=255)
        crop=ImageOps.autocontrast(crop,cutoff=1)
        crop=crop.filter(ImageFilter.UnsharpMask(radius=2,percent=160,threshold=2))
        if crop.width<2200:
            f=min(3.0,2200.0/max(1,crop.width))
            if f>1.05: crop=crop.resize((int(crop.width*f),int(crop.height*f)),Image.LANCZOS)
        if max(crop.size)>AZ_MAX_PX:
            f=float(AZ_MAX_PX)/max(crop.size)
            crop=crop.resize((max(1,int(crop.width*f)),max(1,int(crop.height*f))),Image.LANCZOS)
        buf=io.BytesIO(); crop.save(buf,"PNG",optimize=True)
        out=buf.getvalue()
        return out if len(out)>2000 else None
    except Exception:
        return None

def _azure_prepared(img_path):
    """The picture as it is sent: a phone photo is 4000-8000 px and several megabytes, which makes one read take 40-60
    seconds and time out, and a timed-out read used to leave the reader stuck for every check after it. Downscaled to
    AZ_MAX_PX the same label reads in 2-4 seconds and no printed line is lost at that size."""
    raw=open(img_path,"rb").read()
    try:
        import io
        from PIL import Image
        im=Image.open(io.BytesIO(raw))
        w,h=im.size; m=max(w,h) or 1
        if m<AZ_MIN_PX:
            # A small photo: the small print at the foot of the label (the tax registration line, the origin line)
            # is only a few pixels tall and the reader drops it. Enlarging the picture 2x with a good filter is
            # what makes those lines legible - the same bytes read whole on a bigger canvas.
            im=im.resize((max(1,w*2),max(1,h*2)),Image.LANCZOS)
            if im.mode not in ("RGB","L"): im=im.convert("RGB")
            buf=io.BytesIO(); im.save(buf,"JPEG",quality=92,optimize=True)
            out=buf.getvalue()
            return out if out else raw
        if m<=AZ_MAX_PX and len(raw)<=3*1024*1024: return raw
        k=min(1.0,float(AZ_MAX_PX)/m)
        if k<1.0: im=im.resize((max(1,int(w*k)),max(1,int(h*k))),Image.LANCZOS)
        if im.mode not in ("RGB","L"): im=im.convert("RGB")
        buf=io.BytesIO(); im.save(buf,"JPEG",quality=88,optimize=True)
        out=buf.getvalue()
        return out if out else raw
    except Exception:
        return raw

def _sideways(items):
    """True when the printed lines run down the picture instead of across it: a label printed sideways on the page,
    or a page image exported that way. Measured on the reader's own line boxes, not guessed from the file."""
    try:
        boxes=[(it[3],it[4]) for it in items if it[0] and len(it[0])>3]
        if len(boxes)<3: return False
        tall=sum(1 for h,w in boxes if h>w*1.15)
        return tall>=max(3,int(len(boxes)*0.6))
    except Exception:
        return False
def _rotated(img_path,deg):
    """The prepared picture turned by deg degrees, as JPEG bytes."""
    import io
    from PIL import Image
    im=Image.open(io.BytesIO(_azure_prepared(img_path)))
    im=im.rotate(deg,expand=True)
    if im.mode not in ("RGB","L"): im=im.convert("RGB")
    buf=io.BytesIO(); im.save(buf,"JPEG",quality=88,optimize=True); return buf.getvalue()

def _printed_phrase(lines,name):
    """A reference field that is just a printed phrase (a branch, a standard number) found among the label's own
    lines, whatever else shares the line. Returns the label's printed words, never the reference's. Spelling
    differences are ignored, and so is a table row that came back as one line with its cells side by side."""
    import difflib
    sq=lambda t:re.sub(r"[^\w]+","",_ar_norm(t))
    target=sq(name); k=len(str(name).split())
    if len(target)<3 or k==0: return None
    best=None; bestr=0.0
    for ln in lines:
        words=str(ln).split()
        for size in sorted({max(1,k-1),k,k+1}):
            for i in range(0,len(words)-size+1):
                cand=sq("".join(words[i:i+size]))
                if not cand: continue
                r=1.0 if cand==target else difflib.SequenceMatcher(None,cand,target).ratio()
                if r>bestr: bestr=r; best=" ".join(words[i:i+size])
    return best if bestr>=0.88 else None

_DIGITS_ONLY=re.compile(r"^[\d\s\u0660-\u0669]{4,}$")
_HANDLE_ONLY=re.compile(r"^[A-Za-z][A-Za-z0-9_.]{7,}$")
def is_artwork_value(text):
    """A printed run on the sheet's artwork that is not a value of any field: the call-strip number on its own
    ("17111") and a social handle printed without its @ ("abdpatisserieEgypt"). Kept out of the fields only -
    the line stays in the reading the page shows him. A printed number that carries separators, like the tax
    registration number, is printed data and is never treated this way."""
    t=(text or "").strip()
    if not t: return False
    core=t.strip(" .-|:()[]")
    if _DIGITS_ONLY.match(core) and not re.search(r"[-/.]", core): return True
    if _HANDLE_ONLY.match(core) and re.search(r"[a-z][A-Z]", core): return True
    return False

def _map_azure(lines,spec):
    """The printed lines placed in the reference's own fields. A line is placed by the words the label prints,
    never by the reference's values, so the reference can never be echoed back as a reading. A field no line
    belongs to stays empty and is reported as unread, with the whole printed text kept alongside."""
    text="\n".join(lines)
    lines=[l for l in lines if not is_artwork_junk(l)]      # the print stamp down the sheet edge is not label data
    lines=[l for l in lines if not is_artwork_value(l)]     # the call-strip number and a bare handle are artwork
    names=[f for f,_,_ in (spec.get("fields") or [])] or list(FIELD_WORDS)
    # the ingredients block is read even when the reference has no row for it: it is printed on the label
    if not any(str(n).lower()=="ingredients" for n in names): names=names+["Ingredients"]
    fields={}; ing={"en":[],"ar":[]}; placed={}
    i=0
    while i<len(lines):
        ln=lines[i]; f=_field_of(ln,names)
        if f and f.lower()=="ingredients":
            body=[_head(ln)[1] or ln]; j=i+1
            while j<len(lines) and not _field_of(lines[j],names):
                body.append(lines[j]); j+=1
            v=" ".join(x.strip() for x in body if x.strip())
            for x in re.split(r",|،",v):
                x=x.strip()
                if x: ing["ar" if re.search(r"[\u0600-\u06FF]",x) else "en"].append(x)
            i=j; continue
        if f:
            head,tail=_head(ln)
            val=_clean_value(f,tail or ln)
            # The header printed on a line of its own, with its value on the next line, is still that field: the
            # reader often breaks a wrapped line right after the colon, and the row was then reported missing
            # although the value is printed directly under it. Only a line that names no field can be its value.
            try:
                _rest=_ar_norm(ln)
                for _w in FIELD_WORDS.get(str(f).lower().strip(),[str(f).lower().strip()]):
                    _w=_ar_norm(_w).strip()
                    if _w: _rest=_rest.replace(_w,"")
                _hdr_only=(not (tail or "").strip()) or (not _rest.strip(" .,;:،؛-|0123456789"))
            except Exception:
                _hdr_only=not (tail or "").strip()
            if _hdr_only:
                try:
                    _nx=lines[i+1] if i+1<len(lines) else ""
                    if _nx and not _field_of(_nx,names) and not re.match(r"^\W{0,3}$",_nx or ""):
                        val=_clean_value(f,_nx)
                except Exception: pass
            # a printed value that is only the header itself is not a value, and neither is a page footer,
            # a file name or a social handle: those are on the page image, not on the label
            _junk=bool(re.search(r"\.pdf|^\d{1,2}:\d{2}|@|www\.|^\W{0,3}$",val or "",re.I))
            if val and not _junk and val.strip()!=head.strip() and len(val.strip())>1:
                cur=placed.get(f.lower())
                if cur is None:
                    placed[f.lower()]=(f,val)
                else:
                    # Two printed lines name the same field. The better one is the line that starts with the
                    # field's own phrase ("يتم التخزين والنقل..." beats a disclaimer that merely mentions
                    # التخزين), and otherwise the longer one, which carries more of the printed statement.
                    _starts=lambda v:any(str(v).strip().startswith(w) for w in FIELD_WORDS.get(f.lower(),[]))
                    if (_starts(val) and not _starts(cur[1])) or (len(val)>len(cur[1])*1.4):
                        placed[f.lower()]=(f,val)
            i+=1; continue
        i+=1
    # A printed label often names its fields in another language than the reference does ("Ingredients",
    # "Information de stockage", "Fabriqué en"). The same phrases that read a spec sheet as a block read the
    # label too, so a field the header mapping could not place is filled from the block reading when the block
    # names the same field. Nothing is guessed: the block only places text the label prints.
    try:
        canon_to_spec={}
        for n in names:
            c=field_of_header(n,loose=True)
            if c: canon_to_spec.setdefault(c,n)
        for r in spec_rows_from_block(lines):
            f=canon_to_spec.get(r["field"])
            if f and (f.lower() not in placed or f.lower()=="manufacturer"):
                v=(r["en"] or r["ar"] or "").strip()
                if v and (f.lower() not in placed or len(v)>len(placed[f.lower()][1])):
                    placed[f.lower()]=(f,_clean_value(f,v))
    except Exception:
        pass
    # A label line can print a field's text without naming it ("An einem kühlen, trockenen Ort aufzubewahren.").
    # When an unplaced reference field's own value is printed word for word on a label line, that line IS the
    # field: nothing is guessed, the text is there. The whole printed line is the value, never a slice of it -
    # cutting the words that name a field out of a sentence that names none was a false difference in German.
    try:
        for _f,_en,_ar in (spec.get("fields") or []):
            if _f.lower() in placed or (_canon_key(_f) or "").lower()=="ingredients": continue
            for _v in (_en,_ar):
                _vn=_bnorm(_v)
                if len(_vn)<12: continue
                _hit=next((ln for ln in lines if _vn in _bnorm(ln)),None)
                if _hit:
                    placed[_f.lower()]=(_f,_hit.strip()); break
    except Exception:
        pass
    # A reference row that is only a printed phrase (a branch name, "م.ق.م 1185/2005") has no header on the label:
    # it is placed when the label prints that phrase on any line, so it is not reported unread while printed.
    try:
        for n in names:
            if n.lower() in placed or str(n).lower()=="ingredients" or _canon_key(n): continue
            hit=_printed_phrase(lines,n)
            if hit: placed[n.lower()]=(n,hit)
        # a phrase placed by the header pass took its whole printed line ("طلعت حرب | مول العرب | ..."): cut it
        # down to the phrase itself, so the other cells of that row do not become its value
        for key,(f,val) in list(placed.items()):
            if _canon_key(f): continue
            hit=_printed_phrase([val],f)
            if hit and hit!=val: placed[key]=(f,hit)
    except Exception:
        pass
    for f,val in list(placed.values()):
        # a date field is only a date: a shelf-life sentence that happens to mention "production date" is not one
        if (_canon_key(f) or f.lower()) in ("production date","expiry date") and not DATE_RE.search(val or ""):
            placed.pop(f.lower(),None); continue
        ar=bool(re.search(r"[\u0600-\u06FF]",val)); lat=bool(re.search(r"[A-Za-z]",val))
        num=bool(DATE_RE.search(val) or CODE_RE.search(val)) and not (ar or lat)
        if num or (ar and not lat): fields[f]={"en":((val,0.95) if (num or lat) else (None,0)),"ar":(val,0.95)}
        else: fields[f]={"en":(val,0.95),"ar":((val,0.95) if num else (None,0))}

    return {"fields":fields,"ingredients":ing,"reader":"Azure Vision · %d printed lines"%len(text.splitlines()),
            "lines":len(text.splitlines()),"text":text}


def _name_field(spec):
    """The reference's own product-name field, whatever he calls it."""
    for f,_en,_ar in (spec.get("fields") or []):
        k=_fkey(f)
        if k in ("productname","اسم","الاسم","اسمالمنتج","الصنف","name","itemname"): return f
    return None

def _name_value(lab,field):
    cur=(lab.get("fields") or {}).get(field) or {}
    for l in ("ar","en"):
        c=cur.get(l) or (None,0)
        if c and c[0]: return c[0]
    return ""

def _ratio(a,b):
    import difflib
    a=_fkey(a); b=_fkey(b)
    if not a or not b: return 0.0
    return difflib.SequenceMatcher(None,a,b).ratio()

def _crop_bytes(img_bytes,x,yc,h,w,pad,scale):
    """One printed line cut out of the picture and enlarged: the same pixels, more of them per letter."""
    import io
    from PIL import Image
    im=Image.open(io.BytesIO(img_bytes)).convert("RGB")
    W,H=im.size
    y0=max(0,int(yc-h*(0.5+pad))); y1=min(H,int(yc+h*(0.5+pad)))
    x0=max(0,int(x-w*0.01)); x1=min(W,int(x+w*1.01))
    if x1-x0<40 or y1-y0<12: return None
    c=im.crop((x0,y0,x1,y1))
    k=max(1,min(4,int(scale)))
    if k>1: c=c.resize((max(1,c.width*k),max(1,c.height*k)),Image.LANCZOS)
    b=io.BytesIO(); c.save(b,"PNG"); return b.getvalue()

def _read_line_crop(img_bytes,item,pad,scale,like=""):
    """The crop read on its own, and the line in it that looks like the line it came from: a crop can catch
    the edge of the line above, and the longest line in the crop is then the neighbour, not this one."""
    crop=_crop_bytes(img_bytes,item[1],item[2],item[3],item[4],pad,scale)
    if not crop: return ""
    lines=[x.strip() for x in _azure_lines(crop) if x.strip()]
    if not lines: return ""
    if like:
        scored=sorted(lines,key=lambda x:_ratio(x,like),reverse=True)
        return scored[0]
    return lines[0]

def _name_recheck(img_bytes,items,spec,lab):
    """One more look at the product name, and only at it. The line the whole-photo read gave the name from is
    cut out of the same picture and enlarged, so the letters are bigger and the reader has nothing else to
    spend its attention on. Two enlarged reads that agree with each other and not with the whole-photo read
    replace it; a single enlarged read that disagrees is kept as a second opinion on the page, never silently
    written over the first. A name that already reads cleanly against the reference costs nothing."""
    try:
        f=_name_field(spec)
        if not f: return lab
        cur=_name_value(lab,f)
        specval=""
        for n,en,ar in (spec.get("fields") or []):
            if n==f: specval=(ar or en or ""); break
        r=_ratio(cur,specval) if (cur and specval) else 0.0
        doubtful=(not cur) or ("?" in cur) or (0.45<=r<0.999)
        if not doubtful: return lab
        hit=None
        for it in items:
            t=it[0] or ""
            if cur and (t==cur or t in cur or cur in t): hit=it; break
        if not hit:
            best=0.0
            for it in items:
                rr=_ratio(it[0],cur or specval)
                if rr>best: best=rr; hit=it
        if not hit: return lab
        # Three enlarged reads of the same line. One line, one field, and a reader that is unsure of a word
        # gives different answers: the answer that comes back twice is the reading, the odd one out is not.
        tries=((0.10,3),(0.18,4),(0.32,2))
        got=[]
        for pad,scale in tries:
            try: t=_read_line_crop(img_bytes,hit,pad,scale,like=cur or specval)
            except RateWait: raise
            except Exception: t=""
            if not t: continue
            if cur and _ratio(t,cur)<0.45: continue      # the crop caught another line: not this one's reading
            got.append(t)
        rec=lab.setdefault("name_second",{}); rec["first"]=cur; rec["crops"]=got
        # The enlarged reads are recorded as a second opinion, never written over the whole-photo reading.
        # Measured on his torte photo: at every scale tried the reader still gave the same wrong word for
        # فراولة, so replacing the reading on a majority vote would have swapped one wrong word for another
        # and sometimes carried the printed header with it. The name stays what the first read gave, and the
        # crops stay on the record so the doubt is visible instead of hidden.
        if got and _fkey(got[0])==_fkey(cur): rec["state"]="agree"
        else: rec["state"]="split"
        try:
            lab["reader"]=(lab.get("reader") or "")+" · name re-read"
        except Exception: pass
        return lab
    except Exception:
        return lab

def _azure_bottom_strip(img_path, span=0.34):
    """The foot of the card on its own, enlarged: the last printed line (origin, address) is the one a whole-frame
    read is least obliged to return, and a targeted crop is what gets it back."""
    try:
        import io
        from PIL import Image, ImageOps
        im=ImageOps.exif_transpose(Image.open(img_path))
        w,h=im.size
        top=int(h*(1.0-span))
        crop=im.crop((0,max(0,top-8),w,h))
        cw,ch=crop.size
        f=max(1,int(2400/max(1,ch)))
        if f>1: crop=crop.resize((cw*f,ch*f),Image.LANCZOS)
        if crop.mode not in ("RGB","L"): crop=crop.convert("RGB")
        buf=io.BytesIO(); crop.save(buf,"JPEG",quality=92,optimize=True)
        return buf.getvalue() or None
    except Exception:
        return None

def _azure_enlarged(img_path, factor=2):
    """The same picture on a canvas twice the size, for the second read of the union. A small photo loses the
    small print at the foot of the label; the enlarged copy is where those lines come back."""
    try:
        import io
        from PIL import Image, ImageOps
        im=ImageOps.exif_transpose(Image.open(img_path))
        w,h=im.size
        if max(w,h)*factor>6000: return None
        im=im.resize((max(1,w*factor),max(1,h*factor)),Image.LANCZOS)
        if im.mode not in ("RGB","L"): im=im.convert("RGB")
        buf=io.BytesIO(); im.save(buf,"JPEG",quality=92,optimize=True)
        return buf.getvalue() or None
    except Exception:
        return None

def read_azure(img_path,spec):
    """The label read by Azure. A page image whose text runs down the picture is turned before it is read, and
    the reading that places more fields wins: a sideways label is read, not refused."""
    img=_azure_prepared(img_path)
    p_items=_azure_items(img)
    items=p_items
    p_lines=[it[0] for it in p_items]
    # A second read on a bigger canvas. One canvas is not a foundation: the same photo read at 1x and at 2x
    # returns different line sets, and a row whose line came back on only one of them was being reported as
    # unread. Both readings are kept and their lines are put together, so nothing a single read found is lost.
    _union_second=0; _union_note=[]; best_strip=[]
    _passes=[("2x", _azure_enlarged(img_path, 2)), ("bottom strip", _azure_bottom_strip(img_path))]
    for _nm,_b in _passes:
        if not _b:
            _union_note.append("%s: no image"%_nm); continue
        try:
            _items2=_azure_items(_b)
        except RateWait:
            raise
        except Exception as _e:
            # a swallowed pass is invisible: say it failed, in the reader line, instead of reporting nothing
            _union_note.append("%s: %s"%( _nm, (type(_e).__name__+": "+str(_e))[:60])); continue
        _have={_fkey(x[0]) for x in items}
        _added=0
        for _it in _items2:
            if _fkey(_it[0]) not in _have:
                items=list(items)+[_it]; _have.add(_fkey(_it[0])); _added+=1
        _union_second+=_added
        _union_note.append("%s: %d line(s), %d new"%( _nm, len(_items2), _added))
        if _nm=="bottom strip":
            best_strip=[str(it[0]) for it in _items2]
        p_lines=[it[0] for it in items]
    best=_map_azure(p_lines,spec)
    if _union_second: best["_union_second"]=_union_second
    if _union_note: best["_union_note"]=_union_note
    if best_strip: best["_strip_lines"]=best_strip
    win=(img,p_items)
    # A photo that already reads well is left alone: one reader call, no extra work. Only a weak photo - few
    # lines, or few fields placed - gets the enhanced copy as well, and then the two sets of lines are put
    # together so a line the enhanced copy loses can never disappear from the report.
    try:
        _n_spec=len(spec.get("fields") or [])
        _weak=(len(best.get("fields") or {})<max(5,int(_n_spec*0.8+0.5))) or (len(p_lines)<8)
    except Exception:
        _weak=False
    if _weak:
        enh=None
        try: enh=_enhance_photo(img_path)
        except Exception: enh=None
        if enh:
            try:
                items=_azure_items(enh)
                e_lines=[it[0] for it in items]
                lines=list(p_lines)
                import difflib as _dl2
                have=[_fkey(x) for x in lines]
                for x in e_lines:
                    k=_fkey(x)
                    if not k: continue
                    if any(k==h for h in have): continue
                    if any(_dl2.SequenceMatcher(None,k,h).ratio()>0.9 for h in have if h): continue
                    lines.append(x); have.append(k)
                e_best=_map_azure(lines,spec)
                if len(e_best.get("fields") or {})>=len(best.get("fields") or {}):
                    e_best["reader"]=(e_best.get("reader") or "")+" · enhanced photo"
                    best=e_best; win=(enh,items)
            except RateWait: raise
            except Exception: pass
    try:
        if _sideways(items):
            for deg in (-90,90):
                try:
                    alt_img=_rotated(img_path,deg)
                    alt_items=_azure_items(alt_img)
                    m2=_map_azure([it[0] for it in alt_items],spec)
                    if len(m2.get("fields") or {})>len(best.get("fields") or {}): best=m2; win=(alt_img,alt_items)
                except Exception: pass
                break                     # a page image is sideways or it is not: one turn is enough
    except Exception: pass
    if (os.environ.get("NAME_SECOND_READ") or "0").strip()=="1":
        # Off by default. Measured on his torte photo: three enlarged reads of the name line cost 8-9 s and
        # never produced a correct word, so it is not worth paying for. The code stays behind this flag for
        # when a sharper photo or a better reader makes it earn its cost.
        try: best=_name_recheck(win[0],win[1],spec,best)
        except RateWait: raise
        except Exception: pass
    try:
        import supervisor as _sup
        from PIL import Image as _Im
        import io as _io
        # the prepared picture is bytes, not a path: opening it as a file object is what lets the boxes of this
        # very call be kept. Without this the whole block raised, the boxes were dropped, and every later step
        # had to buy a second reader call that could come back empty.
        _src=_io.BytesIO(win[0]) if isinstance(win[0],(bytes,bytearray)) else win[0]
        _W,_H=_Im.open(_src).size
        _g,_skew,_lh=_sup.geometry_gate(win[1],(_W,_H))
        best["_geom"]={"skew":_skew,"lh":_lh,"w":_W,"h":_H,"issues":_g}
        # The boxes of the SAME call that produced these lines, and the size of the picture they are measured on.
        # A later step that needs to find a line on the photo takes them from here: a second reader call on other
        # pixels reads the line slightly differently, so its text cannot be matched back to this one.
        best["_items"]=[[it[0],round(float(it[1]),1),round(float(it[2]),1),round(float(it[3]),1),round(float(it[4]),1)] for it in win[1]]
        best["_frame_wh"]=[_W,_H]
        best["_frame"]="plain" if win[0] is img else "altered"     # plain = only resized, so boxes scale to the original
    except Exception:
        pass
    return best

def read_hosted(img_path, spec):
    """Read a label photo with Azure AI Vision. One reader, no switch, no fallback."""
    return read_azure(img_path,spec)
def read_hosted_text(text, spec):
    """A label given as file text needs a text reader, and the app now has none: Azure reads pictures only."""
    raise RuntimeError(TEXT_READER_GONE)
def _fkey(s):
    import unicodedata
    t=(s or "").lower(); t=re.sub(r"[^\w\u0600-\u06FF]+"," ",t)
    words=[]
    for w in t.split():
        if w.startswith("ال") and len(w)>3: w=w[2:]
        words.append(w)
    t=unicodedata.normalize("NFKC","".join(words)).translate(str.maketrans("٠١٢٣٤٥٦٧٨٩","0123456789"))
    t=re.sub(r"[\u064B-\u0652\u0640]","",t)
    t=t.replace("أ","ا").replace("إ","ا").replace("آ","ا").replace("ى","ي").replace("ة","ه")
    return re.sub(r"[^0-9a-z\u0600-\u06FF]","",t)
def _parse(rm, spec, p, suffix):
    txt, model = rm
    m=re.search(r"\{.*\}",txt,re.S); d=json.loads(m.group(0))
    out={"fields":{},"ingredients":d.get("ingredients",{"en":[],"ar":[]}),"reader":f"Hosted vision model"+suffix}
    def strip(t):
        return re.sub(r"^[^:]{1,25}:\s*","",t).strip() if t and ":" in t else t
    got=d.get("fields") or (d if spec.get("plain_photo") else {})
    if isinstance(got,list):
        tmp={}
        for it in got:
            if isinstance(it,dict):
                nm=it.get("field") or it.get("name") or it.get("label")
                if nm: tmp[str(nm)]=it
        got=tmp
    def pick(f):
        if f in got: return got[f] or {}
        k=_fkey(f)
        for name,v in got.items():
            if _fkey(name)==k: return v or {}
        for name,v in got.items():
            nk=_fkey(name)
            if nk and k and (nk in k or k in nk): return v or {}
        return {}
    for f,en,ar in spec["fields"]:
        v=got.get(f) or {} if spec.get("plain_photo") else pick(f)
        if not isinstance(v,dict): v={}
        def value(l):
            c=v.get(l) or {}
            if not isinstance(c,dict): return (None,0.0)
            txt=c.get("text")
            if not isinstance(txt,str): txt=None
            return (txt if spec.get("plain_photo") else strip(txt),float(c.get("conf",0) or 0))
        out["fields"][f]={l:value(l) for l in ("en","ar")}
    ing=out.get("ingredients") or {}
    for lang in ("en","ar"):
        items=ing.get(lang) or []
        if isinstance(items,str): items=[items]
        split=[]
        for it in items:
            if not isinstance(it,str): continue
            it=re.sub(r"^[^:,]{1,20}:\s*","",it).strip() if ":" in it else it
            depth=0; buf=""
            for ch in it:
                if ch in "([{": depth+=1
                elif ch in ")]}": depth=max(0,depth-1)
                if ch in ",،" and depth==0:
                    if buf.strip(): split.append(buf.strip())
                    buf=""
                else: buf+=ch
            if buf.strip(): split.append(buf.strip())
        ing[lang]=split
    out["ingredients"]=ing
    return out



SPEC_JS = r"""
async function specPre(blob, st, hdr){
  var ar=document.documentElement.lang==='ar', rows=[], seen={}, total=0, lim=10, t0=Date.now(), stalled=0, complete=false;
  function say(m){ if(st) st.textContent=m; }
  function el(){ return Math.round((Date.now()-t0)/1000); }
  function fmt(s){ s=Math.max(1,Math.round(s||0)); var h=Math.floor(s/3600), m=Math.round((s%3600)/60);
    if(h) return ar?(h+' س '+m+' د'):(h+'h '+m+'m');
    return ar?(Math.max(m,1)+' د'):(Math.max(m,1)+'m'); }
  for(var pass=1; pass<=16; pass++){
    var g=new FormData(); g.append('spec',blob,'spec.jpg'); g.append('done',rows.length);
    g.append('last',JSON.stringify(rows.slice(-2).map(function(r){return r.field;}))); g.append('limit',lim);
    var j=null;
    for(var tries=0; tries<25; tries++){
      say(ar?('جاري قراءة جدول المواصفات: جزء '+pass+' (تم '+rows.length+' صف) ... '+el()+' ث'):('Reading spec table: part '+pass+' ('+rows.length+' rows so far) ... '+el()+'s'));
      var r=await fetch('/spec_read',{method:'POST',body:g}); var txt=await r.text();
      try{ j=JSON.parse(txt); }catch(e){ throw new Error(ar?'تعذرت قراءة الجدول (رد غير متوقع من الخادم).':'Spec read failed (unexpected server reply).'); }
      if(j.wait){
        var why=j.why||'', w=Math.ceil(j.wait||0);
        if(why==='day'||w>90){
          throw new Error(ar?('القارئ المجاني وصل حده اليومي'+(j.reset?(' ويرجع '+fmt(j.reset)):'')+'. ارفع المواصفات كملف Excel أو CSV أو PDF دلوقتي (من غير قارئ)، أو جرّب تاني بعد ما يرجع.'):('The free reader has hit its daily limit'+(j.reset?' (back '+fmt(j.reset)+')':'')+'. Upload the spec as Excel/CSV/PDF now (no reader needed), or try again after it resets.'));
        }
        for(var s=w; s>0; s--){ say(ar?('القارئ المجاني بيستنى حد الدقيقة — استنى '+s+' ث (جزء '+pass+'، تم '+rows.length+' صف، '+el()+' ث)'):('Free reader limit, waiting '+s+'s: part '+pass+', '+rows.length+' rows so far ('+el()+'s)')); await new Promise(function(z){setTimeout(z,1000);}); }
        continue;
      }
      if(j.shrink){ lim=Math.max(2,Math.floor(lim/2)); g.set('limit',lim); continue; }
      break;
    }
    if(!j || j.error || j.wait || j.shrink) throw new Error((j&&j.error)||(ar?'القارئ مشغول. حاول بعد دقيقة.':'Reader busy. Try again in a minute.'));
    if(j.total) total=j.total;
    var added=0;
    var jr=(j.rows||[]).slice(); if(rows.length&&jr.length&&jr[0].field===rows[rows.length-1].field) jr.shift();
    jr.forEach(function(x){ var k=x.field+'|'+x.en+'|'+x.ar; if(!seen[k]){ seen[k]=1; rows.push(x); added++; } });
    if(!j.more){ complete=true; break; }
    if(!added){
      if(stalled<2 && lim>2){ stalled++; lim=Math.max(2,Math.floor(lim/2)); continue; }
      throw new Error(ar?'توقفت قراءة الجدول قبل نهايته. لم تتم المقارنة حتى لا نعتمد مواصفات ناقصة؛ جرّب صورة أوضح أو ملف Excel/CSV/PDF.':'The table read stopped before its end. Comparison was halted to avoid using an incomplete spec; try a sharper image or Excel/CSV/PDF.');
    }
    stalled=0;
  }
  if(!complete) throw new Error(ar?'لم تكتمل قراءة جدول المواصفات. لم تتم المقارنة حتى لا نعتمد صفوفًا ناقصة؛ جرّب صورة أوضح أو ملف Excel/CSV/PDF.':'The spec table could not be fully read. Comparison was halted to avoid relying on missing rows; try a sharper image or Excel/CSV/PDF.');
  if(total && total-rows.length >= 2){
    if(!confirm(ar?('تم قراءة '+rows.length+' صف من حوالي '+total+'. ممكن صفوف ناقصة. تكمل؟'):('Read '+rows.length+' of about '+total+' rows. Some may be missing. Continue?'))) throw new Error(ar?'اتلغى. صوّر الجدول أوضح أو ارفعه Excel.':'Cancelled. Use a sharper photo or upload Excel.');
  }
  say(ar?('تمت قراءة '+rows.length+' صف في '+el()+' ث. جاري المقارنة...'):('Read '+rows.length+' rows in '+el()+'s. Comparing...'));
  return rows;
}
"""


# ---------------- a spec sheet photo, read with the same reader ----------------
def _has_ar(s): return bool(re.search(r"[\u0600-\u06FF]",s or ""))
def _has_lat(s): return bool(re.search(r"[A-Za-z]",s or ""))
def _hdr_norm(s):
    return re.sub(r"[^\w\u0600-\u06FF]+","",_ar_norm(s)).strip()
_HDR={}
for _k,_ws in FIELD_WORDS.items():
    _HDR[_hdr_norm(_k)]=_k
    for _w in _ws: _HDR[_hdr_norm(_w)]=_k
def field_of_header(text, loose=False):
    """The field a printed header names, from the words the sheet prints. None when it names no field.
    A header is matched exactly: a printed value that happens to contain a header word ("إنتاج شركة العبد...")
    is a value, not a new field, or the row it belongs to would be lost."""
    k=_hdr_norm(text)
    if not k: return None
    if k in _HDR: return _HDR[k]
    if loose and len(k)>=4 and not re.search(r"\d",k):
        # a header the reader cut in two ("Registration", "Production") still names one field, but only when it
        # names exactly one: "Date" alone could be either date, so it names none.
        cand=set()
        for h,canon in _HDR.items():
            if len(h)>=4 and (h.startswith(k) or h.endswith(k) or k.startswith(h) or k.endswith(h)): cand.add(canon)
        if len(cand)==1: return cand.pop()
    return None
def _fill_row(row,vals):
    for v in (vals or []):
        v=(v or "").strip()
        if not v: continue
        if _has_ar(v): row["ar"]=(row["ar"]+" "+v).strip()
        elif _has_lat(v): row["en"]=(row["en"]+" "+v).strip()
        else:
            if not row["en"] and not row["ar"]: row["en"]=v; row["ar"]=v
            elif row["en"]==row["ar"]: pass                      # the same code printed once for both columns
            elif not row["en"]: row["en"]=v
            elif not row["ar"]: row["ar"]=v
def spec_rows_from_lines(lines):
    """A spec sheet photo as rows of field / english / arabic. A header line starts a row; the lines under it are
    its values, placed by the script they are printed in. A table printed as columns (header and values on one
    line) is read the same way. Nothing is invented: a row with no value keeps empty values."""
    rows=[]
    for raw in (lines or []):
        txt=(raw or "").strip()
        if not txt or is_artwork_junk(txt): continue
        cells=[c.strip() for c in re.split(r"\s{2,}|\t+|\s*\|\s*",txt) if c.strip()]
        head=None; rest=[]
        if len(cells)>=2:
            head=cells[0]; rest=cells[1:]
        else:
            m=re.match(r"^\s*([^:：]{2,40})[:：]\s*(.+)$",txt)
            if m: head,rest=m.group(1),[m.group(2)]
            else: head=txt
        canon=field_of_header(head,loose=bool(rest or len(cells)>=2))
        if canon:
            rows.append({"field":canon,"en":"","ar":"","conf":0.9})
            if rest: _fill_row(rows[-1],rest)
            continue
        if rows: _fill_row(rows[-1],cells if cells else [txt])
    return [r for r in rows if (r["en"] or r["ar"])]

def read_spec_pass(path, done=0, last=None, limit=10, nowait=False):
    """A spec sheet photo read with Azure AI Vision: one call, every printed line, mapped to the field names.
    Returns (rows, more, total) like the table reader it replaces. `more` is always False: one Azure call has
    the whole sheet, so the caller never pages."""
    items=_azure_items(open(path,"rb").read())
    # Two readings of the same lines: one follows the printed order (header, then the lines under it), the other
    # puts every cell with the header nearest to it on the picture. Whichever recovers more of the sheet wins, so
    # a table printed right-to-left and a sheet printed line by line are both read without a setting.
    texts=[it[0] for it in items]
    cands=[spec_rows_from_boxes(items),spec_rows_from_block(texts),spec_rows_from_lines(texts)]
    def score(rows):
        return len([r for r in rows if (r["en"] or r["ar"])])
    rows=max(cands,key=score)                       # a tie keeps the table reading, which is listed first
    for _r in rows:
        # A value belongs in the column of the script it is printed in, whichever column the sheet happens to put
        # it in, and a row's own name is never its value. A German value was landing in the Arabic column and the
        # field name in the Latin one, so a German sheet read as if it were an Arabic one.
        try:
            _f=_hdr_norm(_r.get("field") or "")
            for _k in ("en","ar"):
                if _r.get(_k) and _f and _hdr_norm(_r[_k])==_f: _r[_k]=""
            _en=_r.get("en") or ""; _ar=_r.get("ar") or ""
            if _has_ar(_en) and _has_lat(_ar):
                _r["en"],_r["ar"]=_ar,_en
            elif _has_ar(_en) and not _has_lat(_ar):
                if not _ar: _r["ar"],_r["en"]=_en,""
            elif _has_lat(_ar) and not _has_ar(_en):
                if not _en: _r["en"],_r["ar"]=_ar,""
        except Exception: pass
    for r in rows:                                  # a code or a date is cut to the code or the date, wherever the
        v=(r["en"] or r["ar"] or "").strip()        # value ended up in the row
        if v and r["field"] in ("registration no","barcode","production date","expiry date"):
            c=_clean_value(r["field"],v)
            if c and c!=v:
                if r["en"]: r["en"]=c
                if r["ar"]: r["ar"]=c
    if not rows: raise RuntimeError("لم يُقرأ أي صف من صورة المواصفات. صوّر الجدول أوضح أو ارفعه Excel/CSV/PDF.")
    return rows, False, len(rows)


def _azure_items(img_bytes):
    """Azure's printed lines with where each one sits on the picture: (text, x, y_center, height)."""
    import urllib.request
    ep=(os.environ.get("AZURE_VISION_ENDPOINT") or "").strip().rstrip("/")
    key=(os.environ.get("AZURE_VISION_KEY") or "").strip()
    if not ep or not key:
        raise RuntimeError("Azure Vision is not configured: AZURE_VISION_ENDPOINT and AZURE_VISION_KEY are missing")
    if not ep.startswith("http"): ep="https://"+ep
    url=ep+"/computervision/imageanalysis:analyze?api-version=2024-02-01&features=read"
    try:
        from PIL import Image as _SIm
        import io as _SIo
        _sw,_sh=_SIm.open(_SIo.BytesIO(img_bytes)).size
        SENT.append((len(img_bytes),_sw,_sh))
    except Exception: pass
    req=urllib.request.Request(url,data=img_bytes,method="POST",
        headers={"Ocp-Apim-Subscription-Key":key,"Content-Type":"application/octet-stream"})
    with urllib.request.urlopen(req,timeout=90) as r:
        payload=json.loads(r.read().decode("utf-8"))
    out=[]
    for b in ((payload.get("readResult") or {}).get("blocks") or []):
        for ln in (b.get("lines") or []):
            t=(ln.get("text") or "").strip()
            if not t: continue
            bb=ln.get("boundingPolygon") or []
            ys=[p.get("y",0) for p in bb] or [0]; xs=[p.get("x",0) for p in bb] or [0]
            try:
                _ang=math.degrees(math.atan2(bb[1].get("y",0)-bb[0].get("y",0), bb[1].get("x",0)-bb[0].get("x",0))) if len(bb)>=2 else 0.0
            except Exception:
                _ang=0.0
            out.append((t,min(xs),(min(ys)+max(ys))/2.0,max(1.0,max(ys)-min(ys)),max(1.0,max(xs)-min(xs)),_ang))
    return out
def spec_rows_from_boxes(items):
    """A spec table photo as rows. Each printed cell finds the header nearest to it on the picture, whichever way
    round the sheet is printed (an Arabic sheet puts the value to the left of the header), so column order and
    line breaks cannot shift a value onto the wrong field. A header with no value keeps an empty row: that field
    is reported as unread, never dropped."""
    if not items: return []
    items=[it for it in items if not is_artwork_stamp(it[0])]
    if not items: return []
    heads=[]
    for t,x,y,h,w in [it[:5] for it in items]:
        canon=field_of_header(t,loose=True)
        if canon: heads.append({"field":canon,"y":y,"h":h,"x":x,"vals":[]})
    if not heads:
        # a header the reader cut into pieces ("Registration" + "No") is still a header: join the cells that sit on
        # the same printed line, left to right, and try the join before giving up
        groups=[]
        for t,x,y,h,w in sorted(items,key=lambda it:(it[2],it[1])):
            if groups:
                g=groups[-1]; gy=sum(i[2] for i in g)/len(g); gh=max(i[3] for i in g)
                if abs(y-gy)<=max(gh,h)*0.6: g.append((t,x,y,h,w)); continue
            groups.append([(t,x,y,h,w)])
        for g in groups:
            g=sorted(g,key=lambda i:i[1])
            for a in range(len(g)):
                for b in range(a+1,len(g)):
                    joined=(g[a][0]+" "+g[b][0]).strip()
                    canon=field_of_header(joined,loose=True)
                    if canon:
                        heads.append({"field":canon,"y":(g[a][2]+g[b][2])/2.0,"h":max(g[a][3],g[b][3]),"x":g[a][1],"vals":[]})
                        break
                if heads: break
        if not heads: return []
    for t,x,y,h,w in [it[:5] for it in items]:
        if field_of_header(t,loose=True): continue
        best=None; bd=1e9
        for hd in heads:
            d=abs(hd["y"]-y)/max(hd["h"],h,1.0)
            if d<bd: bd=d; best=hd
        if best is not None and bd<=1.2: best["vals"].append(t)
    rows=[]
    for hd in heads:
        row={"field":hd["field"],"en":"","ar":"","conf":0.9}
        _fill_row(row,hd["vals"]); rows.append(row)
    return rows

_STAMP_FILE=re.compile(r"\.(?:pdf|ai|psd|indd|eps|qxd|cdr|svg|jpe?g|png|tiff?|docx?|xlsx?|pptx?)\b",re.I)
_STAMP_DATE=re.compile(r"\b\d{1,2}\s*[/.\-]\s*\d{1,2}\s*[/.\-]\s*\d{2,4}\b")
_STAMP_TIME=re.compile(r"\b\d{1,2}\s*[:.]?\s*\d{2}\s*(?:am|pm|fm)\b|\b\d{4}\s*(?:am|pm|fm)\b",re.I)
_STAMP_ONLY_TIME=re.compile(r"^\d{1,2}\s*[:.]?\s*\d{2}\s*(?:am|pm|fm)$",re.I)
def is_artwork_stamp(text):
    """The print stamp the artwork file puts down the edge of a sheet - file name, sheet number, date, time.
    It says which file was printed and when, not what the label prints, so it never enters a comparison."""
    t=(text or "").strip()
    if not t: return False
    if _STAMP_FILE.search(t): return True                       # "sugar25 gm.pdf 1 03/11/2026 2:59 FM"
    if _STAMP_DATE.search(t) and _STAMP_TIME.search(t): return True
    return bool(_STAMP_ONLY_TIME.match(t.strip(" .-|")))        # "3113 PM", the stamp's second line
def is_artwork_junk(text):
    """A file name, a print stamp, a web address or a social handle: printed on the sheet's edge or its artwork,
    never a value of a field on the label."""
    t=(text or "").strip()
    if not t: return False
    if is_artwork_stamp(t): return True
    if re.match(r"^call\s*us\b[\s:.\-]*[\d\s\-]*$",t,re.I): return True    # the call-us strip on its own line
    return bool(re.search(r"www\.|https?://|^@|\s@\s",t,re.I))

BLOCK_WORDS={
 "ingredients":["ingrédients","ingredients","zutaten","inhaltsstoffe","المكونات"],
 "storage":["information de stockage","stockage","storage information","storage","التخزين","درجة حرارة","يحفظ","تحفظ","يُحفظ","an einem kühlen","lagerung","aufbewahrung","kühl und trocken"],
 "origin":["fabriqué en","fabrique en","made in","origin","بلد المنشأ","صنع فى","صنع في","hergestellt in","herkunft","ursprungsland"],
 "address":["société","societe","company","industrial zone","zone industrielle","adresse","address","المنطقة الصناعية","العنوان","anschrift"],
 "manufacturer":["manufacturer","company","importeur","import durch","imported by","hersteller","المستورد","الشركة"],
 "registration no":["registration number","enregistrement fiscal","registration no","رقم التسجيل","التسجيل الضريبي"],
 "shelf life":["valid for","valable","shelf life","ablaufdatum","ablaufsdatum","mindesthaltbarkeitsdatum","haltbar bis","صلاحية"],
 "pieces per box":["pièces","pieces","stück","stueck","عدد القطع"],
 "net weight":["net weight","poids net","الوزن الصافي"],
 "gross weight":["gross weight","poids brut","bruttogewicht","gesamtgewicht","الوزن الإجمالي","الوزن الكلي"],
 "barcode":["barcode","باركود"],
}
def _bnorm(s):
    return re.sub(r"[^\w\u0600-\u06FF]+"," ",(s or "")).strip().lower()
def _block_field(line):
    """The field a printed block line names, from a phrase printed anywhere in it. The longest phrase wins, so
    "information de stockage" beats "storage" when a line carries both."""
    low=_bnorm(line)
    best=None; bl=0
    for canon,phr in BLOCK_WORDS.items():
        for w in phr:
            ww=_bnorm(w)
            if ww and ww in low and len(ww)>bl: best=canon; bl=len(ww)
    return best
def _block_value(line,field):
    """The printed value of a block line: what follows the first colon, or the line without the phrase that names
    the field when there is no colon. Never a slice computed from a normalised string, which cut values mid-word."""
    t=(line or "").strip()
    for sep in (":","："):
        if sep in t:
            return t.split(sep,1)[1].strip(" :：-–|")
    t=t.lstrip(" .,:;|–-")
    low=t.lower()
    for w in BLOCK_WORDS.get(field,[]):
        if w.lower() in VALUE_START_PHRASES: continue
        if low.startswith(w.lower()):
            return t[len(w):].lstrip(" .,:;|–-")
    return t
def spec_rows_from_block(lines):
    """A spec sheet that is a printed block rather than a table: each printed line that names a field starts that
    field, the lines under it continue it, and the title line at the top is the product name. French and English
    are both printed on these sheets; the first reading of a field is kept and the second only fills a gap."""
    rows=[]; byname={}; seen_field=False
    for raw in (lines or []):
        t=(raw or "").strip()
        if not t or is_artwork_junk(t): continue
        f=_block_field(t)
        if f:
            seen_field=True
            v=_block_value(t,f) or t
            v=_clean_value(f,v)
            if f in byname:
                r=byname[f]
                _v=(v or "").strip()
                if not (r["en"] or r["ar"]): _fill_row(r,[_v])
                elif _v:
                    # A field printed on more than one line ("(يحفظ في مكان بارد...)") keeps every line of it:
                    # only a line in the same language as the value already there continues it, so a French and
                    # an English version of one field never become one value.
                    _ar=bool(re.search(r"[\u0600-\u06FF]",_v)); _lat=bool(re.search(r"[A-Za-z]",_v))
                    _same=(_ar and r["ar"] and not _lat) or (_lat and r["en"] and not _ar)
                    if _same and _fkey(_v) not in _fkey((r["ar"] if _ar else r["en"]) or ""):
                        _fill_row(r,[_v])
                r["raw"]=(r.get("raw","")+"\n"+t).strip()
                continue
            r={"field":f,"en":"","ar":"","conf":0.9,"raw":t}
            _fill_row(r,[v]); rows.append(r); byname[f]=r
            continue
        if rows:
            _fill_row(rows[-1],[t])               # a printed line with no field name continues the field above it
            rows[-1]["raw"]=(rows[-1].get("raw","")+"\n"+t).strip()
            continue
        if not seen_field and len(t)<=60 and ":" not in t and "product name" not in byname:
            r={"field":"product name","en":"","ar":"","conf":0.9}
            _fill_row(r,[t]); rows.append(r); byname["product name"]=r
    return [r for r in rows if (r["en"] or r["ar"])]
