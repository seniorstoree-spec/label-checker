"""Product library: saved products with a reference spec and reference labels. Storage goes through storage.py only."""
import os, re, json, mimetypes, tempfile, shutil, time, secrets
from flask import request, redirect, render_template_string, abort, make_response, Response
import storage

LT = {
"nav_check": ("Quick check", "فحص سريع"),
"nav_lib": ("Product library", "مكتبة الأصناف"),
"lib_title": ("Product library", "مكتبة الأصناف"),
"lib_sub": ("Save each product once with its spec and reference labels, then check new labels against it.", "احفظ كل صنف مرة واحدة بمواصفاته وملصقاته المرجعية، ثم افحص أي ملصق جديد مقابله."),
"add": ("Add product", "إضافة صنف"),
"name": ("Product name", "اسم الصنف"),
"code": ("Code (optional)", "الكود (اختياري)"),
"notes": ("Notes (optional)", "ملاحظات (اختياري)"),
"save": ("Save", "حفظ"),
"open": ("Open", "فتح"),
"delete": ("Delete", "حذف"),
"del_conf": ("Delete this product and all its files?", "حذف الصنف وكل ملفاته؟"),
"empty": ("No products yet. Add the first one above.", "لا توجد أصناف بعد. أضف أول صنف من الأعلى."),
"has_spec": ("spec saved", "المواصفات محفوظة"),
"no_spec": ("no spec", "بدون مواصفات"),
"n_labels": ("reference labels", "ملصقات مرجعية"),
"back": ("Back to library", "رجوع للمكتبة"),
"spec_t": ("Saved spec", "المواصفات المحفوظة"),
"spec_none": ("No spec saved for this product yet.", "لا توجد مواصفات محفوظة لهذا الصنف بعد."),
"spec_up": ("Upload or replace the spec", "رفع أو استبدال المواصفات"),
"spec_up_h": ("(Excel, CSV, Word, PDF table, or a photo/scan: Field | English | Arabic)", "(Excel أو CSV أو Word أو جدول PDF أو صورة/مسح: الحقل | الإنجليزي | العربي)"),
"spec_file": ("File", "الملف"),
"spec_img_w": ("Read from a photo: check the rows against your sheet. Rows marked best guess may be misread.", "قُرئت من صورة: راجع السطور مع ورقتك. السطور المعلّمة بتخمين قد تكون مقروءة خطأ."),
"spec_del": ("Remove spec", "حذف المواصفات"),
"labels_t": ("Reference labels", "الملصقات المرجعية"),
"labels_none": ("No reference labels yet.", "لا توجد ملصقات مرجعية بعد."),
"label_up": ("Add reference label (image or PDF)", "إضافة ملصق مرجعي (صورة أو PDF)"),
"chk_t": ("Check a new label against this product", "فحص ملصق جديد مقابل هذا الصنف"),
"chk_label": ("New label", "الملصق الجديد"),
"chk_label_h": ("(photo or PDF)", "(صورة أو PDF)"),
"chk_spec": ("New spec (optional)", "مواصفات جديدة (اختياري)"),
"chk_spec_h": ("(used instead of the saved spec for this check only; the saved spec is not changed)", "(تُستخدم بدل المحفوظة في هذا الفحص فقط، ولا تتغير المحفوظة)"),
"chk_go": ("Check label", "افحص الملصق"),
"reading": ("Working... can take up to a minute", "جاري العمل... قد يستغرق حتى دقيقة"),
"edit": ("Details", "البيانات"),
"no_spec_err": ("This product has no saved spec. Add a spec to the product, or upload a new spec with the label.", "لا توجد مواصفات محفوظة لهذا الصنف. أضف مواصفات للصنف أو ارفع مواصفات جديدة مع الملصق."),
"not_persist": ("Storage is not connected: data is NOT saved between visits.", "التخزين غير متصل: البيانات لن تُحفظ بين الزيارات."),
"err": ("Could not complete", "تعذر إكمال العملية"),
"name_req": ("Enter a product name.", "اكتب اسم الصنف."),
"rows": ("rows", "سطر"),
"saved_spec_img": ("Saved spec image", "صورة المواصفات المحفوظة"),
"ref_t": ("Reference labels", "الملصقات المرجعية"),
}
def _L():
    l = request.cookies.get("ui", "ar"); return l if l in ("ar", "en") else "ar"
