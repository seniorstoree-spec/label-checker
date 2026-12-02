"""Hosted vision reader (OpenAI-compatible chat API: Groq, OpenRouter, or Gemini's compat endpoint). Key and provider come from env vars."""
import os, json, base64, re, mimetypes, requests
PROVIDERS={
 "groq":("https://api.groq.com/openai/v1/chat/completions","GROQ_API_KEY","GROQ_MODEL","qwen/qwen3.8-27b"),
 "openrouter":("https://openrouter.ai/api/v1/chat/completions","OPENROUTER_API_KEY","OPENROUTER_MODEL","google/gemma-4-31b-it:free"),
 "gemini":("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions","GEMINI_API_KEY","GEMINI_MODEL","gemini-2.5-flash"),
}
PROMPT="""You read a food product label photo for a quality-control review. Transcribe what is printed, separately for English and Arabic. Keep Arabic-Indic digits as printed. Do not correct anything to match what you expect.
If text is blurry, cut off, glared or unclear: still give your best reading, put ? for any single character you cannot tell, and give a LOW confidence (below 0.5). If a line does not exist on the label, set text to null.
Return ONLY JSON: {"fields": {<field name>: {"en": {"text": str|null, "conf": 0-1}, "ar": {"text": str|null, "conf": 0-1}}}, "ingredients": {"en": [str], "ar": [str]}}
conf is how sure you are of the exact characters (1 = perfectly sharp and certain). Fields to find (name: what the spec says, only to tell you which line to look for, do not copy it): %s"""
def provider():
    p=os.environ.get("READER_PROVIDER","groq").lower()
    return p if p in PROVIDERS and os.environ.get(PROVIDERS[p][1]) else None
def read_hosted(img_path, spec):
    p=provider()
    if not p: raise RuntimeError("No reader key configured")
    url,keyenv,modelenv,default=PROVIDERS[p]; model=os.environ.get(modelenv,default)
    fl="; ".join(f"{f} (spec: {en} / {ar})" for f,en,ar in spec["fields"])
    mime=mimetypes.guess_type(img_path)[0] or "image/png"
    b64=base64.b64encode(open(img_path,"rb").read()).decode()
    body={"model":model,"temperature":0,"response_format":{"type":"json_object"},
          "messages":[{"role":"user","content":[{"type":"text","text":PROMPT%fl},{"type":"image_url","image_url":{"url":f"data:{mime};base64,{b64}"}}]}]}
    if p=="groq": body["reasoning_effort"]="none"
    r=requests.post(url,headers={"Authorization":"Bearer "+os.environ[keyenv]},json=body,timeout=100)
    if r.status_code>=400: raise RuntimeError(f"{p} returned {r.status_code}: {r.text[:200]}")
    txt=r.json()["choices"][0]["message"]["content"]
    m=re.search(r"\{.*\}",txt,re.S); d=json.loads(m.group(0))
    out={"fields":{},"ingredients":d.get("ingredients",{"en":[],"ar":[]}),"reader":f"Hosted vision model ({p}: {model})"}
    def strip(t):
        return re.sub(r"^[^:]{1,25}:\s*","",t).strip() if t and ":" in t else t
    for f,en,ar in spec["fields"]:
        v=d.get("fields",{}).get(f,{})
        out["fields"][f]={l:(strip((v.get(l) or {}).get("text")),float((v.get(l) or {}).get("conf",0) or 0)) for l in ("en","ar")}
    ing=out.get("ingredients") or {}
    for lang in ("en","ar"):
        items=ing.get(lang) or []
        if isinstance(items,str): items=[items]
        split=[]
        for it in items:
            if not isinstance(it,str): continue
            it=re.sub(r"^[^:,]{1,20}:\s*","",it).strip() if ":" in it else it
            for part in re.split(r"[,،]",it):
                part=part.strip()
                if part: split.append(part)
        ing[lang]=split
    out["ingredients"]=ing
    return out
