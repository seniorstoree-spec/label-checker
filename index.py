import os, io, json, uuid, base64, hmac, html, time, tempfile
from flask import Flask, request, render_template_string, redirect, make_response, send_file, abort
from itsdangerous import URLSafeTimedSerializer, BadSignature
from checker import parse_spec, compare, to_image
import hosted
app=Flask(__name__)
PW=os.environ.get("APP_PASSWORD",""); SECRET=os.environ.get("SESSION_SECRET","") or PW
ser=URLSafeTimedSerializer(SECRET or "unset")
COL={"Match":"#2e7d32","Different":"#c62828","Missing":"#ef6c00","Unreadable":"#6a1b9a"}
CSS="""body{font-family:'Noto Sans','Noto Sans Arabic',Arial,sans-serif;margin:0;background:#f4f5f7;color:#222}header{background:#1a3a5c;color:#fff;padding:16px 28px}
main{padding:22px 28px;max-width:1250px;margin:auto}.card{background:#fff;border-radius:10px;padding:18px;box-shadow:0 1px 4px #0002;margin-bottom:16px}
label{display:block;font-weight:600;margin:12px 0 4px}input[type=file],input[type=password]{width:100%;padding:8px;border:1px solid #bbb;border-radius:6px;background:#fafafa;box-sizing:border-box}
button,.btn{background:#1a3a5c;color:#fff;border:0;padding:10px 22px;border-radius:6px;font-size:15px;cursor:pointer;text-decoration:none;display:inline-block}
.pill{color:#fff;padding:2px 10px;border-radius:12px;font-size:12px;font-weight:700;white-space:nowrap}.sum span{display:inline-block;margin-inline-end:8px;margin-bottom:8px;padding:6px 14px;border-radius:20px;color:#fff;font-weight:600}
table{border-collapse:collapse;width:100%;background:#fff;font-size:14px}th,td{padding:7px 9px;border-bottom:1px solid #e3e3e3;text-align:start;vertical-align:top}th{background:#eef1f5}
.rtl{direction:rtl;text-align:right}.ltr{direction:ltr;text-align:left}.sw{float:inline-end;color:#fff;text-decoration:underline;font-size:14px}.lang{color:#777;font-size:12px}.warn{background:#fff8e1;border-inline-start:4px solid #f9a825;padding:8px 12px;font-size:13px;margin:12px 0}
.note{font-size:13px}img{max-width:430px;border-radius:6px}.top{display:flex;gap:24px;align-items:flex-start;flex-wrap:wrap}small{color:#666}.gtag{font-size:11px;color:#6a1b9a;font-weight:700}
@media print{.noprint{display:none}body{background:#fff}}"""

import re as _re
TX={
"title":("Label vs Spec Checker","فاحص الملصق مقابل المواصفات"),
"aid":("review aid","أداة مراجعة"),
"pw":("Password","كلمة المرور"),
"enter":("Enter","دخول"),
"badpw":("Wrong password.","كلمة المرور غير صحيحة."),
"spec_l":("Product spec / data sheet","مواصفات المنتج / ورقة البيانات"),
"spec_h":("(Excel .xlsx, CSV, Word .docx, or PDF table: Field | English | Arabic)","(ملف Excel بصيغة xlsx أو CSV أو Word بصيغة docx أو جدول PDF بالأعمدة: الحقل | الإنجليزي | العربي)"),
"lab_l":("Label","الملصق"),
"lab_h":("(photo or PDF)","(صورة أو PDF)"),
"check":("Check label","افحص الملصق"),
"reading":("Reading... can take up to a minute","جاري القراءة... قد تستغرق حتى دقيقة"),
"reader":("Reader","القارئ"),
"notcfg":("NOT CONFIGURED (no reader key)","غير مُعدّ (لا يوجد مفتاح قارئ)"),
"hosted":("Hosted vision model","نموذج رؤية مستضاف"),
"warn_home":("Review aid only. Photos are sent to the reader provider for reading. Do not upload real company files unless approved.","أداة مراجعة فقط. الصور تُرسل إلى مزوّد القراءة ليقرأها. لا ترفع ملفات الشركة الحقيقية إلا بعد الموافقة."),
"export":("Export Excel","تصدير Excel"),
"print":("Print / PDF","طباعة / PDF"),
"new":("New check","فحص جديد"),
"uploaded":("Label uploaded","الملصق المرفوع"),
"need":("lines need a human look","سطر يحتاج مراجعة بشرية"),
"of":("of","من"),
"warn_rep":("Review aid only. Not an approval and not a legal compliance verdict. A \"Best guess\" is never a confirmed match: check it by eye.","أداة مراجعة فقط. ليست اعتمادًا وليست حكمًا قانونيًا بالمطابقة. \"التخمين\" ليس مطابقة مؤكدة: افحصه بالعين."),
"attn":("Needs attention","يحتاج انتباه"),
"all":("All lines","كل السطور"),
"th":(["Field","","Spec says","Label says","Status","Note / suggestion"],["الحقل","","المواصفة تقول","الملصق يقول","الحالة","ملاحظة / اقتراح"]),
"guess":("best guess, verify by eye","أفضل تخمين، افحصه بالعين"),
"sugg":("Suggested (for your review)","المقترح (للمراجعة)"),
"bestguess":("Best guess","تخمين"),
"err":("Could not process the files","تعذرت معالجة الملفات"),
"back":("Back","رجوع"),
"nopw":("App password is not configured. Set APP_PASSWORD.","كلمة مرور التطبيق غير مُعدّة. اضبط APP_PASSWORD."),
"sheet":("Label check","فحص الملصق"),
"xh":(["Field","Lang","Spec says","Label says","Status","Note","Suggested correction (for human review)"],["الحقل","اللغة","المواصفة تقول","الملصق يقول","الحالة","ملاحظة","التصحيح المقترح (للمراجعة البشرية)"]),
"xguess":("[BEST GUESS - verify by eye]","[تخمين - افحصه بالعين]"),
"xfoot":("Review aid only. Not an approval or compliance verdict.","أداة مراجعة فقط. ليست اعتمادًا أو حكمًا بالمطابقة."),
}
ST_AR={"Match":"مطابق","Different":"مختلف","Missing":"غير موجود","Unreadable":"غير مقروء"}
LG_AR={"en":"EN","ar":"ع"}
def lang():
    l=request.cookies.get("ui","ar"); return l if l in ("ar","en") else "ar"