def lt(k):
    v = LT[k]; return v[1] if _L() == "ar" else v[0]

IMG_EXT = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff")

PAGE = """<!doctype html><html lang="{{L}}" dir="{{D}}"><meta charset=utf-8><meta name=viewport content="width=device-width"><style>{{css|safe}}
.nav a{color:#fff;margin-inline-end:14px;text-decoration:underline;font-size:14px}.prow{display:flex;gap:12px;align-items:center;justify-content:space-between;flex-wrap:wrap;border-bottom:1px solid #e3e3e3;padding:10px 0}
.prow:last-child{border-bottom:0}.thumbs{display:flex;gap:12px;flex-wrap:wrap}.thumbs figure{margin:0;max-width:230px}.thumbs img{max-width:230px;border:1px solid #ddd}
input[type=text],textarea{width:100%;padding:8px;border:1px solid #bbb;border-radius:6px;box-sizing:border-box;font:inherit}.danger{background:#c62828}.grey{background:#555}.inl{display:inline}</style>
<header><a class="sw noprint" href="/lang?l={{OL}}">{{OLN}}</a><b>{{T("title")}}</b> <span class="nav noprint">&nbsp; <a href="/">{{lt("nav_check")}}</a><a href="/library">{{lt("nav_lib")}}</a></span></header><main>
{% if not persist %}<div class=warn>{{lt("not_persist")}}</div>{% endif %}
{% if msg %}<div class=warn>{{msg}}</div>{% endif %}
{{body|safe}}
</main>
<script>
document.querySelectorAll('form.shr').forEach(f=>f.addEventListener('submit',async e=>{e.preventDefault();
const s=f.querySelector('.st');if(s)s.textContent={{lt('reading')|tojson}};f.querySelectorAll('button').forEach(b=>b.disabled=true);
const fd=new FormData(f);
for(const inp of f.querySelectorAll('input[type=file]')){const nm=inp.name;const files=[...inp.files];if(!files.length)continue;fd.delete(nm);
 for(const file of files){if(file.type.startsWith('image/')){try{const bmp=await createImageBitmap(file);const k=Math.min(1,2000/Math.max(bmp.width,bmp.height));const c=document.createElement('canvas');c.width=Math.round(bmp.width*k);c.height=Math.round(bmp.height*k);c.getContext('2d').drawImage(bmp,0,0,c.width,c.height);
 const blob=await new Promise(r=>c.toBlob(r,'image/jpeg',0.88));fd.append(nm,blob,nm+'.jpg');}catch(x){fd.append(nm,file,file.name);}}else fd.append(nm,file,file.name);}}
const r=await fetch(f.action,{method:'POST',body:fd});
if(r.redirected){location.href=r.url;return;}
const t=await r.text();document.open();document.write(t);document.close();}));
</script>"""

