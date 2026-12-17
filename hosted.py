"""Hosted vision reader (OpenAI-compatible chat API: Groq, Gemini or OpenRouter).

Keys come from env vars. Every provider that has a key is used, in order, so one
provider's daily cap does not stop the check: the next provider with a key takes
over. The reset time a provider reports is passed to the page, so the user sees
when the free budget comes back instead of watching a spinner.
"""
import os, json, base64, re, mimetypes, time, requests
PROVIDERS={
 "groq":("https://api.groq.com/openai/v1/chat/completions","GROQ_API_KEY","GROQ_MODEL","qwen/qwen3.8-27b"),
 "gemini":("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions","GEMINI_API_KEY","GEMINI_MODEL","gemini-3.5-flash-lite"),
 "openrouter":("https://openrouter.ai/api/v1/chat/completions","OPENROUTER_API_KEY","OPENROUTER_MODEL","google/gemma-4-31b-it:free"),
 # Azure AI Vision printed-text model. Not a chat API: it has its own call, see read_azure. It is used only when
 # asked for by name (READER=azure or ?reader=azure) until it has been proven on a real label.
 "azure":("","AZURE_VISION_KEY","AZURE_VISION_ENDPOINT",""),
}
PROMPT="""You transcribe a printed food label photo for a quality-control review. Copy what is printed, character for character, in the language it is printed in. Keep Arabic-Indic digits as printed.
Never invent, complete, correct or guess. If a word, number or line is not clearly readable, do not replace it with a similar-looking word and do not fill it from what such labels usually say: leave that token out, and set the confidence below 0.4. A missing word is useful; a guessed word is worse than a missing one.
Keep every ingredient name exactly as printed, qualifier included (بقري، جاموسي، نباتي، طبيعي، بلدي): never add a qualifier the label does not show and never drop one it does.
Split the ingredients line into single ingredient names at the printed separators (comma, dash, bracket) exactly where they are printed.
If a field does not exist on the label, set text to null.
Return ONLY JSON: {"fields": {<field name>: {"en": {"text": str|null, "conf": 0-1}, "ar": {"text": str|null, "conf": 0-1}}}, "ingredients": {"en": [str], "ar": [str]}}
conf is how sure you are of the exact characters (1 = perfectly sharp and certain, below 0.4 = partly guessed). Fields to find (name: what the spec says, only to tell you which line to look for, do not copy it): %s"""
class TooLarge(Exception): pass
class Busy(Exception): pass
class RateWait(Exception):
    def __init__(s,secs): s.secs=secs
LAST_LIMIT=""      # which free-tier limit was hit last: "day", "minute", "tokens" or ""
LAST_RESET=0.0     # seconds until that provider said its budget comes back
LAST_PROVIDER=""   # provider that said it
MAX_OUT=int(os.environ.get("MAX_OUT_TOKENS","4000") or "4000")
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
    """Providers with a key, in the order they should be tried."""
    if FORCE_READER and FORCE_READER in PROVIDERS and os.environ.get(PROVIDERS[FORCE_READER][1]):
        return [FORCE_READER]
    first="gemini" if os.environ.get("GEMINI_API_KEY") else (os.environ.get("READER_PROVIDER") or "groq").lower()
    order=[first]+[p for p in ("groq","gemini","openrouter") if p!=first]
    return [p for p in order if p in PROVIDERS and os.environ.get(PROVIDERS[p][1])]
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
def _ask(spec, extra, p):
    url,keyenv,modelenv,default=PROVIDERS[p]; model=os.environ.get(modelenv,default)
    plain=bool(spec.get("plain_photo"))
    fl=", ".join(f for f,_,_ in spec["fields"]) if plain else "; ".join(f"{f} (spec: {en} / {ar})" for f,en,ar in spec["fields"])
    body={"model":model,"temperature":0,"response_format":{"type":"json_object"},"max_tokens":max(MAX_OUT,6000) if plain else MAX_OUT,
          "messages":[{"role":"user","content":[{"type":"text","text":(((PLAIN_PHOTO_PROMPT if plain else PROMPT)%fl)+(LINE_RULES if spec.get("line_mode") else ""))}]+extra}]}
    if p=="groq": body["reasoning_effort"]="none"
    ch=_post(url,os.environ[keyenv],body,p)["choices"][0]
    if (ch.get("finish_reason") or "")=="length": raise TooLarge("reply was cut off at max_tokens")
    return ch["message"]["content"], model
def _read(extra, spec, p, suffix):
    """Read the label; if the reply is too long for the tier, split the fields into halves and read them in separate calls, then merge."""
    try:
        return _parse(_ask(spec,extra,p),spec,p,suffix)
    except TooLarge:
        flds=spec["fields"]
        if len(flds)<2:
            # One field and still cut off at the limit: hand back a reading that says it was truncated, so the
            # check can try the strips and can never store this as the final reading of the photo.
            return {"fields":{f:{"en":(None,0),"ar":(None,0)} for f,_,_ in flds},
                    "ingredients":{"en":[],"ar":[]},"reader":"Hosted vision model"+suffix,"truncated":True}
        mid=(len(flds)+1)//2
        a=_read(extra,{**spec,"fields":flds[:mid]},p,suffix)
        b=_read(extra,{**spec,"fields":flds[mid:]},p,suffix)
        a["fields"].update(b["fields"])
        if a.get("truncated") or b.get("truncated"): a["truncated"]=True
        return a