def T(k,L=None):
    L=L or lang(); v=TX[k]; return v[1] if L=="ar" else v[0]
def tfield(f,L):
    if L=="en": return f
    m=_re.match(r"^Ingredient (\d+)$",f)
    return f"مكوّن {m.group(1)}" if m else f
_NP=[
(r"^Arabic reader not connected\. Not guessed\.$",lambda m:"قارئ العربية غير متصل. لم يتم التخمين."),
(r"^Connect the vision reader, or check by eye$",lambda m:"وصّل قارئ الصور، أو افحص بالعين"),
(r"^Not found on label$",lambda m:"غير موجود على الملصق"),
(r"^Add: (.*)$",lambda m:"أضف: "+m.group(1)),
(r"^Cannot read reliably\. Not guessed\.$",lambda m:"لا يمكن قراءته بشكل موثوق. لم يتم التخمين."),
(r"^Get a sharper photo of this line$",lambda m:"صوّر هذا السطر بصورة أوضح"),
(r"^Gap or missing digit in the reading$",lambda m:"فراغ أو رقم ناقص في القراءة"),
(r"^Check the printed digits$",lambda m:"راجع الأرقام المطبوعة"),
(r"^Label should read: (.*)$",lambda m:"يجب أن يُكتب على الملصق: "+m.group(1)),
(r"^BEST GUESS, verify by eye \(confidence (\d+)%\)\. The guess (agrees with|DIFFERS from) the spec\. Not a confirmed match\.$",
 lambda m:f"تخمين، افحصه بالعين (الثقة {m.group(1)}%). التخمين "+("يتفق مع" if m.group(2)=="agrees with" else "يختلف عن")+" المواصفة. ليس مطابقة مؤكدة."),
(r"^Same number, different unit: spec (.*), label (.*)$",lambda m:f"نفس الرقم بوحدة مختلفة: المواصفة ({m.group(1)})، الملصق ({m.group(2)})"),
(r"^English and Arabic origin lines disagree \(EN: (.*), AR: (.*)\)$",lambda m:f"سطرا بلد المنشأ بالإنجليزي والعربي غير متفقين (EN: {m.group(1)}، AR: {m.group(2)})"),
(r"^Present in (Arabic|English) list, missing in (English|Arabic) list$",lambda m:"موجود في قائمة "+("العربية" if m.group(1)=="Arabic" else "الإنجليزية")+"، وناقص في قائمة "+("الإنجليزية" if m.group(2)=="English" else "العربية")),
]
def tn(x,L):
    if L=="en" or not x: return x
    for p,f in _NP:
        m=_re.match(p,x,_re.S)
        if m: return f(m)
    return x
def authed():
    if not PW: return False
    try: return ser.loads(request.cookies.get("lc",""),max_age=60*60*12)=="ok"
    except BadSignature: return False
@app.before_request
def gate():
    if request.path in ("/login","/lang"): return
    if not authed(): return redirect("/login")
