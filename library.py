"""Product library: saved products with a reference spec and reference labels. Storage goes through storage.py only."""
import os, re, json, mimetypes, tempfile, shutil, time, secrets
from flask import request, redirect, render_template_string, abort, make_response, Response
import storage

LT = {
"nav_check": ("Quick check", "فحص سريع"),
"qc_sub": ("Upload a spec and a label, get the differences in a minute", "ارفع المواصفات والملصق واعرف الفروق في دقيقة"),
"depts":("Production departments","الأقسام الإنتاجية"),
"dept":("Production department","القسم الإنتاجي"),
"dept_name":("Department name","اسم القسم"),
"dept_none":("No department","بدون قسم"),
"dept_add":("Add department","إضافة قسم"),
"dept_del":("Delete department (products stay, unassigned)","حذف القسم (الأصناف تبقى بدون قسم)"),
"add_in":("Add a product in department","إضافة صنف في القسم"),
"add_dept_side":("Add department","إضافة قسم"),
"dept_first":("Step 1: create a production department (e.g. Petit Four). Step 2: open it and add its products.","الخطوة ١: أنشئ القسم الإنتاجي (مثل: بيتي فور). الخطوة ٢: افتحه وأضف أصنافه بداخله."),
"dept_pick":("Press \"Add product\" next to a department to add a product inside it.","اضغط \"إضافة صنف\" بجانب القسم لإضافة صنف بداخله."),
"dept_req":("Choose a department first, then add the product inside it.","اختر القسم أولًا ثم أضف الصنف بداخله."),
"dept_add_prod":("Add product","إضافة صنف"),
"dept_open":("Products in this department","أصناف هذا القسم"),
"dept_empty":("No products in this department yet.","لا توجد أصناف في هذا القسم بعد."),
"dept_exists":("This department already exists.","هذا القسم موجود بالفعل."),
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
"empty_ready": ("The library is empty and ready. Start with your first product.", "المكتبة فاضية وجاهزة، ابدأ بأول صنف."),
"unavail": ("The library can't be read right now. Your products are saved; the storage is not answering. Try again in a little while.", "مكتبة الأصناف مش متاحة دلوقتي. الأصناف محفوظة، بس المخزن مش بيرد. جرّب تاني بعد شوية."),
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
"chk_label_h": ("(any format: photo, PDF, Word, Excel or text)", "(أي صيغة: صورة أو PDF أو Word أو Excel أو نص)"),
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
"search":("Search products...","ابحث في الأصناف..."),
"nores":("No matching products.","لا توجد نتائج."),
"s1":("1. Reference spec","١) المواصفات المرجعية"),
"s2":("2. Reference labels","٢) الملصقات المرجعية"),
"s3":("Check a new label against this product","افحص ملصقًا جديدًا مقابل هذا الصنف"),
"add_spec_opt":("Spec file or photo (optional, can be added later)","ملف المواصفات أو صورة (اختياري، ويمكن إضافته لاحقًا)"),
"add_lab_opt":("Reference labels, images or PDF (optional)","الملصقات المرجعية، صور أو PDF (اختياري)"),
"pick":("Choose file","اختر ملفًا"),
"home_hint":("Pick a product from the list, or add a new one.","اختر صنفًا من القائمة، أو أضف صنفًا جديدًا."),
"unread":("Saved but NOT read: this file type cannot be parsed. It cannot be used for comparison. Upload Excel, CSV, Word, PDF or an image instead.","تم حفظ الملف لكن لم يُقرأ: هذا النوع لا يمكن تحليله، ولا يصلح للمقارنة. ارفع Excel أو CSV أو Word أو PDF أو صورة بدلًا منه."),
"file_tile":("Saved file (not shown)","ملف محفوظ (غير معروض)"),
"lab_unread":("This file type cannot be read as a label. Use an image, PDF, Word, Excel or a text file.","لا يمكن قراءة هذا النوع كملصق. استخدم صورة أو PDF أو Word أو Excel أو ملف نصي."),
"lab_saved_file":("Saved as a file only (not an image): it is stored but not shown or compared.","حُفظ كملف فقط (ليس صورة): محفوظ لكنه غير معروض ولا يُقارن."),
"too_big":("File is too large (limit about 4.5 MB per upload). Use a smaller file or a photo.","الملف كبير جدًا (الحد حوالي 4.5 ميجا لكل رفع). استخدم ملفًا أصغر أو صورة."),
"spec_err_saved":("The product was created, but the spec could not be saved:","تم إنشاء الصنف لكن تعذر حفظ المواصفات:"),
"open_file":("Open file","فتح الملف"),
"ref_t": ("Reference labels", "الملصقات المرجعية"),
"edit_rows": ("Edit the saved data", "تعديل البيانات المحفوظة"),
"add_row": ("Add row", "إضافة سطر"),
"rows_req": ("Enter at least one row with a field name and a value.", "أدخل سطرًا واحدًا على الأقل فيه اسم الحقل وقيمة."),
"rows_hint": ("Fix any misread value, remove a row with \u00d7, or add a missing row. For a new ingredient name the field Ingredient then its number, e.g. Ingredient 5.", "صحّح أي قيمة مقروءة خطأ، احذف سطرًا بعلامة ×، أو أضف سطرًا ناقصًا. لإضافة مكوّن جديد سمِّ الحقل Ingredient ثم رقمه، مثل Ingredient 5."),
"man_t": ("Enter the reference data by hand", "أدخل الداتا المرجعية بإيدك"),
"man_sub": ("Type the field and its value. This is the data the label is compared against.", "اكتب اسم الحقل وقيمته. دي البيانات اللي الملصق بيتقارن بيها."),
"man_names": ("Field names are the same ones in your spec sheet; they show in Arabic in the result.", "أسماء الحقول زي ما هي في ورقة المواصفات، وبتظهر بالعربي في النتيجة."),
"man_save": ("Save as the product's reference", "احفظ كمرجع للصنف"),
"man_repl": ("Saving replaces the reference data saved for this product.", "الحفظ يستبدل الداتا المرجعية المحفوظة للصنف."),
"man_paste": ("Or paste the rows, one per line: Field | English | Arabic, or Field: value", "أو الصق الأسطر، سطر لكل حقل: الحقل | الإنجليزي | العربي، أو الحقل: القيمة"),
"man_paste_go": ("Add the pasted rows", "أضف الأسطر الملصقة"),
"man_none": ("No reference data yet. Type it below, or upload a spec file.", "لا توجد داتا مرجعية بعد. اكتبها تحت، أو ارفع ملف مواصفات."),
"man_ok": ("Reference data saved: {n} rows. Labels are compared against it.", "تم حفظ الداتا المرجعية: {n} سطر. الملصقات بتتقارن بيها."),
"man_src": ("Typed by hand", "مكتوبة بالإيد"),
"man_need": ("Enter at least one row with a field name and a value.", "أدخل سطرًا واحدًا على الأقل فيه اسم الحقل وقيمة."),
"man_open": ("Manual entry", "إدخال يدوي"),
"man_fmt": ("One field per line: field | english | arabic, or field: value. Paste the whole sheet at once if you like.", "كل حقل في سطر: الحقل | الإنجليزي | العربي، أو الحقل: القيمة. وتقدر تلزق الشيت كله مرة واحدة."),
"man_ph": ("Product Name | Mixed Pack 1 Kg | علبة مشكل 1 ك\nShelf Life | 7 months | ٧ شهور\nBarcode: 6224008630401", "Product Name | Mixed Pack 1 Kg | علبة مشكل 1 ك\nShelf Life | 7 months | ٧ شهور\nBarcode: 6224008630401"),
"man_bad_t": ("Some lines could not be read", "فيه سطور مش مفهومة"),
"man_bad_sub": ("Nothing was saved. Fix these lines and save again.", "مفيش حاجة اتحفظت. صلّح السطور دي واحفظ تاني."),
"man_add_save": ("Add the product and save the reference data", "أضف الصنف واحفظ الداتا المرجعية"),
"man_loose": ("{k} lines are kept as text exactly as you wrote them.", "{k} سطر محفوظ كنص زي ما كتبته."),
"man_raw": ("The text you pasted, exactly as written", "النص اللي لزقته زي ما هو"),
}
def _L():
    l = request.cookies.get("ui", "ar"); return l if l in ("ar", "en") else "ar"
