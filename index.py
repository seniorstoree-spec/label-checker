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
.pill{color:#fff;padding:2px 10px;border-radius:12px;font-size:12px;font-weight:700;white-space:nowrap}.sum span{display:inline-block;margin:0 8px 8px 0;padding:6px 14px;border-radius:20px;color:#fff;font-weight:600}
table{border-collapse:collapse;width:100%;background:#fff;font-size:14px}th,td{padding:7px 9px;border-bottom:1px solid #e3e3e3;text-align:left;vertical-align:top}th{background:#eef1f5}
.rtl{direction:rtl;text-align:right}.lang{color:#777;font-size:12px}.warn{background:#fff8e1;border-left:4px solid #f9a825;padding:8px 12px;font-size:13px;margin:12px 0}
.note{font-size:13px}img{max-width:430px;border-radius:6px}.top{display:flex;gap:24px;align-items:flex-start;flex-wrap:wrap}small{color:#666}.gtag{font-size:11px;color:#6a1b9a;font-weight:700}
@media print{.noprint{display:none}body{background:#fff}}"""
def authed():
    if not PW: return False
    try: return ser.loads(request.cookies.get("lc",""),max_age=60*60*12)=="ok"
    except BadSignature: return False
@app.before_request
def gate():
    if request.path=="/login": return
    if not authed(): return redirect("/login")
LOGIN="""<meta name=viewport content="width=device-width"><style>{{css}}</style><header><b>Label vs Spec Checker</b></header><main><div class=card style="max-width:420px;margin:auto"><form method=post>
<label>Password / كلمة المرور</label><input type=password name=pw autofocus required><p><button>Enter</button></p>{% if bad %}<div class=warn>Wrong password.</div>{% endif %}</form></div></main>"""
@app.route("/login",methods=["GET","POST"])
def login():
    if not PW: return "App password is not configured. Set APP_PASSWORD.",503
    if request.method=="POST":
        time.sleep(1)
        if hmac.compare_digest(request.form.get("pw","").encode(),PW.encode()):
            r=make_response(redirect("/")); r.set_cookie("lc",ser.dumps("ok"),httponly=True,secure=True,samesite="Lax",max_age=60*60*12); return r
        return render_template_string(LOGIN,css=CSS,bad=True),401
    return render_template_string(LOGIN,css=CSS,bad=False)
HOME="""<meta name=viewport content="width=device-width"><style>{{css}}</style><header><b>Label vs Spec Checker</b> <small style="color:#cfe">review aid · أداة مراجعة</small></header><main>
<div class=card><form id=f method=post action=/check enctype=multipart/form-data>
<label>Product spec / data sheet <small>(Excel .xlsx, CSV, Word .docx, or PDF table: Field | English | Arabic)</small></label><input type=file name=spec accept=".xlsx,.csv,.docx,.pdf" required>
<label>Label <small>(photo or PDF)</small></label><input type=file id=lab name=label accept="image/*,.pdf" required>
<p><button id=b>Check label</button> <small id=s></small></p></form>
<div class=warn>Reader: <b>{{reader}}</b>. Review aid only. Photos are sent to the reader provider for reading. Do not upload real company files unless approved.</div></div>
<script>
const f=document.getElementById('f');
f.addEventListener('submit',async e=>{e.preventDefault();const s=document.getElementById('s');s.textContent='Reading... can take up to a minute';document.getElementById('b').disabled=true;
const fd=new FormData(f);const file=document.getElementById('lab').files[0];
if(file&&file.type.startsWith('image/')){const bmp=await createImageBitmap(file);const k=Math.min(1,2000/Math.max(bmp.width,bmp.height));const c=document.createElement('canvas');c.width=Math.round(bmp.width*k);c.height=Math.round(bmp.height*k);c.getContext('2d').drawImage(bmp,0,0,c.width,c.height);
const blob=await new Promise(r=>c.toBlob(r,'image/jpeg',0.88));fd.set('label',blob,'label.jpg');}
const r=await fetch('/check',{method:'POST',body:fd});const t=await r.text();document.open();document.write(t);document.close();});
</script></main>"""
def tbl(rows):
    o="<table><tr><th>Field</th><th></th><th>Spec says</th><th>Label says</th><th>Status</th><th>Note / suggestion</th></tr>"
    for r in rows:
        ar="rtl" if r["lang"]=="ar" else ""
        lab=("<i>"+html.escape(r["label"])+"</i><br><span class=gtag>best guess, verify by eye ("+str(int((r.get("conf") or 0)*100))+"%)</span>") if r.get("guess") else html.escape(r["label"])
        o+=f'<tr><td>{html.escape(r["field"])}</td><td class=lang>{r["lang"].upper()}</td><td class="{ar}">{html.escape(r["spec"])}</td><td class="{ar}">{lab}</td><td><span class=pill style="background:{COL[r["status"]]}">{"Best guess" if r.get("guess") else r["status"]}</span></td><td class=note>{html.escape(r["note"])}{"<br><b>Suggested (for your review):</b> "+html.escape(r["fix"]) if r["fix"] else ""}</td></tr>'
    return o+"</table>"
REP="""<meta name=viewport content="width=device-width"><style>{{css}}</style><header class=noprint><b>Label vs Spec Checker</b> &nbsp;
<form method=post action=/export style="display:inline"><input type=hidden name=rows value="{{rj}}"><button style="background:#2e7d32">Export Excel</button></form>
<button style="background:#555" onclick="print()">Print / PDF</button> <a class=btn style="background:#555" href=/>New check</a></header><main>
<div class=top><div class=card><small>Label uploaded</small><br><img src="{{img}}"></div><div style="flex:1;min-width:320px"><div class="card sum"><b>{{n_issue}} of {{n}} lines need a human look</b> &nbsp;<small>Reader: {{reader}}</small><br><br>
{% for k,c in cnt %}<span style="background:{{COL[k]}}">{{k}}: {{c}}</span>{% endfor %}
<div class=warn>Review aid only. Not an approval and not a legal compliance verdict. A "Best guess" is never a confirmed match: check it by eye.</div></div>
<h3>Needs attention</h3>{{tbl(issues)|safe}}</div></div><h3>All lines</h3>{{tbl(rows)|safe}}</main>"""
@app.route("/")
def home(): return render_template_string(HOME,css=CSS,reader=("Hosted vision model ("+hosted.provider()+")") if hosted.provider() else "NOT CONFIGURED (no reader key)")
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
        return render_template_string(REP,css=CSS,COL=COL,img=f"data:{mime};base64,{data}",n=len(rows),n_issue=len(issues),cnt=[(k,cnt.get(k,0)) for k in COL],reader=lab["reader"],issues=issues,rows=rows,tbl=tbl,rj=json.dumps(rows,ensure_ascii=False))
    except Exception as e:
        return render_template_string("<style>{{css}}</style><main><div class=card><h3>Could not process the files</h3><p>{{e}}</p><a class=btn href=/>Back</a></div></main>",css=CSS,e=str(e)[:300]),400
    finally:
        import shutil; shutil.rmtree(d,ignore_errors=True)
@app.route("/export",methods=["POST"])
def export():
    import openpyxl; from openpyxl.styles import PatternFill,Font
    rows=json.loads(request.form["rows"]); wb=openpyxl.Workbook(); ws=wb.active; ws.title="Label check"
    ws.append(["Field","Lang","Spec says","Label says","Status","Note","Suggested correction (for human review)"])
    for r in rows:
        g=r.get("guess"); ws.append([r["field"],r["lang"].upper(),r["spec"],(r["label"]+"  [BEST GUESS - verify by eye]") if g else r["label"],"Best guess" if g else r["status"],r["note"],r["fix"]])
        ws.cell(ws.max_row,5).fill=PatternFill("solid",fgColor=COL[r["status"]].lstrip("#")); ws.cell(ws.max_row,5).font=Font(color="FFFFFF",bold=True)
    ws.append([]); ws.append(["Review aid only. Not an approval or compliance verdict."])
    b=io.BytesIO(); wb.save(b); b.seek(0); return send_file(b,as_attachment=True,download_name="label_check.xlsx")