def register(app, d):
    ctx = d["ctx"]; T = d["T"]; run_report = d["run_report"]; read_spec_image = d["read_spec_image"]
    parse_spec = d["parse_spec"]; to_image = d["to_image"]; sr_html = d["sr_html"]; tfield = d["tfield"]

    def page(body, msg="", code=200):
        html = render_template_string(PAGE, body=body, msg=msg, lt=lt, persist=storage.configured(), **ctx())
        return html, code
    def R(tpl, **kw):
        return render_template_string(tpl, lt=lt, T=T, **kw)
    def find(idx, pid):
        for p in idx["products"]:
            if p["id"] == pid: return p
        abort(404)
    def furl(path): return "/f/" + path
    def save_upload(f, d_):
        ext = os.path.splitext(f.filename or "")[1].lower() or ".bin"
        p = f"{d_}/{secrets.token_hex(3)}{ext}"; f.save(p); return p
    def rows_to_spec(rows):
        scal, ing = [], []
        for x in rows:
            if x["field"].lower().startswith("ingredient"): ing.append({"en": x["en"], "ar": x["ar"]})
            else: scal.append((x["field"], x["en"], x["ar"]))
        return {"fields": scal, "ingredients": ing}
    def spec_to_rows(spec):
        out = [{"field": f, "en": en, "ar": ar, "conf": 1.0} for f, en, ar in spec["fields"]]
        for i, x in enumerate(spec["ingredients"], 1): out.append({"field": f"Ingredient {i}", "en": x["en"], "ar": x["ar"], "conf": 1.0})
        return out
    def mime_of(path): return mimetypes.guess_type(path)[0] or "application/octet-stream"
    def err(e, back="/library"):
        return page(R("<div class=card><h3>{{lt('err')}}</h3><p dir=ltr>{{e}}</p><a class=btn href='{{back}}'>{{T('back')}}</a></div>", e=str(e)[:300], back=back), code=400)

    @app.route("/f/<path:p>")
    def serve(p):
        if not p.startswith("files/") or ".." in p: abort(404)
        data = storage.get(p)
        if data is None: abort(404)
        return Response(data, mimetype=mime_of(p), headers={"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"})

    @app.route("/library")
    def library():
        idx = storage.load_index()
        body = R("""<div class=card><h2 style="margin-top:0">{{lt('lib_title')}}</h2><small>{{lt('lib_sub')}}</small>
<form method=post action=/library/add style="margin-top:12px"><label>{{lt('name')}}</label><input type=text name=name required maxlength=120>
<label>{{lt('code')}}</label><input type=text name=code maxlength=60><p><button>{{lt('add')}}</button></p></form></div>
<div class=card>{% if not products %}<p>{{lt('empty')}}</p>{% endif %}
{% for p in products %}<div class=prow><div><b>{{p.name}}</b>{% if p.code %} <small>({{p.code}})</small>{% endif %}<br><small>{% if p.spec %}{{lt('has_spec')}} ({{p.spec.rows|length}} {{lt('rows')}}){% else %}{{lt('no_spec')}}{% endif %} &middot; {{p.labels|length}} {{lt('n_labels')}}</small></div>
<a class=btn href="/p/{{p.id}}">{{lt('open')}}</a></div>{% endfor %}</div>""", products=sorted(idx["products"], key=lambda p: p["name"].lower()))
        return page(body)

    @app.route("/library/add", methods=["POST"])
    def add():
        name = (request.form.get("name") or "").strip()
        if not name: return page("", lt("name_req"), 400)
        idx = storage.load_index()
        p = {"id": storage.new_id(), "name": name[:120], "code": (request.form.get("code") or "").strip()[:60], "notes": "", "created": int(time.time()), "spec": None, "labels": []}
        idx["products"].append(p); storage.save_index(idx)
        return redirect("/p/" + p["id"])

    @app.route("/p/<pid>")
    def product(pid):
        idx = storage.load_index(); p = find(idx, pid)
        spec = p.get("spec")
        body = R("""<p><a class="btn grey" href=/library>{{lt('back')}}</a></p>
<div class=card><h2 style="margin-top:0">{{p.name}}</h2>
<form method=post action="/p/{{p.id}}/edit"><label>{{lt('name')}}</label><input type=text name=name value="{{p.name}}" required maxlength=120>
<label>{{lt('code')}}</label><input type=text name=code value="{{p.code}}" maxlength=60><label>{{lt('notes')}}</label><textarea name=notes rows=2 maxlength=500>{{p.notes}}</textarea>
<p><button>{{lt('save')}}</button></p></form></div>

<div class=card><h3 style="margin-top:0">{{lt('chk_t')}}</h3>
<form class=shr method=post action="/p/{{p.id}}/check" enctype=multipart/form-data>
<label>{{lt('chk_label')}} <small>{{lt('chk_label_h')}}</small></label><input type=file name=label accept="image/*,.pdf" required>
<label>{{lt('chk_spec')}} <small>{{lt('chk_spec_h')}}</small></label><input type=file name=spec accept=".xlsx,.csv,.docx,.pdf,image/*">
<p><button>{{lt('chk_go')}}</button> <small class=st></small></p></form></div>

<div class=card><h3 style="margin-top:0">{{lt('spec_t')}}</h3>
{% if not spec %}<p>{{lt('spec_none')}}</p>{% else %}
{% if spec.src=='image' %}<div class=warn>{{lt('spec_img_w')}}</div><div class=top><div><small>{{lt('saved_spec_img')}}</small><br><img src="{{furl(spec.file)}}"></div><div style="flex:1;min-width:320px">{{srh|safe}}</div></div>
{% else %}<small>{{spec.fname}}</small>{{srh|safe}}{% endif %}
<form method=post action="/p/{{p.id}}/spec/delete" onsubmit="return confirm({{lt('del_conf')|tojson}})" style="margin-top:8px"><button class="grey">{{lt('spec_del')}}</button></form>{% endif %}
<form class=shr method=post action="/p/{{p.id}}/spec" enctype=multipart/form-data style="margin-top:12px"><label>{{lt('spec_up')}} <small>{{lt('spec_up_h')}}</small></label><input type=file name=spec accept=".xlsx,.csv,.docx,.pdf,image/*" required>
<p><button>{{lt('save')}}</button> <small class=st></small></p></form></div>

<div class=card><h3 style="margin-top:0">{{lt('labels_t')}}</h3>
{% if not p.labels %}<p>{{lt('labels_none')}}</p>{% endif %}
<div class=thumbs>{% for l in p.labels %}<figure><a href="{{furl(l.path)}}" target=_blank><img src="{{furl(l.path)}}"></a>
<form method=post action="/p/{{p.id}}/label/{{l.id}}/delete" onsubmit="return confirm({{lt('del_conf')|tojson}})"><button class="danger" style="padding:4px 12px;font-size:13px">{{lt('delete')}}</button></form></figure>{% endfor %}</div>
<form class=shr method=post action="/p/{{p.id}}/label" enctype=multipart/form-data style="margin-top:12px"><label>{{lt('label_up')}}</label><input type=file name=label accept="image/*,.pdf" multiple required>
<p><button>{{lt('save')}}</button> <small class=st></small></p></form></div>

<div class=card><form method=post action="/p/{{p.id}}/delete" onsubmit="return confirm({{lt('del_conf')|tojson}})"><button class="danger">{{lt('delete')}} {{p.name}}</button></form></div>""",
            p=p, spec=spec, furl=furl, srh=sr_html(spec["rows"]) if spec else "")
        return page(body)

    @app.route("/p/<pid>/edit", methods=["POST"])
    def edit(pid):
        idx = storage.load_index(); p = find(idx, pid)
        n = (request.form.get("name") or "").strip()
        if n: p["name"] = n[:120]
        p["code"] = (request.form.get("code") or "").strip()[:60]; p["notes"] = (request.form.get("notes") or "").strip()[:500]
        storage.save_index(idx); return redirect("/p/" + pid)

    @app.route("/p/<pid>/spec", methods=["POST"])
    def set_spec(pid):
        idx = storage.load_index(); p = find(idx, pid); d_ = tempfile.mkdtemp()
        try:
            f = request.files["spec"]; path = save_upload(f, d_)
            if path.lower().endswith(IMG_EXT): _, rows = read_spec_image(path); src = "image"
            else: rows = spec_to_rows(parse_spec(path)); src = "file"
            ext = os.path.splitext(path)[1]; fp = f"files/{pid}/spec-{secrets.token_hex(3)}{ext}"
            storage.put(fp, open(path, "rb").read(), mime_of(path))
            old = (p.get("spec") or {}).get("file")
            p["spec"] = {"rows": rows, "src": src, "file": fp, "fname": os.path.basename(f.filename or "spec")[:80], "updated": int(time.time())}
            storage.save_index(idx); storage.delete([old])
            return redirect("/p/" + pid)
        except Exception as e:
            return err(e, "/p/" + pid)
        finally:
            shutil.rmtree(d_, ignore_errors=True)

    @app.route("/p/<pid>/spec/delete", methods=["POST"])
    def del_spec(pid):
        idx = storage.load_index(); p = find(idx, pid); old = (p.get("spec") or {}).get("file"); p["spec"] = None
        storage.save_index(idx); storage.delete([old]); return redirect("/p/" + pid)

    @app.route("/p/<pid>/label", methods=["POST"])
    def add_label(pid):
        idx = storage.load_index(); p = find(idx, pid); d_ = tempfile.mkdtemp()
        try:
            for f in request.files.getlist("label"):
                if not f.filename: continue
                img = to_image(save_upload(f, d_)); ext = os.path.splitext(img)[1].lower() or ".png"
                if ext not in (".png", ".jpg", ".jpeg"): ext = ".png"
                lid = secrets.token_hex(3); fp = f"files/{pid}/label-{lid}{ext}"
                storage.put(fp, open(img, "rb").read(), mime_of(fp))
                p["labels"].append({"id": lid, "path": fp, "name": os.path.basename(f.filename)[:80]})
            storage.save_index(idx); return redirect("/p/" + pid)
        except Exception as e:
            return err(e, "/p/" + pid)
        finally:
            shutil.rmtree(d_, ignore_errors=True)

    @app.route("/p/<pid>/label/<lid>/delete", methods=["POST"])
    def del_label(pid, lid):
        idx = storage.load_index(); p = find(idx, pid)
        gone = [l["path"] for l in p["labels"] if l["id"] == lid]; p["labels"] = [l for l in p["labels"] if l["id"] != lid]
        storage.save_index(idx); storage.delete(gone); return redirect("/p/" + pid)

    @app.route("/p/<pid>/delete", methods=["POST"])
    def del_product(pid):
        idx = storage.load_index(); p = find(idx, pid)
        files = [l["path"] for l in p["labels"]] + [(p.get("spec") or {}).get("file")]
        idx["products"] = [x for x in idx["products"] if x["id"] != pid]
        storage.save_index(idx); storage.delete(files); return redirect("/library")

    @app.route("/p/<pid>/check", methods=["POST"])
    def check_product(pid):
        idx = storage.load_index(); p = find(idx, pid); d_ = tempfile.mkdtemp()
        try:
            lab = save_upload(request.files["label"], d_)
            nf = request.files.get("spec")
            srows = None; sdata = ""
            if nf and nf.filename:
                sp = save_upload(nf, d_)
                if sp.lower().endswith(IMG_EXT):
                    spec, srows = read_spec_image(sp)
                    sdata = "data:" + mime_of(sp) + ";base64," + __import__("base64").b64encode(open(sp, "rb").read()).decode()
                else: spec = parse_spec(sp)
            elif p.get("spec"):
                s = p["spec"]; spec = rows_to_spec(s["rows"])
                if s["src"] == "image": srows = s["rows"]; sdata = furl(s["file"])
            else:
                return err(lt("no_spec_err"), "/p/" + pid)
            extra = {"refs": [furl(l["path"]) for l in p["labels"]], "pname": p["name"]}
            return run_report(lab, spec, srows, sdata, extra)
        except Exception as e:
            return err(e, "/p/" + pid)
        finally:
            shutil.rmtree(d_, ignore_errors=True)