LOGIN="""<!doctype html><html lang="{{L}}" dir="{{D}}"><meta charset=utf-8><meta name=viewport content="width=device-width"><style>{{css|safe}}</style><header><a class="sw noprint" href="/lang?l={{OL}}">{{OLN}}</a><b>{{T("title")}}</b></header><main><div class=card style="max-width:420px;margin:auto"><form method=post>
<label>{{T("pw")}}</label><input type=password name=pw autofocus required><p><button>{{T("enter")}}</button></p>{% if bad %}<div class=warn>{{T("badpw")}}</div>{% endif %}</form></div></main>"""
def ctx():
    L=lang(); return dict(css=CSS,L=L,D="rtl" if L=="ar" else "ltr",T=T,OL="en" if L=="ar" else "ar",OLN="English" if L=="ar" else "العربية")
@app.route("/lang")
def setlang():
    l=request.args.get("l","ar"); l=l if l in ("ar","en") else "ar"
    ref=request.referrer or "/"
    r=make_response(redirect("/login" if "/login" in ref else "/")); r.set_cookie("ui",l,max_age=60*60*24*365,samesite="Lax",secure=True); return r
@app.route("/login",methods=["GET","POST"])
def login():
    if not PW: return T("nopw"),503
    if request.method=="POST":
        time.sleep(1)
        if hmac.compare_digest(request.form.get("pw","").encode(),PW.encode()):
            r=make_response(redirect("/")); r.set_cookie("lc",ser.dumps("ok"),httponly=True,secure=True,samesite="Lax",max_age=60*60*12); return r
        return render_template_string(LOGIN,bad=True,**ctx()),401
    return render_template_string(LOGIN,bad=False,**ctx())
HOME="""<!doctype html><html lang="{{L}}" dir="{{D}}"><meta charset=utf-8><meta name=viewport content="width=device-width"><style>{{css|safe}}</style><header><a class="sw noprint" href="/lang?l={{OL}}">{{OLN}}</a><b>{{T("title")}}</b> <small style="color:#cfe">{{T("aid")}}</small></header><main>
<div class=card><form id=f method=post action=/check enctype=multipart/form-data>
<label>{{T("spec_l")}} <small>{{T("spec_h")}}</small></label><input type=file name=spec accept=".xlsx,.csv,.docx,.pdf" required>
<label>{{T("lab_l")}} <small>{{T("lab_h")}}</small></label><input type=file id=lab name=label accept="image/*,.pdf" required>
<p><button id=b>{{T("check")}}</button> <small id=s></small></p></form>
<div class=warn>{{T("reader")}}: <b>{{reader}}</b>. {{T("warn_home")}}</div></div>
<script>
const f=document.getElementById('f');
f.addEventListener('submit',async e=>{e.preventDefault();const s=document.getElementById('s');s.textContent={{T('reading')|tojson}};document.getElementById('b').disabled=true;
const fd=new FormData(f);const file=document.getElementById('lab').files[0];
if(file&&file.type.startsWith('image/')){const bmp=await createImageBitmap(file);const k=Math.min(1,2000/Math.max(bmp.width,bmp.height));const c=document.createElement('canvas');c.width=Math.round(bmp.width*k);c.height=Math.round(bmp.height*k);c.getContext('2d').drawImage(bmp,0,0,c.width,c.height);
const blob=await new Promise(r=>c.toBlob(r,'image/jpeg',0.88));fd.set('label',blob,'label.jpg');}
const r=await fetch('/check',{method:'POST',body:fd});const t=await r.text();document.open();document.write(t);document.close();});
</script></main>"""
def tbl(rows,L="ar"):
    th=TX["th"][1 if L=="ar" else 0]
    o="<table><tr>"+"".join(f"<th>{h}</th>" for h in th)+"</tr>"
    for r in rows:
        ar="rtl" if r["lang"]=="ar" else "ltr"
        lab=("<i>"+html.escape(r["label"])+"</i><br><span class=gtag>"+T("guess",L)+" ("+str(int((r.get("conf") or 0)*100))+"%)</span>") if r.get("guess") else html.escape(r["label"])
        o+=f'<tr><td>{html.escape(tfield(r["field"],L))}</td><td class=lang>{(LG_AR[r["lang"]] if L=="ar" else r["lang"].upper())}</td><td class="{ar}">{html.escape(r["spec"])}</td><td class="{ar}">{lab}</td><td><span class=pill style="background:{COL[r["status"]]}">{T("bestguess",L) if r.get("guess") else (ST_AR[r["status"]] if L=="ar" else r["status"])}</span></td><td class=note>{html.escape(tn(r["note"],L))}{"<br><b>"+T("sugg",L)+":</b> "+html.escape(tn(r["fix"],L)) if r["fix"] else ""}</td></tr>'
    return o+"</table>"