def _read_one(extra, spec, p, suffix):
    """Read, then re-read once any field the model returned empty in both languages (same prompt, same path)."""
    out=_read(extra,spec,p,suffix)
    if spec.get("plain_photo"): return out  # optional fields do not justify another whole-image request
    miss=[x for x in spec["fields"] if not any((out["fields"].get(x[0],{}).get(l) or (None,0))[0] for l in ("en","ar"))]
    if miss and (len(miss)<len(spec["fields"]) or len(spec["fields"])==1):
        try:
            r2=_read(extra,{**spec,"fields":miss},p,suffix)
            for k,v in r2["fields"].items():
                if any((v.get(l) or (None,0))[0] for l in ("en","ar")): out["fields"][k]=v
        except Exception: pass
    return out
def _read_full(extra, spec, p=None, suffix=""):
    """One key until it reports its budget is spent, then the next, then the busy page with the time it comes
    back. A transient failure is retried once on the same key; a 429 never is - that key is done for now and
    the check moves on at once."""
    ps=[p] if p else providers()
    if not ps: raise RuntimeError("No reader key configured")
    last=None; wait=0.0; skipped=0
    for pp in ps:
        if _limited(pp): skipped+=1; continue
        for attempt in (0,1):
            try:
                return _read_one(extra,spec,pp,suffix)
            except TooLarge:
                raise
            except RateWait as e:
                last=e; wait=max(wait,float(getattr(e,"secs",0) or 0))
                break                                      # that key is out: next route, no waiting
            except (Busy, RuntimeError) as e:
                last=e; msg=str(e)
                hard=any(c in msg for c in ("403","401","404","No reader key"))
                if attempt==0 and not hard:
                    time.sleep(4); continue
                break
    if wait or isinstance(last,RateWait): raise RateWait(wait)
    if last is None and skipped: raise RateWait(float(LAST_RESET or 0))
    raise Busy(busy_msg()) if last is not None else RuntimeError("reader failed")

def _azure_lines(img_bytes):
    """Azure AI Vision Image Analysis 4.0 Read: the printed text of the picture, one line per printed line."""
    import urllib.request
    ep=(os.environ.get("AZURE_VISION_ENDPOINT") or "").strip().rstrip("/")
    key=(os.environ.get("AZURE_VISION_KEY") or "").strip()
    if not ep or not key: raise RuntimeError("No Azure endpoint or key configured")
    if not ep.startswith("http"): ep="https://"+ep
    url=ep+"/computervision/imageanalysis:analyze?api-version=2024-02-01&features=read"
    req=urllib.request.Request(url,data=img_bytes,method="POST",
        headers={"Ocp-Apim-Subscription-Key":key,"Content-Type":"application/octet-stream"})
    with urllib.request.urlopen(req,timeout=90) as r:
        payload=json.loads(r.read().decode("utf-8"))
    out=[]
    for b in ((payload.get("readResult") or {}).get("blocks") or []):
        for ln in (b.get("lines") or []):
            t=(ln.get("text") or "").strip()
            if t: out.append(t)
    return out

def read_azure(img_path,spec):
    """The same reading shape the chat readers return, built from Azure's printed lines: one printed line per
    line, mapped to the reference's fields. A line that cannot be placed keeps its own text and reason."""
    try:
        lines=_azure_lines(open(img_path,"rb").read())
    except Exception as ex:
        return {"fields":{},"ingredients":{"en":[],"ar":[]},"reader":"Azure Vision",
                "read_errors":["azure: "+type(ex).__name__+": "+str(ex)[:150]]}
    text="\n".join(lines)
    fields={}; ing={"en":[],"ar":[]}
    try:
        import checker
        rows=checker._field_rows([[l] for l in lines],free=True)
        for r in rows:
            f=(r[0] or "").strip(); v=(r[1] if len(r)>1 else "").strip()
            if not f: continue
            if checker._is_ing(f) or (v and checker._is_ing(v)):
                for x in re.split(r",|،",v or f):
                    x=x.strip()
                    if x: ing["ar" if re.search(r"[\u0600-\u06FF]",x) else "en"].append(x)
                continue
            fields[f]={"en":((v or None) if re.search(r"[A-Za-z]",v) else None,0.9),
                       "ar":((v or None) if re.search(r"[\u0600-\u06FF]",v) else None,0.9)}
    except Exception as ex:
        return {"fields":{},"ingredients":ing,"reader":"Azure Vision","text":text,"lines":len(lines),
                "read_errors":["azure mapping: "+type(ex).__name__+": "+str(ex)[:150]]}
    return {"fields":fields,"ingredients":ing,"reader":"Azure Vision · %d printed lines"%len(lines),
            "lines":len(lines),"text":text}

def read_hosted(img_path, spec):
    try:
        if FORCE_READER=="azure" or (os.environ.get("READER") or "").strip().lower()=="azure":
            return read_azure(img_path,spec)
    except NameError:
        pass
    mime=mimetypes.guess_type(img_path)[0] or "image/png"
    b64=base64.b64encode(open(img_path,"rb").read()).decode()
    extra=[{"type":"image_url","image_url":{"url":f"data:{mime};base64,{b64}"}}]
    return _read_full(extra,spec,None,"")
def read_hosted_text(text, spec):
    """Read a label given as extracted file text (Word/Excel/CSV/TXT) instead of a photo."""
    extra=[{"type":"text","text":"The label is given below as text extracted from a file, not as a photo. Read it the same way, using only this text:\n\n"+text[:20000]}]
    return _read_full(extra,spec,None," (from file text)")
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