def lt(k):
    v = LT[k]; return v[1] if _L() == "ar" else v[0]

IMG_EXT = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff")

SHR_JS = "<script>" + __import__("hosted").SPEC_JS + """
document.querySelectorAll('form.shr').forEach(f=>f.addEventListener('submit',async e=>{e.preventDefault();
const s=f.querySelector('.st');if(s)s.textContent=document.body.dataset.reading||'...';f.querySelectorAll('button').forEach(b=>b.disabled=true);
const fd=new FormData(f);
for(const inp of f.querySelectorAll('input[type=file]')){const nm=inp.name;const files=[...inp.files];if(!files.length)continue;fd.delete(nm);
 for(const file of files){if(file.type.startsWith('image/')){try{const bmp=await createImageBitmap(file);const k=Math.min(1,2000/Math.max(bmp.width,bmp.height));const c=document.createElement('canvas');c.width=Math.round(bmp.width*k);c.height=Math.round(bmp.height*k);c.getContext('2d').drawImage(bmp,0,0,c.width,c.height);
 const blob=await new Promise(r=>c.toBlob(r,'image/jpeg',0.88));fd.append(nm,blob,nm+'.jpg');}catch(x){fd.append(nm,file,file.name);}}else fd.append(nm,file,file.name);}}
const spf=fd.get('spec');const isimg=spf&&spf.size&&(spf.type||'').startsWith('image/');const dfr=/[/](spec|library[/]add)$/.test(new URL(f.action).pathname);if(isimg&&dfr){fd.set('defer','1');}else if(isimg){try{fd.set('spec_rows',JSON.stringify(await specPre(spf,s)));}catch(x){alert(x.message);location.reload();return;}}
const r=await fetch(f.action,{method:'POST',body:fd});
if(r.status==413){alert(document.body.dataset.big);location.reload();return;}
if(r.redirected){location.href=r.url;return;}
const t=await r.text();document.open();document.write(t);document.close();}));
</script>"""
SIDE = """<a class="qcard{{ ' on' if active=='quick' else '' }}" href="/"><span class=qi>&#9889;</span><span class=qt><b>{{lt('nav_check')}}</b><small>{{lt('qc_sub')}}</small></span><span class=qa>&#8250;</span></a>
<div class=side-h><b>{{lt('lib_title')}}</b><a class=btn-sm href="/library">+ {{lt('add_dept_side')}}</a></div>
<input type=search id=sq class=sq placeholder="{{lt('search')}}" autocomplete=off>
<div id=cards class=cards>{% macro card(p) %}<a class="pc{{ ' act' if p.id==active else '' }}" href="/p/{{p.id}}" data-k="{{ (p.name ~ ' ' ~ p.code) }}"><b>{{p.name}}</b>{% if p.code %}<small>{{p.code}}</small>{% endif %}
<span class=badges><i class="{{ 'ok' if p.spec else 'no' }}">{{ lt('has_spec') if p.spec else lt('no_spec') }}</i><i>{{p.labels|length}} {{lt('n_labels')}}</i></span></a>{% endmacro %}
{% for g in groups %}<details class=dg open><summary>{{g.name or lt('dept_none')}} <span class=dn>{{g['items']|length}}</span></summary>{% for p in g['items'] %}{{ card(p) }}{% else %}<p class=nores>{{lt('dept_empty')}}</p>{% endfor %}{% if g.name %}<a class=btn-sm style="display:inline-block;margin:4px 0 8px" href="/library?dept={{g.name|urlencode}}">+ {{lt('dept_add_prod')}}</a>{% endif %}</details>{% endfor %}</div>
<p id=nores class=nores hidden>{{lt('nores')}}</p>{% if not products and not groups %}<p class=nores>{{lt('empty')}}</p>{% endif %}
<script>(function(){const q=document.getElementById('sq');if(!q)return;const n=s=>(s||'').toLowerCase().replace(/[\u064B-\u0652\u0640]/g,'').replace(/[أإآ]/g,'ا').replace(/ة/g,'ه').replace(/ى/g,'ي');
q.addEventListener('input',()=>{const v=n(q.value.trim());let c=0;document.querySelectorAll('#cards .pc').forEach(a=>{const m=!v||n(a.dataset.k).includes(v);a.style.display=m?'':'none';if(m)c++;});document.querySelectorAll('#cards .dg').forEach(g=>{const any=[...g.querySelectorAll('.pc')].some(a=>a.style.display!=='none');g.style.display=(any||!v)?'':'none';if(v&&any)g.open=true;});document.getElementById('nores').hidden=c>0;});})();</script>"""
PAGE = """<!doctype html><html lang="{{L}}" dir="{{D}}"><meta charset=utf-8><meta name=viewport content="width=device-width"><style>{{css|safe}}</style><body data-reading="{{lt('reading')}}" data-big="{{lt('too_big')}}">
<header><a class="sw noprint" href="/lang?l={{OL}}">{{OLN}}</a><b>{{T("title")}}</b> <span class="nav noprint">&nbsp; <a href="/">{{lt("nav_check")}}</a></span></header>
<div class=layout><aside class=side>{{sb|safe}}</aside><div class=content>
{% if not persist %}<div class=warn>{{lt("not_persist")}}</div>{% endif %}
{% if msg %}<div class=warn>{{msg}}</div>{% endif %}
{{body|safe}}
</div></div>
""" + SHR_JS