REP="""<!doctype html><html lang="{{L}}" dir="{{D}}"><meta charset=utf-8><meta name=viewport content="width=device-width"><style>{{css|safe}}</style><header class=noprint><a class="sw noprint" href="/lang?l={{OL}}">{{OLN}}</a><b>{{T("title")}}</b> &nbsp;
<form method=post action=/export style="display:inline"><input type=hidden name=rows value="{{rj}}"><input type=hidden name=ui value="{{L}}"><button style="background:#2e7d32">{{T("export")}}</button></form>
<button style="background:#555" onclick="print()">{{T("print")}}</button> <a class=btn style="background:#555" href=/>{{T("new")}}</a></header><main>
<div class=top><div class=card><small>{{T("uploaded")}}</small><br><img src="{{img}}"></div><div style="flex:1;min-width:320px"><div class="card sum"><b>{{n_issue}} {{T("of")}} {{n}} {{T("need")}}</b> &nbsp;<small>{{T("reader")}}: {{reader}}</small><br><br>
{% for k,c in cnt %}<span style="background:{{COL[k]}}">{{(ST[k] if L=="ar" else k)}}: {{c}}</span>{% endfor %}
<div class=warn>{{T("warn_rep")}}</div></div>
<h3>{{T("attn")}}</h3>{{tbl(issues,L)|safe}}</div></div><h3>{{T("all")}}</h3>{{tbl(rows,L)|safe}}</main>"""
@app.route("/")
def home(): return render_template_string(HOME,reader=(T("hosted")+" ("+hosted.provider()+")") if hosted.provider() else T("notcfg"),**ctx())
@app.route("/check",methods=["POST"])
def check():
    d=tempfile.mkdtemp(); paths={}
    try:
        for k in ("spec","label"):
            f=request.files[k]; ext=os.path.splitext(f.filename)[1].lower() or ".bin"; paths[k]=f"{d}/{k}{ext}"; f.save(paths[k])
        spec=parse_spec(paths["spec"]); img=to_image(paths["label"]); lab=hosted.read_hosted(img,spec)
        rows=compare(spec,lab)
        data=base64.b64encode(open(img,"rb").read()).decode(); mime="image/png" if img.endswith(".png") else "image/jpeg"
        cnt={}
        for r in rows: cnt[r["status"]]=cnt.get(r["status"],0)+1
        issues=[r for r in rows if r["status"]!="Match"]
        return render_template_string(REP,COL=COL,ST=ST_AR,**ctx(),img=f"data:{mime};base64,{data}",n=len(rows),n_issue=len(issues),cnt=[(k,cnt.get(k,0)) for k in COL],reader=lab["reader"],issues=issues,rows=rows,tbl=tbl,rj=json.dumps(rows,ensure_ascii=False))
    except Exception as e:
        return render_template_string("<!doctype html><html lang='{{L}}' dir='{{D}}'><meta charset=utf-8><meta name=viewport content='width=device-width'><style>{{css|safe}}</style><main><div class=card><h3>{{T('err')}}</h3><p dir=ltr>{{e}}</p><a class=btn href=/>{{T('back')}}</a></div></main>",e=str(e)[:300],**ctx()),400
    finally:
        import shutil; shutil.rmtree(d,ignore_errors=True)
@app.route("/export",methods=["POST"])
def export():
    import openpyxl; from openpyxl.styles import PatternFill,Font
    rows=json.loads(request.form["rows"]); wb=openpyxl.Workbook(); ws=wb.active; L=request.form.get("ui","ar"); L=L if L in ("ar","en") else "ar"; ws.title=T("sheet",L)
    if L=="ar": ws.sheet_view.rightToLeft=True
    ws.append(TX["xh"][1 if L=="ar" else 0])
    for r in rows:
        g=r.get("guess"); ws.append([tfield(r["field"],L),(LG_AR[r["lang"]] if L=="ar" else r["lang"].upper()),r["spec"],(r["label"]+"  "+T("xguess",L)) if g else r["label"],T("bestguess",L) if g else (ST_AR[r["status"]] if L=="ar" else r["status"]),tn(r["note"],L),tn(r["fix"],L)])
        ws.cell(ws.max_row,5).fill=PatternFill("solid",fgColor=COL[r["status"]].lstrip("#")); ws.cell(ws.max_row,5).font=Font(color="FFFFFF",bold=True)
    ws.append([]); ws.append([T("xfoot",L)])
    b=io.BytesIO(); wb.save(b); b.seek(0); return send_file(b,as_attachment=True,download_name="label_check.xlsx")
