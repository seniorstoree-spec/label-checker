"""Hosted vision reader (OpenAI-compatible chat API: Groq, OpenRouter, or Gemini's compat endpoint). Key and provider come from env vars."""
import os, json, base64, re, mimetypes, time, requests
PROVIDERS={
 "groq":("https://api.groq.com/openai/v1/chat/completions","GROQ_API_KEY","GROQ_MODEL","qwen/qwen3.8-27b"),
 "openrouter":("https://openrouter.ai/api/v1/chat/completions","OPENROUTER_API_KEY","OPENROUTER_MODEL","google/gemma-4-31b-it:free"),
 "gemini":("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions","GEMINI_API_KEY","GEMINI_MODEL","gemini-2.5-flash"),
}
PROMPT="""You read a food product label photo for a quality-control review. Transcribe what is printed, separately for English and Arabic. Keep Arabic-Indic digits as printed. Do not correct anything to match what you expect.
If text is blurry, cut off, glared or unclear: still give your best reading, put ? for any single character you cannot tell, and give a LOW confidence (below 0.5). If a line does not exist on the label, set text to null.
Return ONLY JSON: {"fields": {<field name>: {"en": {"text": str|null, "conf": 0-1}, "ar": {"text": str|null, "conf": 0-1}}}, "ingredients": {"en": [str], "ar": [str]}}
conf is how sure you are of the exact characters (1 = perfectly sharp and certain). Fields to find (name: what the spec says, only to tell you which line to look for, do not copy it): %s"""
class TooLarge(Exception): pass
class Busy(Exception): pass
LAST_LIMIT=""   # which free-tier limit was hit last: "day", "minute", "tokens" or ""
def _limit_kind(txt):
    t=(txt or "").lower()
    if "per day" in t or "rpd" in t: return "day"
    if "tokens per minute" in t or "tpm" in t: return "tokens"
    if "requests per minute" in t or "rpm" in t: return "minute"
    return ""
class RateWait(Exception):
    def __init__(s,secs): s.secs=secs
MAX_OUT=int(os.environ.get("MAX_OUT_TOKENS","800") or "800")
def _wait_secs(txt):
    m=re.search(r"try again in ([\d.]+)s", txt or "")
    return min(float(m.group(1))+1.0, 60.0) if m else None
def _post(url, key, body, p, nowait=False):
    """One POST with retries. 429s on free tiers are per-minute budgets: wait for the stated window and retry. 'Request too large' means max_tokens exceeds the tier cap: shrink it and retry."""
    for attempt in range(5):
        r=requests.post(url,headers={"Authorization":"Bearer "+key},json=body,timeout=100)
        if r.status_code==429:
            txt=r.text[:300]
            global LAST_LIMIT
            LAST_LIMIT=_limit_kind(txt) or LAST_LIMIT
            if "oo large" in txt and body.get("max_tokens",0)>400:
                body["max_tokens"]=400; continue
            if nowait: raise RateWait(_wait_secs(txt) or 20)
            time.sleep(_wait_secs(txt) or min(10*(attempt+1),45)); continue
        if r.status_code>=400: raise RuntimeError(f"{p} returned {r.status_code}: {r.text[:200]}")
        return r.json()
    if LAST_LIMIT=="day":
        raise Busy("وصل القارئ المجاني لحد الطلبات اليومي. جرّب بعد ساعة، أو ارفع المواصفات كملف Excel/CSV بدل الصورة. / The free reader has hit its daily limit; try again in about an hour, or upload the spec as Excel/CSV.")
    raise Busy("خدمة القراءة مشغولة الآن (ضغط على خدمة القراءة). انتظر دقيقة ثم أعد المحاولة. / The reader service is rate-limited; wait a minute and try again.")
def provider():
    p=os.environ.get("READER_PROVIDER","groq").lower()
    return p if p in PROVIDERS and os.environ.get(PROVIDERS[p][1]) else None
def read_hosted(img_path, spec):
    p=provider()
    if not p: raise RuntimeError("No reader key configured")
    mime=mimetypes.guess_type(img_path)[0] or "image/png"
    b64=base64.b64encode(open(img_path,"rb").read()).decode()
    extra=[{"type":"image_url","image_url":{"url":f"data:{mime};base64,{b64}"}}]
    return _read_full(extra,spec,p,"")
def read_hosted_text(text, spec):
    """Read a label given as extracted file text (Word/Excel/CSV/TXT) instead of a photo."""
    p=provider()
    if not p: raise RuntimeError("No reader key configured")
    extra=[{"type":"text","text":"The label is given below as text extracted from a file, not as a photo. Read it the same way, using only this text:\n\n"+text[:20000]}]
    return _read_full(extra,spec,p," (from file text)")
def _ask(spec, extra, p):
    url,keyenv,modelenv,default=PROVIDERS[p]; model=os.environ.get(modelenv,default)
    fl="; ".join(f"{f} (spec: {en} / {ar})" for f,en,ar in spec["fields"])
    body={"model":model,"temperature":0,"response_format":{"type":"json_object"},"max_tokens":MAX_OUT,
          "messages":[{"role":"user","content":[{"type":"text","text":PROMPT%fl}]+extra}]}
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
        if len(flds)<2: raise
        mid=(len(flds)+1)//2
        a=_read(extra,{**spec,"fields":flds[:mid]},p,suffix)
        b=_read(extra,{**spec,"fields":flds[mid:]},p,suffix)
        a["fields"].update(b["fields"]); return a