def register(app, d):
    ctx = lambda: d["ctx"](); T = lambda k: d["T"](k); run_report = lambda *a: d["run_report"](*a)
    read_spec_image = lambda p: d["read_spec_image"](p); parse_spec = lambda p: d["parse_spec"](p)
    to_image = lambda p: d["to_image"](p); sr_html = lambda r: d["sr_html"](r)
    read_spec_text = lambda x: d["read_spec_text"](x)
    PARSE_SPEC = (".xlsx", ".xlsm", ".csv", ".txt", ".docx", ".pdf")
    LABEL_OK = IMG_EXT + (".pdf", ".docx", ".xlsx", ".xlsm", ".txt", ".csv")

    def R(tpl, **kw):
        return render_template_string(tpl, lt=lt, T=T, **kw)
    def sidebar_html(active=""):
        try: idx = storage.load_index()
        except Exception: return "<p class=nores>storage unavailable</p>"
        prods = sorted(idx.get("products") or [], key=lambda p: (p.get("name") or "").lower())
        names = list(idx.get("depts") or [])
        for p in prods:
            if p.get("dept") and p["dept"] not in names: names.append(p["dept"])
        groups = [{"name": n, "items": [p for p in prods if p.get("dept") == n]} for n in names]
        un = [p for p in prods if not p.get("dept")]
        if un: groups.append({"name": "", "items": un})
        return R(SIDE, products=prods, groups=groups, active=active)
    d["sidebar_html"] = sidebar_html
    def page(body, msg="", code=200, active=""):
        html = render_template_string(PAGE, body=body, msg=msg, lt=lt, persist=storage.configured(), sb=sidebar_html(active), **ctx())
        return html, code
    def get_product(pid):
        for fresh in (True,):          # never a cached index: a check right after a save must see the save
            idx = storage.load_index(fresh=fresh)
            for p in (idx.get("products") or []):
                if p["id"] == pid: return idx, p
        abort(404)
    def furl(path): return "/f/" + path
    def save_upload(f, d_):
        ext = os.path.splitext(f.filename or "")[1].lower() or ".bin"
        p = f"{d_}/{secrets.token_hex(3)}{ext}"; f.save(p); return p
    def current_reference_rows(spec):
        """Rebuild a known full-text format for display and checking, without rewriting the saved entry."""
        from checker import plain_reference_rows
        if spec.get("src")=="manual" and spec.get("text"):
            rows=plain_reference_rows(spec["text"])
            if rows: return rows,True
        return spec.get("rows") or [],False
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
    def err(e, back="/library", active=""):
        return page(R("<div class=card><h3>{{lt('err')}}</h3><p>{{e}}</p><a class=btn href='{{back}}'>{{T('back')}}</a></div>", e=str(e)[:300], back=back), code=400, active=active)

    AR_FIELDS = {"الاسم": "Product Name", "المكونات": "Ingredients", "مسببات الحساسية": "Allergens",
             "الوزن الصافي": "Net Weight", "مدة الصلاحية": "Shelf Life", "الباركود": "Barcode",
             "بلد المنشأ": "Origin", "بلد المنشا": "Origin", "المواصفة": "Standard",
             "تاريخ الإنتاج": "Production Date", "تاريخ الانتاج": "Production Date",
             "تاريخ الانتهاء": "Expiry Date", "سعر": "Price"}
    EN_FIELDS = {"product name": "Product Name", "shelf life": "Shelf Life", "barcode": "Barcode",
                 "net weight": "Net Weight", "allergens": "Allergens", "standard": "Standard",
                 "origin": "Origin", "country of origin": "Origin", "ingredients": "Ingredients",
                 "production date": "Production Date", "manufacturing date": "Manufacturing Date",
                 "expiry date": "Expiry Date"}
    def _is_ar(x): return any("\u0600" <= ch <= "\u06ff" for ch in (x or ""))
    def _field_name(f):
        f = (f or "").strip().strip(":").strip()
        m = re.match(r"^(?:مكوّن|مكون|ingredient)\s*(\d+)$", f, re.I)
        if m: return "Ingredient " + m.group(1)
        if f in AR_FIELDS: return AR_FIELDS[f]
        return EN_FIELDS.get(f.lower(), f)
    KNOWN = set(AR_FIELDS.values()) | set(EN_FIELDS.values()) | {"Ingredients", "Product Name"}
    def _strip_bullet(x):
        x = (x or "").strip()
        x = re.sub(r"^[\-\*\u2022\u00b7\u25aa\u25cf\u25a0]+\s*", "", x)
        x = re.sub(r"^\(?\d{1,3}\)?[\.\)\-]\s+", "", x)
        x = re.sub(r"^[\u0660-\u0669]{1,3}[\.\)\-]\s+", "", x)
        return x.strip()
    def _split_line(x):
        if "\t" in x: return [y.strip() for y in x.split("\t")]
        if "|" in x: return [y.strip() for y in x.split("|")]
        if ":" in x or "\uff1a" in x or "=" in x:
            cut = min([i for i in (x.find(":"), x.find("\uff1a"), x.find("=")) if i >= 0])
            return [x[:cut].strip(), x[cut + 1:].strip()]
        if "," in x: return [y.strip() for y in x.split(",")]
        return []
    def read_box(text):
        """What he pastes is read the way an uploaded sheet is read. If the reader is unavailable, the plain parse still saves everything."""
        from checker import plain_reference_rows
        known=plain_reference_rows(text)
        if known: return known
        try:
            rows = read_spec_text(text)
            if rows: return rows
        except Exception:
            pass
        return parse_box(text)[0]
    def parse_box(text):
        """One box in, rows out, and whatever is not a field comes back as text. Nothing he types is refused."""
        rows, loose = [], []
        lines = (text or "").splitlines()
        i = 0
        while i < len(lines):
            raw = lines[i]; i += 1
            line = _strip_bullet(raw)
            if not line: continue
            low = line.lower()
            if (low.startswith("field") or line.startswith("\u0627\u0644\u062d\u0642\u0644")) and ("|" in line or "\t" in line or "," in line):
                continue
            parts = _split_line(line)
            if len(parts) >= 2 and parts[0] and (parts[1] or (len(parts) > 2 and parts[2])):
                field = _field_name(parts[0])
                if len(parts) == 2:
                    val = parts[1]
                    en, ar = ("", val) if _is_ar(val) else (val, "")
                else:
                    en, ar = parts[1], parts[2]
                rows.append({"field": field[:80], "en": en[:20000], "ar": ar[:20000], "conf": 1.0})
                continue
            if len(parts) == 2 and parts[0] and not parts[1]:
                field = _field_name(parts[0]); block = []
                while i < len(lines):
                    nxt = _strip_bullet(lines[i])
                    if not nxt: i += 1; continue
                    np = _split_line(nxt)
                    if len(np) >= 2 and np[0] and np[1] and _field_name(np[0]) in KNOWN: break
                    block.append(nxt); i += 1
                if block:
                    val = " ".join(block)
                    en, ar = ("", val) if _is_ar(val) else (val, "")
                    rows.append({"field": field[:80], "en": en[:20000], "ar": ar[:20000], "conf": 1.0})
                    continue
            if re.fullmatch(r"\d{8,14}", line):
                rows.append({"field": "Barcode", "en": line, "ar": "", "conf": 1.0}); continue
            m = re.fullmatch(r"(\d{1,3})\s*(\u0634\u0647\u0648\u0631|\u0623\u0634\u0647\u0631|\u0634\u0647\u0631|months?|month)", line, re.I)
            if m:
                rows.append({"field": "Shelf Life", "en": "" if _is_ar(line) else line, "ar": line if _is_ar(line) else "", "conf": 1.0}); continue
            m = re.fullmatch(r"(\u0635\u0646\u0639 \u0641\u064a|\u0635\u0646\u0639 \u0641\u0649|Made in)\s+[\w\u0600-\u06ff ]{2,40}", line, re.I)
            if m:
                rows.append({"field": "Origin", "en": "" if _is_ar(line) else line, "ar": line if _is_ar(line) else "", "conf": 1.0}); continue
            loose.append(raw.rstrip())
        return rows, loose
    def box_from_rows(rows):
        return "\n".join(" | ".join([r.get("field", "") or "", r.get("en", "") or "", r.get("ar", "") or ""]).rstrip() for r in (rows or []))
    def rows_from_form():
        rows = []
        for f, en, ar in zip(request.form.getlist("field"), request.form.getlist("en"), request.form.getlist("ar")):
            f = (f or "").strip()[:80]; en = (en or "").strip()[:20000]; ar = (ar or "").strip()[:20000]
            if not f or not (en or ar): continue
            rows.append({"field": f, "en": en, "ar": ar, "conf": 1.0})
        return rows
    def store_spec(p, pid, f, d_):
        """Parse and store a spec file of any type. Unparseable types are stored and flagged, never dropped silently."""
        path = save_upload(f, d_); ext = os.path.splitext(path)[1].lower()
        raw = open(path, "rb").read()
        fp = f"files/{pid}/spec-{secrets.token_hex(3)}{ext}"
        pend = False
        if ext in IMG_EXT and request.form.get("defer"): rows = []; src = "image"; pend = True
        elif ext in IMG_EXT: _, rows = read_spec_image(path); src = "image"
        elif ext in PARSE_SPEC: rows = spec_to_rows(parse_spec(path)); src = "file"
        else: rows = []; src = "stored"
        storage.put(fp, raw, mime_of(path))
        old = (p.get("spec") or {}).get("file")
        p["spec"] = {"rows": rows, "src": src, "file": fp, "fname": os.path.basename(f.filename or "spec")[:80], "updated": int(time.time()), "pending": pend}
        return old
    def store_labels(p, pid, files, d_):
        for f in files:
            if not f.filename: continue
            path = save_upload(f, d_); ext = os.path.splitext(path)[1].lower(); lid = secrets.token_hex(3)
            if ext in IMG_EXT + (".pdf",):
                img = to_image(path); e2 = os.path.splitext(img)[1].lower()
                if e2 not in (".png", ".jpg", ".jpeg"): e2 = ".png"
                fp = f"files/{pid}/label-{lid}{e2}"; storage.put(fp, open(img, "rb").read(), mime_of(fp)); kind = "image"
            else:
                fp = f"files/{pid}/label-{lid}{ext}"; storage.put(fp, open(path, "rb").read(), mime_of(path)); kind = "file"
            p["labels"].append({"id": lid, "path": fp, "name": os.path.basename(f.filename)[:80], "kind": kind})

    def save_quick(name, code, fspec, flab):
        idx = storage.load_index(fresh=True)
        p = {"id": storage.new_id(), "name": name.strip()[:120], "code": (code or "").strip()[:60], "notes": "", "created": int(time.time()), "spec": None, "labels": []}
        idx["products"].append(p); d_ = tempfile.mkdtemp(); probs = []
        try:
            try: fspec.stream.seek(0); store_spec(p, p["id"], fspec, d_)
            except Exception as e: probs.append("spec: " + str(e)[:200])
            try: flab.stream.seek(0); store_labels(p, p["id"], [flab], d_)
            except Exception as e: probs.append("label: " + str(e)[:200])
            storage.save_index(idx)
        finally:
            shutil.rmtree(d_, ignore_errors=True)
        return p["id"], probs
    d["save_quick"] = save_quick

    @app.route("/f/<path:p>")
    def serve(p):
        if not p.startswith("files/") or ".." in p: abort(404)
        data = storage.get(p)
        if data is None: abort(404)
        m = mime_of(p); h = {"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"}
        if not (m.startswith("image/") or m == "application/pdf"): h["Content-Disposition"] = "attachment"
        return Response(data, mimetype=m, headers=h)

    @app.route("/library")
    def library():
        idx = storage.load_index(fresh=True); depts = _depts(idx)
        # An empty index because the store refused the read is not an empty library: say which one it is.
        unavail = (not (idx.get("products") or [])) and bool(storage.recent_errors())
        chips = [("الاسم", "Product Name"), ("مدة الصلاحية", "Shelf Life"), ("الباركود", "Barcode"), ("الوزن الصافي", "Net Weight"), ("مسببات الحساسية", "Allergens"), ("المواصفة", "Standard"), ("بلد المنشأ", "Origin"), ("مكوّن 1", "Ingredient 1")]
        if _L() == "en": chips = [("Name", "Product Name"), ("Shelf life", "Shelf Life"), ("Barcode", "Barcode"), ("Net weight", "Net Weight"), ("Allergens", "Allergens"), ("Standard", "Standard"), ("Origin", "Origin"), ("Ingredient 1", "Ingredient 1")]
        mrows = [{"field": "", "en": "", "ar": "", "conf": 1.0} for _ in range(3)]
        cur = (request.args.get("dept") or "").strip()
        if cur not in depts: cur = ""
        prods = sorted(idx.get("products") or [], key=lambda p: (p.get("name") or "").lower())
        groups = [{"name": n, "items": [p for p in prods if p.get("dept") == n]} for n in depts]
        note = ""
        if not prods and not depts and not unavail:
            note = ('<div class=card style="border-left:4px solid #d97706;background:#fff8e6">'
                    '<b>%s</b></div>') % lt("empty_ready")
        body = note + R("""<div class=card id=depts><h2 style="margin-top:0">{{lt('depts')}}</h2><small>{{lt('dept_first')}}</small>
<form method=post action=/dept/add style="display:flex;gap:8px;flex-wrap:wrap;margin-top:10px"><input type=text name=dname required maxlength=80 placeholder="{{lt('dept_name')}}" style="flex:1;min-width:200px"><button>{{lt('dept_add')}}</button></form>
{% if groups %}<p><small>{{lt('dept_pick')}}</small></p>{% endif %}
{% for g in groups %}<div style="border-top:1px solid #eee;padding:8px 0{{ ';background:#f3f8ff' if g.name==cur else '' }}"><div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap"><b>{{g.name}} <span class=dn>{{g['items']|length}}</span></b>
<span style="display:flex;gap:6px"><a class=btn-sm href="/library?dept={{g.name|urlencode}}#addp">+ {{lt('dept_add_prod')}}</a>
<form method=post action=/dept/delete onsubmit="return confirm({{lt('dept_del')|tojson}})" style="margin:0"><input type=hidden name=dname value="{{g.name}}"><button class="grey" style="padding:4px 12px;font-size:13px">{{lt('delete')}}</button></form></span></div>
{% for p in g['items'] %}<div style="padding:2px 12px"><a href="/p/{{p.id}}">{{p.name}}</a>{% if p.code %} <small>({{p.code}})</small>{% endif %}</div>{% endfor %}</div>{% endfor %}</div>
{% if cur %}<div class=card id=addp><h3 style="margin-top:0">{{lt('add_in')}}: {{cur}}</h3>
<form class=shr method=post action=/library/add enctype=multipart/form-data><input type=hidden name=dept value="{{cur}}"><label>{{lt('name')}}</label><input type=text name=name required maxlength=120>
<label>{{lt('code')}}</label><input type=text name=code maxlength=60>
<label>{{lt('add_spec_opt')}}</label><div class=upbox><input type=file name=spec></div>
<label>{{lt('add_lab_opt')}}</label><div class=upbox><input type=file name=label multiple></div>
<div style="border-top:1px solid #eee;margin:16px 0 4px;padding-top:12px"><b>{{lt('man_t')}}</b></div>
<small>{{lt('man_sub')}}</small><br><small>{{lt('man_fmt')}}</small>
<textarea name=box rows=10 dir=auto style="width:100%;margin-top:8px;font-size:16px;line-height:1.7" placeholder="{{lt('man_ph')}}"></textarea>
<p style="margin:10px 0 0"><button style="width:100%;font-size:17px;padding:13px">{{lt('man_add_save')}}</button></p>
<p><small class=st></small></p></form></div>{% endif %}""", groups=groups, cur=cur, chips=chips, mrows=mrows, srhh=T("sr_h")[:3])
        if unavail:
            _h, _c = page(body)
            return _h.replace(lt("empty"), lt("unavail")), _c
        return page(body)

    def _depts(idx):
        names = list(idx.get("depts") or [])
        for p in (idx.get("products") or []):
            if p.get("dept") and p["dept"] not in names: names.append(p["dept"])
        return names

    @app.route("/dept/add", methods=["POST"])
    def dept_add():
        n = (request.form.get("dname") or "").strip()[:80]
        idx = storage.load_index(fresh=True)
        if n and n not in _depts(idx):
            idx.setdefault("depts", []).append(n); storage.save_index(idx)
        from urllib.parse import quote
        return redirect("/library?dept=" + quote(n) + "#addp")

    @app.route("/dept/delete", methods=["POST"])
    def dept_del():
        n = (request.form.get("dname") or "").strip()
        idx = storage.load_index(fresh=True)
        idx["depts"] = [x for x in (idx.get("depts") or []) if x != n]
        for p in idx["products"]:
            if p.get("dept") == n: p["dept"] = ""
        storage.save_index(idx); return redirect("/library")

    @app.route("/library/add", methods=["POST"])
    def add():
        name = (request.form.get("name") or "").strip()
        if not name: return err(lt("name_req"))
        idx = storage.load_index(fresh=True)
        if (request.form.get("dept") or "").strip() not in _depts(idx): return err(lt("dept_req"))
        text = request.form.get("box") or ""
        typed = read_box(text)
        p = {"id": storage.new_id(), "name": name[:120], "code": (request.form.get("code") or "").strip()[:60], "notes": "", "created": int(time.time()), "spec": None, "labels": [], "dept": (request.form.get("dept") or "").strip()[:80]}
        idx["products"].append(p); d_ = tempfile.mkdtemp(); problem = None; olds = []
        try:
            f = request.files.get("spec")
            if f and f.filename:
                try: olds.append(store_spec(p, p["id"], f, d_))
                except Exception as e: problem = str(e)[:250]
            try: store_labels(p, p["id"], request.files.getlist("label"), d_)
            except Exception as e: problem = (problem or "") + " " + str(e)[:200]
            if text.strip():
                sp = p.get("spec") or {}
                sp["rows"] = typed; sp["text"] = text.strip()[:20000]; sp["src"] = "manual"; sp["updated"] = int(time.time()); sp.pop("pending", None)
                p["spec"] = sp
            storage.save_index(idx)
            if problem: return err(lt("spec_err_saved") + " " + problem, "/p/" + p["id"], p["id"])
            return redirect("/p/" + p["id"] + ("?saved=%d" % len(typed) if text.strip() else ""))
        finally:
            shutil.rmtree(d_, ignore_errors=True)

    @app.route("/p/<pid>")
    def product(pid):
        idx, p = get_product(pid); spec = p.get("spec")
        if spec:
            rows,known=current_reference_rows(spec)
            if known: spec={**spec,"rows":rows}     # display only; no save
        mrows = (spec.get("rows") if spec and spec.get("rows") else [{"field": "", "en": "", "ar": "", "conf": 1.0} for _ in range(3)])
        smsg = ""
        _sv = (request.args.get("saved") or "").strip()
        if _sv.isdigit():
            smsg = lt("man_ok").replace("{n}", _sv)
            _lo = (request.args.get("loose") or "").strip()
            if _lo.isdigit() and int(_lo): smsg += " " + lt("man_loose").replace("{k}", _lo)
        chips = [("الاسم", "Product Name"), ("مدة الصلاحية", "Shelf Life"), ("الباركود", "Barcode"), ("الوزن الصافي", "Net Weight"), ("مسببات الحساسية", "Allergens"), ("المواصفة", "Standard"), ("بلد المنشأ", "Origin"), ("مكوّن 1", "Ingredient 1")]
        if _L() == "en": chips = [("Name", "Product Name"), ("Shelf life", "Shelf Life"), ("Barcode", "Barcode"), ("Net weight", "Net Weight"), ("Allergens", "Allergens"), ("Standard", "Standard"), ("Origin", "Origin"), ("Ingredient 1", "Ingredient 1")]
        body = R("""<div class=card><h2 style="margin-top:0">{{p.name}}{% if p.code %} <small>({{p.code}})</small>{% endif %}</h2>
<details><summary>{{lt('edit')}}</summary><form method=post action="/p/{{p.id}}/edit"><label>{{lt('name')}}</label><input type=text name=name value="{{p.name}}" required maxlength=120>
<label>{{lt('code')}}</label><input type=text name=code value="{{p.code}}" maxlength=60><label>{{lt('dept')}}</label><select name=dept class=dsel><option value="">{{lt('dept_none')}}</option>{% for d in depts %}<option value="{{d}}"{{ ' selected' if d==cur else '' }}>{{d}}</option>{% endfor %}</select><label>{{lt('notes')}}</label><textarea name=notes rows=2 maxlength=500>{{p.notes}}</textarea>
<p><button>{{lt('save')}}</button></p></form></details></div>

<div class="card hl"><h3 style="margin-top:0">{{lt('s3')}}</h3>
<form class=shr method=post action="/p/{{p.id}}/check" enctype=multipart/form-data>
<label>{{lt('chk_label')}} <small>{{lt('chk_label_h')}}</small></label><div class=upbox><input type=file name=label required></div>
<label>{{lt('chk_spec')}} <small>{{lt('chk_spec_h')}}</small></label><div class=upbox><input type=file name=spec></div>
<p><button>{{lt('chk_go')}}</button> <small class=st></small></p></form></div>

<div class=card><h3 style="margin-top:0">{{lt('s1')}}</h3>
{% if smsg %}<div class=saved>{{smsg}}</div>{% endif %}
{% if not spec %}<p>{{lt('man_none')}}</p>{% else %}
{% if spec.pending %}<div class=warn><span id=pst>الصورة اتحفظت. جاري قراءة الجدول... ممكن تخرج وترجع، القراءة هتكمل لما ترجع. / Image saved. Reading the table; if you leave, it resumes when you come back.</span></div><div><a href="{{furl(spec.file)}}" target=_blank><img src="{{furl(spec.file)}}"></a></div>
<script>(async()=>{const st=document.getElementById('pst');try{const b=await (await fetch('{{furl(spec.file)}}')).blob();const rows=await specPre(b,st);const fd=new FormData();rows.forEach(x=>{fd.append('field',x.field);fd.append('en',x.en||'');fd.append('ar',x.ar||'');});const r=await fetch('/p/{{p.id}}/spec/rows',{method:'POST',body:fd});if(!r.ok)throw new Error('save failed');location.reload();}catch(e){st.textContent=(e.message||e)+' ';const a=document.createElement('a');a.href='';a.textContent='retry / إعادة المحاولة';st.appendChild(a);}})();</script>
{% elif spec.src=='image' %}<div class=warn>{{lt('spec_img_w')}}</div><div class=top><div><small>{{lt('saved_spec_img')}}</small><br><a href="{{furl(spec.file)}}" target=_blank><img src="{{furl(spec.file)}}"></a></div><div style="flex:1;min-width:300px">{{srh|safe}}</div></div>
{% elif spec.src=='stored' %}<div class=warn>{{lt('unread')}}</div><p><a href="{{furl(spec.file)}}">{{lt('open_file')}}: {{spec.fname}}</a></p>
{% elif spec.src=='manual' %}<p><span class=dn>{{lt('man_src')}}</span> <small>{{spec.rows|length}} {{lt('rows')}}</small>{% if spec.file %} &nbsp;<small><a href="{{furl(spec.file)}}">{{lt('open_file')}}</a></small>{% endif %}</p>{{srh|safe}}{% if spec.text %}<details open style="margin-top:8px"><summary><small>{{lt('man_raw')}}</small></summary><pre dir=auto style="white-space:pre-wrap;font-size:14px;margin:6px 0;background:#fafbfc;border:1px solid #eee;border-radius:6px;padding:8px">{{spec.text}}</pre></details>{% endif %}
{% else %}<small><a href="{{furl(spec.file)}}">{{spec.fname}}</a></small>{{srh|safe}}{% endif %}

<form method=post action="/p/{{p.id}}/spec/delete" onsubmit="return confirm({{lt('del_conf')|tojson}})" style="margin-top:8px"><button class="grey">{{lt('spec_del')}}</button></form>{% endif %}
<details style="margin-top:12px" open><summary><b>{{lt('man_t')}}</b></summary>
<p><small>{{lt('man_sub')}}</small><br><small>{{lt('man_fmt')}}</small>{% if spec %}<br><small>{{lt('man_repl')}}</small>{% endif %}</p>
<form method=post action="/p/{{p.id}}/spec/manual"><textarea name=box rows=12 dir=auto style="width:100%;font-size:16px;line-height:1.7" placeholder="{{lt('man_ph')}}">{{box}}</textarea>
<p style="margin:10px 0 0"><button style="width:100%;font-size:17px;padding:13px">{{lt('man_save')}}</button></p></form></details>

<form class=shr method=post action="/p/{{p.id}}/spec" enctype=multipart/form-data style="margin-top:12px"><label>{{lt('spec_up')}} <small>{{lt('spec_up_h')}}</small></label><div class=upbox><input type=file name=spec required></div>
<p><button>{{lt('save')}}</button> <small class=st></small></p></form></div>

<div class=card><h3 style="margin-top:0">{{lt('s2')}}</h3>
{% if not p.labels %}<p>{{lt('labels_none')}}</p>{% endif %}
<div class=thumbs>{% for l in p.labels %}<figure>{% if l.kind=='file' %}<a class=filetile href="{{furl(l.path)}}">{{l.name}}<br><small>{{lt('lab_saved_file')}}</small></a>{% else %}<a href="{{furl(l.path)}}" target=_blank><img src="{{furl(l.path)}}"></a>{% endif %}
<form method=post action="/p/{{p.id}}/label/{{l.id}}/delete" onsubmit="return confirm({{lt('del_conf')|tojson}})"><button class="danger" style="padding:4px 12px;font-size:13px">{{lt('delete')}}</button></form></figure>{% endfor %}</div>
<form class=shr method=post action="/p/{{p.id}}/label" enctype=multipart/form-data style="margin-top:12px"><label>{{lt('label_up')}}</label><div class=upbox><input type=file name=label multiple required></div>
<p><button>{{lt('save')}}</button> <small class=st></small></p></form></div>

<div class=card><form method=post action="/p/{{p.id}}/delete" onsubmit="return confirm({{lt('del_conf')|tojson}})"><button class="danger">{{lt('delete')}} {{p.name}}</button></form></div>""",
            p=p, depts=_depts(idx), cur=p.get("dept", ""), spec=spec, furl=furl, srh=sr_html(spec["rows"]) if spec and spec.get("rows") else "", srhh=T("sr_h")[:3], smsg=smsg, chips=chips, mrows=mrows, box=box_from_rows((spec or {}).get("rows") if spec else None))
        return page(body, active=pid)

    @app.route("/p/<pid>/edit", methods=["POST"])
    def edit(pid):
        idx = storage.load_index(fresh=True); p = [x for x in idx["products"] if x["id"] == pid] or abort(404); p = p[0]
        n = (request.form.get("name") or "").strip()
        if n: p["name"] = n[:120]
        p["dept"] = (request.form.get("dept") or "").strip()[:80]; p["code"] = (request.form.get("code") or "").strip()[:60]; p["notes"] = (request.form.get("notes") or "").strip()[:500]
        storage.save_index(idx); return redirect("/p/" + pid)

    def mut(pid):
        idx = storage.load_index(fresh=True)
        for p in idx["products"]:
            if p["id"] == pid: return idx, p
        abort(404)

    @app.route("/p/<pid>/spec", methods=["POST"])
    def set_spec(pid):
        idx, p = mut(pid); d_ = tempfile.mkdtemp()
        try:
            old = store_spec(p, pid, request.files["spec"], d_)
            storage.save_index(idx); storage.delete([old]); return redirect("/p/" + pid)
        except Exception as e:
            return err(e, "/p/" + pid, pid)
        finally:
            shutil.rmtree(d_, ignore_errors=True)

    @app.route("/p/<pid>/spec/delete", methods=["POST"])
    def del_spec(pid):
        idx, p = mut(pid); old = (p.get("spec") or {}).get("file"); p["spec"] = None
        storage.save_index(idx); storage.delete([old]); return redirect("/p/" + pid)

    @app.route("/p/<pid>/spec/manual", methods=["POST"])
    def spec_manual(pid):
        """The reference typed by hand in one box: saved on the product, and every later check compares against it."""
        idx, p = mut(pid); text = request.form.get("box") or ""
        if not text.strip(): return err(lt("man_need"), "/p/" + pid, pid)
        rows = read_box(text)
        spec = p.get("spec") or {}
        spec.setdefault("file", None)
        spec["rows"] = rows; spec["text"] = text.strip()[:20000]; spec["src"] = "manual"; spec["updated"] = int(time.time()); spec.pop("pending", None)
        p["spec"] = spec; storage.save_index(idx)
        return redirect("/p/" + pid + "?saved=%d" % len(rows))

    @app.route("/p/<pid>/spec/rows", methods=["POST"])
    def edit_rows(pid):
        idx, p = mut(pid); spec = p.get("spec")
        if not spec: return err(lt("spec_none"), "/p/" + pid, pid)
        rows = rows_from_form()
        if not rows: return err(lt("rows_req"), "/p/" + pid, pid)
        spec["rows"] = rows; spec["updated"] = int(time.time()); spec.pop("pending", None)
        if spec.get("src") == "stored": spec["src"] = "manual"
        storage.save_index(idx); return redirect("/p/" + pid)

    @app.route("/p/<pid>/label", methods=["POST"])
    def add_label(pid):
        idx, p = mut(pid); d_ = tempfile.mkdtemp()
        try:
            store_labels(p, pid, request.files.getlist("label"), d_)
            storage.save_index(idx); return redirect("/p/" + pid)
        except Exception as e:
            return err(e, "/p/" + pid, pid)
        finally:
            shutil.rmtree(d_, ignore_errors=True)

    @app.route("/p/<pid>/label/<lid>/delete", methods=["POST"])
    def del_label(pid, lid):
        idx, p = mut(pid)
        gone = [l["path"] for l in p["labels"] if l["id"] == lid]; p["labels"] = [l for l in p["labels"] if l["id"] != lid]
        storage.save_index(idx); storage.delete(gone); return redirect("/p/" + pid)

    @app.route("/p/<pid>/delete", methods=["POST"])
    def del_product(pid):
        idx, p = mut(pid)
        files = [l["path"] for l in p["labels"]] + [(p.get("spec") or {}).get("file")]
        idx["products"] = [x for x in idx["products"] if x["id"] != pid]
        storage.save_index(idx); storage.delete(files); return redirect("/library")

    @app.route("/p/<pid>/check", methods=["POST"])
    def check_product(pid):
        idx, p = get_product(pid); d_ = tempfile.mkdtemp()
        try:
            lf = request.files["label"]; lab = save_upload(lf, d_)
            if os.path.splitext(lab)[1].lower() not in LABEL_OK: return err(lt("lab_unread"), "/p/" + pid, pid)
            nf = request.files.get("spec"); srows = None; sdata = ""; used_new = False
            if nf and nf.filename:
                sp = save_upload(nf, d_); ext = os.path.splitext(sp)[1].lower()
                if ext in IMG_EXT:
                    spec, srows = read_spec_image(sp)
                    sdata = "data:" + mime_of(sp) + ";base64," + __import__("base64").b64encode(open(sp, "rb").read()).decode()
                elif ext in PARSE_SPEC: spec = parse_spec(sp)
                else: return err(lt("unread"), "/p/" + pid, pid)
                used_new = True
            mtext = ""; srt = None
            if used_new:
                pass                        # the spec uploaded for this check is the one compared; the saved reference is not mixed in
            elif p.get("spec") and (p["spec"].get("rows") or p["spec"].get("text")):
                from checker import plain_reference_spec
                s=p["spec"]; rows,known=current_reference_rows(s)
                spec=plain_reference_spec(rows) if known else rows_to_spec(rows)
                if s["src"] == "image": srows = rows; sdata = furl(s["file"])
                elif s["src"] == "manual":
                    srows = rows or None; sdata = ""; mtext = s.get("text") or ""; srt = lt("man_raw")
            elif p.get("spec"): return err(lt("unread"), "/p/" + pid, pid)
            else: return err(lt("no_spec_err"), "/p/" + pid, pid)
            extra = {"refs": [furl(l["path"]) for l in p["labels"] if l.get("kind", "image") == "image"], "pname": p["name"], "mtext": mtext, "srt": srt}
            return run_report(lab, spec, srows, sdata, extra)
        except Exception as e:
            import hosted as _h
            if isinstance(e,(_h.RateWait,_h.Busy)):
                b=d.get("_reader_busy_page")
                if b: return b(getattr(e,"secs",0)),400
            return err(e, "/p/" + pid, pid)
        finally:
            shutil.rmtree(d_, ignore_errors=True)
    d["check_product"] = check_product
    d["depts_of"] = _depts