def _read_full(extra, spec, p, suffix):
    """Read, then re-read once any field the model returned empty in both languages (same prompt, same path)."""
    out=_read(extra,spec,p,suffix)
    miss=[x for x in spec["fields"] if not any((out["fields"].get(x[0],{}).get(l) or (None,0))[0] for l in ("en","ar"))]
    if miss and (len(miss)<len(spec["fields"]) or len(spec["fields"])==1):
        try:
            r2=_read(extra,{**spec,"fields":miss},p,suffix)
            for k,v in r2["fields"].items():
                if any((v.get(l) or (None,0))[0] for l in ("en","ar")): out["fields"][k]=v
        except Exception: pass
    return out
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
    out={"fields":{},"ingredients":d.get("ingredients",{"en":[],"ar":[]}),"reader":f"Hosted vision model ({p}: {model})"+suffix}
    def strip(t):
        return re.sub(r"^[^:]{1,25}:\s*","",t).strip() if t and ":" in t else t
    got=d.get("fields") or {}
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
        v=pick(f)
        out["fields"][f]={l:(strip((v.get(l) or {}).get("text")),float((v.get(l) or {}).get("conf",0) or 0)) for l in ("en","ar")}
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
  var ar=document.documentElement.lang==='ar', rows=[], seen={}, total=0, lim=10, t0=Date.now();
  function say(m){ if(st) st.textContent=m; }
  function el(){ return Math.round((Date.now()-t0)/1000); }
  for(var pass=1; pass<=16; pass++){
    var g=new FormData(); g.append('spec',blob,'spec.jpg'); g.append('done',rows.length);
    g.append('last',JSON.stringify(rows.slice(-2).map(function(r){return r.field;}))); g.append('limit',lim);
    var j=null;
    for(var tries=0; tries<25; tries++){
      say(ar?('جاري قراءة جدول المواصفات: جزء '+pass+' (تم '+rows.length+' صف) ... '+el()+' ث'):('Reading spec table: part '+pass+' ('+rows.length+' rows so far) ... '+el()+'s'));
      var r=await fetch('/spec_read',{method:'POST',body:g}); var txt=await r.text();
      try{ j=JSON.parse(txt); }catch(e){ throw new Error(ar?'تعذرت قراءة الجدول (رد غير متوقع من الخادم).':'Spec read failed (unexpected server reply).'); }
      if(j.wait){
        why=j.why||'';
        for(var s=Math.ceil(j.wait); s>0; s--){ say(ar?((why==='day'?'القارئ المجاني وصل حده اليومي — استنى أو ارفع المواصفات Excel: ':'القارئ المجاني بيستنى حد الدقيقة: ')+'جزء '+pass+'، تم '+rows.length+' صف، استنى '+s+' ث ('+el()+' ث)'):((why==='day'?'Free reader daily limit reached - waiting or upload the spec as Excel: ':'Free reader limit, waiting ')+s+'s: part '+pass+', '+rows.length+' rows so far ('+el()+'s)')); await new Promise(function(z){setTimeout(z,1000);}); }
        continue;
      }
      if(j.shrink){ lim=Math.max(2,Math.floor(lim/2)); g.set('limit',lim); continue; }
      break;
    }
    if(!j || j.error || j.wait || j.shrink) throw new Error((j&&j.error)||(ar?((j&&j.why==='day')?'وصل القارئ المجاني لحد الطلبات اليومي. جرّب بعد ساعة أو ارفع المواصفات كملف Excel/CSV.':'القارئ مشغول. حاول بعد دقيقة.'):((j&&j.why==='day')?'The free reader has hit its daily limit. Try again in about an hour, or upload the spec as Excel/CSV.':'Reader busy. Try again in a minute.')));
    if(j.total) total=j.total;
    var added=0;
    var jr=(j.rows||[]).slice(); if(rows.length&&jr.length&&jr[0].field===rows[rows.length-1].field) jr.shift();
    jr.forEach(function(x){ var k=x.field+'|'+x.en+'|'+x.ar; if(!seen[k]){ seen[k]=1; rows.push(x); added++; } });
    if(!j.more) break;
    if(!added) break;
  }
  if(total && total-rows.length >= 2){
    if(!confirm(ar?('تم قراءة '+rows.length+' صف من حوالي '+total+'. ممكن صفوف ناقصة. تكمل؟'):('Read '+rows.length+' of about '+total+' rows. Some may be missing. Continue?'))) throw new Error(ar?'اتلغى. صوّر الجدول أوضح أو ارفعه Excel.':'Cancelled. Use a sharper photo or upload Excel.');
  }
  say(ar?('تمت قراءة '+rows.length+' صف في '+el()+' ث. جاري المقارنة...'):('Read '+rows.length+' rows in '+el()+'s. Comparing...'));
  return rows;
}
"""

