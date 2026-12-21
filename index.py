import os, io, json, uuid, base64, hmac, html, time, tempfile, hashlib
from flask import Flask, request, render_template_string, redirect, make_response, send_file, abort
from itsdangerous import URLSafeTimedSerializer, BadSignature
from checker import parse_spec, compare, ref_warning, to_image, label_input, LABEL_ANY, parse_label_file, has_field, EmptyExtract
import hosted
import sticker
import anyfields
import supervisor
app=Flask(__name__)
BUILD="2026-12-21p"   # printed on every result page: it must name the code that produced the page
READER_VERSION="r51"   # bump when the label mapping changes: a stored reading from an older mapping is re-read, never served
LABEL_READ_CAP=int(os.environ.get("LABEL_READ_CAP","6000000"))   # the file he picked, read as it is
PIPELINE_VERSION="p3"   # how a photo is read: passes, bands, prompts, crop logic. Bump it when that changes:
_PROBE={"calls":0}
_BUILD_TAG="2026-12-21p"   # the tag on every result page: it names the code that answered, so it must be set by hand on each deploy
def _build_mark():
    """Which build answered this request: a tag that changes with every deploy, and the size of the file
    that is running. Without it there is no way to tell from outside which build a result came from."""
    try: _sz=os.path.getsize(os.path.abspath(__file__))
    except Exception: _sz=0
    return "build %s · index %s B" % (_BUILD_TAG,format(_sz,",d") if _sz else "?")
                        # a stored reading from another pipeline is stale evidence and is read again, never re-judged.
@app.after_request
def _nocache(r):
    try:
        if (getattr(r,"mimetype","") or "").startswith("text/html"):
            r.headers["Cache-Control"]="no-store, no-cache, must-revalidate, max-age=0"
            r.headers["Pragma"]="no-cache"
            r.headers["Expires"]="0"
    except Exception: pass
    return r
PW=os.environ.get("APP_PASSWORD",""); SECRET=os.environ.get("SESSION_SECRET","") or PW
ser=URLSafeTimedSerializer(SECRET or "unset")
COL={"Match":"#2e7d32","Different":"#c62828","Missing":"#ef6c00","Unreadable":"#6a1b9a","Spelling":"#0e7490","Reference":"#546e7a","Inconclusive":"#374151","Review":"#0369a1","Languages":"#7b1fa2","NameReview":"#0369a1"}
CSS="""body{font-family:'Noto Sans','Noto Sans Arabic',Arial,sans-serif;margin:0;background:#f4f5f7;color:#222}header{background:#1a3a5c;color:#fff;padding:16px 28px}
main{padding:22px 28px;max-width:1250px;margin:auto}.card{background:#fff;border-radius:10px;padding:18px;box-shadow:0 1px 4px #0002;margin-bottom:16px}
label{display:block;font-weight:600;margin:12px 0 4px}input[type=file],input[type=password]{width:100%;padding:8px;border:1px solid #bbb;border-radius:6px;background:#fafafa;box-sizing:border-box}
button,.btn{background:#1a3a5c;color:#fff;border:0;padding:10px 22px;border-radius:6px;font-size:15px;cursor:pointer;text-decoration:none;display:inline-block}
.pill{color:#fff;padding:2px 10px;border-radius:12px;font-size:12px;font-weight:700;white-space:nowrap}.sum span{display:inline-block;margin-inline-end:8px;margin-bottom:8px;padding:6px 14px;border-radius:20px;color:#fff;font-weight:600}
table{border-collapse:collapse;width:100%;background:#fff;font-size:14px}th,td{padding:7px 9px;border-bottom:1px solid #e3e3e3;text-align:start;vertical-align:top}th{background:#eef1f5}
.rtl{direction:rtl;text-align:right}.ltr{direction:ltr;text-align:left}.sw{float:inline-end;color:#fff;text-decoration:underline;font-size:14px}.lang{color:#777;font-size:12px}.warn{background:#fff8e1;border-inline-start:4px solid #f9a825;padding:8px 12px;font-size:13px;margin:12px 0}
.note{font-size:13px}.dgap{display:inline-block;width:3px;height:1em;background:#e0a800;vertical-align:-2px;border-radius:1px;margin:0 1px}.dref{background:#ffe97a;color:#4a3b00;font-weight:700;border-radius:3px;padding:0 2px;box-shadow:inset 0 0 0 1px #e0c34a}.dlab{background:#ffe97a;color:#4a3b00;font-weight:700;border-radius:3px;padding:0 2px;box-shadow:inset 0 0 0 1px #e0c34a}.hleg{font-size:12px;color:#555;margin:8px 0 0}img{max-width:430px;border-radius:6px}.top{display:flex;gap:24px;align-items:flex-start;flex-wrap:wrap}small{color:#666}.gtag{font-size:11px;color:#6a1b9a;font-weight:700}.qc-cam{background:#2e7d32;margin-top:8px;font-size:14px;padding:8px 16px}
.layout{display:flex;gap:20px;max-width:1500px;margin:auto;padding:22px 28px;align-items:flex-start}.content{flex:1;min-width:0}
.side{width:300px;flex:none;position:sticky;top:12px;background:#fff;border-radius:10px;padding:14px;box-shadow:0 1px 4px #0002;max-height:calc(100vh - 24px);overflow:auto}
.side-h{display:flex;justify-content:space-between;align-items:center;margin-bottom:10px}.btn-sm{background:#1a3a5c;color:#fff;border-radius:6px;padding:5px 10px;font-size:13px;text-decoration:none}
.sq{width:100%;padding:9px;border:1px solid #bbb;border-radius:8px;box-sizing:border-box;font:inherit;margin-bottom:10px}.cards{display:flex;flex-direction:column;gap:8px}
.pc{display:block;border:1px solid #dfe3e8;border-radius:10px;padding:10px 12px;text-decoration:none;color:#222;background:#fafbfc}.pc:hover{border-color:#1a3a5c}.pc.act{border-color:#1a3a5c;background:#e8f0f8}
.pc small{display:block;color:#666}.badges{display:flex;gap:6px;flex-wrap:wrap;margin-top:6px}.badges i{font-style:normal;font-size:11px;background:#eceff3;border-radius:10px;padding:2px 8px}.badges i.ok{background:#e1f3e3;color:#2e7d32}.badges i.no{background:#fdecea;color:#c62828}
.nores{color:#777;font-size:13px}.upbox{border:2px dashed #9db3cc;border-radius:10px;padding:14px;background:#f7faff}.upbox input{background:transparent!important;border:0!important;padding:0!important}.hl{border:2px solid #1a3a5c}
.thumbs{display:flex;gap:12px;flex-wrap:wrap}.thumbs figure{margin:0;max-width:230px}.thumbs img{max-width:230px;border:1px solid #ddd}.filetile{display:block;border:1px solid #ccc;border-radius:8px;padding:14px;max-width:230px;word-break:break-all}
input[type=text],input[type=search],textarea{width:100%;padding:8px;border:1px solid #bbb;border-radius:6px;box-sizing:border-box;font:inherit}.danger{background:#c62828}.grey{background:#555}details summary{cursor:pointer;color:#1a3a5c}.nav a{color:#fff;margin-inline-end:14px;text-decoration:underline;font-size:14px}
.qcard{display:flex;align-items:center;gap:12px;background:linear-gradient(135deg,#1a3a5c,#2a5f94);color:#fff;border-radius:12px;padding:14px;margin-bottom:14px;text-decoration:none;box-shadow:0 3px 10px #1a3a5c55;border:2px solid transparent}.qcard:hover{filter:brightness(1.1)}.qcard.on{border-color:#ffd54f}.qcard .qi{font-size:26px;background:#ffffff26;border-radius:10px;width:44px;height:44px;display:flex;align-items:center;justify-content:center;flex:none}.qcard .qt{flex:1;display:flex;flex-direction:column}.qcard b{font-size:17px}.qcard small{color:#d6e4f3;font-size:12px;margin-top:2px;line-height:1.4}.qcard .qa{font-size:26px;opacity:.8}[dir=rtl] .qcard .qa{transform:scaleX(-1)}
.qc-save{margin:14px 0 4px;padding:12px;border:1px solid #dfe3e8;border-radius:10px;background:#fafbfc}.qs-l{display:flex;gap:8px;align-items:center;font-weight:600;margin:0}.qs-l input{width:auto}.qs-f{display:flex;gap:10px;margin-top:10px;flex-wrap:wrap}.qs-f input{flex:1;min-width:180px}.qs-f[hidden]{display:none}.saved{background:#e8f5e9;border-inline-start:4px solid #2e7d32;padding:12px;border-radius:6px;margin-bottom:14px}
select.dsel{width:100%;padding:9px;border:1px solid #bbb;border-radius:8px;box-sizing:border-box;font:inherit;background:#fff}details.dg{margin-bottom:10px}details.dg>summary{font-weight:700;color:#1a3a5c;padding:6px 2px;cursor:pointer}.dn{background:#eceff3;border-radius:10px;padding:1px 8px;font-size:11px;color:#555}details.dg .pc{margin-bottom:8px}
.qc-h{margin:0 0 4px;font-size:22px;color:#1a3a5c}.qc-s{color:#555;margin:0 0 16px;font-size:14px}.qc-grid{display:grid;grid-template-columns:1fr 1fr;gap:16px}.qc-box{border:2px dashed #9db3cc;border-radius:12px;background:#f7faff;padding:16px;display:flex;flex-direction:column;gap:6px;transition:.15s}.qc-box:hover,.qc-box.drag{border-color:#1a3a5c;background:#eaf2fb}.qc-box.has{border-style:solid;border-color:#2e7d32;background:#f1f9f2}.qc-n{width:28px;height:28px;border-radius:50%;background:#1a3a5c;color:#fff;display:flex;align-items:center;justify-content:center;font-weight:700}.qc-box label{margin:0;font-size:16px}.qc-box input[type=file]{background:transparent;border:0;padding:4px 0}.qc-fn{font-size:13px;color:#2e7d32;font-weight:600;word-break:break-all;min-height:18px}.qc-go{margin-top:18px;display:flex;align-items:center;gap:14px}.qc-go button{padding:13px 34px;font-size:17px;border-radius:10px;background:#2e7d32}.qc-go button:disabled{background:#999}.qc-steps{display:flex;gap:18px;flex-wrap:wrap;margin-top:16px;color:#555;font-size:13px;border-top:1px solid #eee;padding-top:12px}
@media(max-width:700px){.qc-grid{grid-template-columns:1fr}}
@media(max-width:850px){.layout{flex-direction:column;padding:14px}.side{width:100%;position:static;max-height:none}}
@media print{.noprint,.side{display:none}body{background:#fff}}"""

import re as _re
TX={
"qc_h":("Quick check","فحص سريع"),
"qc_s":("One-off comparison: upload the product spec and the label. Nothing is saved. To keep a product and check against it later, add it to the library.","مقارنة سريعة لمرة واحدة: ارفع مواصفات المنتج والملصق. لا يتم حفظ أي شيء. لحفظ صنف والفحص عليه لاحقًا أضفه إلى المكتبة."),
"qc_1":("Product spec","مواصفات المنتج"),
"qc_2":("Label to check","الملصق المراد فحصه"),
"qp_l":("Or pick a stored product as the spec","أو اختر صنفًا محفوظًا من المكتبة كمواصفات"),
"qp_none":("Upload a spec file instead","— ارفع ملف مواصفات بدلًا من ذلك —"),
"qp_hint":("The saved spec of this product is used. Just upload the printed label to check.","هيتم استخدام المواصفات المحفوظة لهذا الصنف. ارفع الملصق المطبوع فقط للفحص."),
"qp_dept":("— pick the department —","— اختر القسم —"),
"qp_prod":("— pick the product —","— اختر الصنف —"),
"qp_nodept":("No department","بدون قسم"),
"qs_chk":("Also save this product to the library (spec + label)","احفظ هذا الصنف أيضًا في المكتبة (المواصفات + الملصق)"),
"qs_name":("Product name","اسم الصنف"),
"qs_code":("Code (optional)","الكود (اختياري)"),
"qs_ok":("Saved to the library as","تم الحفظ في المكتبة باسم"),
"qs_open":("Open product","فتح الصنف"),
"qs_bad":("Could not save to the library:","تعذر الحفظ في المكتبة:"),
"qc_any":("Any format: Excel, CSV, Word, PDF, image or scan","أي صيغة: Excel أو CSV أو Word أو PDF أو صورة أو مسح"),
"qc_any2":("Any format: photo, PDF, Word, Excel or text","أي صيغة: صورة أو PDF أو Word أو Excel أو نص"),
"qc_extra":("More label photos (optional)","صور إضافية للملصق (اختياري)"),
"qc_extra_s":("Close-ups of the small print. The app reads them together with the label as one reading.","صور قريبة للخط الصغير. التطبيق يقرأها مع الملصق كقراءة واحدة."),
"sm_h":("This photo is too small to read the small print","الصورة دي صغيرة على الخط الصغير"),"sm_p":("The label photo is {w} px wide and the read came back empty: at this size the small print does not survive.","عرض صورة الملصق {w} بكسل، والقراءة رجعت فاضية: بالحجم ده الخط الصغير مش بيتقرأ."),"sm_b1":("Take the label photo again, filling the frame with the label.","صوّر الملصق تاني وخلّي الملصق يملا الصورة."),"sm_b2":("Or add close-ups of the small print in the extra photos box, and the app reads them together.","أو ضيف صور قريبة للخط الصغير في خانة الصور الإضافية، والتطبيق يقرأها مع بعض."),"sm_b3":("Or upload the original file (Excel, CSV, PDF, Word) if you have it.","أو ارفع الملف الأصلي (Excel أو CSV أو PDF أو Word) لو موجود عندك."),
"qc_st":(["1. Upload both files","2. Review the differences","3. Export to Excel or print"],["١. ارفع الملفين","٢. راجع الفروق","٣. صدّر Excel أو اطبع"]),
"title":("Label vs Spec Checker","فاحص الملصق مقابل المواصفات"),
"aid":("review aid","أداة مراجعة"),
"pw":("Password","كلمة المرور"),
"enter":("Enter","دخول"),
"badpw":("Wrong password.","كلمة المرور غير صحيحة."),
"spec_l":("Product spec / data sheet","مواصفات المنتج / ورقة البيانات"),
"spec_h":("(Excel .xlsx, CSV, Word .docx, PDF table, or a photo/scan of the sheet: Field | English | Arabic)","(ملف Excel بصيغة xlsx أو CSV أو Word بصيغة docx أو جدول PDF أو صورة/مسح للورقة بالأعمدة: الحقل | الإنجليزي | العربي)"),
"sr_t":("Spec as read from the image","المواصفات كما قُرئت من الصورة"),
"man_ref_t":("The reference text you saved","النص المرجعي اللي حفظته"),
"sr_w":("The spec was read from a photo. Check this table against your sheet: rows marked best guess may be misread and are never treated as certain.","المواصفات قُرئت من صورة. راجع هذا الجدول مع ورقتك: السطور المعلّمة بتخمين قد تكون مقروءة بشكل خاطئ ولا تُعتبر مؤكدة."),
"sr_h":(["Field","English","Arabic","Reading"],["الحقل","الإنجليزي","العربي","القراءة"]),
"sr_ok":("clear","واضح"),
"sr_g":("unclear","غير واضح"),
"lowread":("guessed from a low-resolution picture, verify by eye","مقروء من صورة منخفضة الدقة، تحقق بالعين"),
"lowrep":("The spec was read from a {w} px wide picture, which is small for this table. The original Excel/CSV/PDF is read exactly.","المواصفات قُرئت من صورة عرضها {w} بكسل، وهي صغيرة لهذا الجدول. الملف الأصلي Excel/CSV/PDF يُقرأ مضبوطًا."),
"sr_img":("Uploaded spec","المواصفات المرفوعة"),
"toobig":("The upload is over the 4.5 MB limit for one request. Photos are shrunk in the browser, so this usually means a document (PDF, Excel, CSV, Word) or a picture the browser could not shrink. Send a smaller file, or take the photo again from this page.","الرفع أكبر من الحد: 4.5 ميجا للطلب الواحد. الصور بيتم تصغيرها في المتصفح تلقائيًا، فالرسالة دي غالبًا مع ملف (PDF أو Excel أو CSV أو Word) أو صورة المتصفح مش قادر يصغّرها. ارفع ملفًا أصغر، أو صوّرها تاني من الصفحة دي."),
"badimg":("This picture is in a format your browser cannot read. Take the photo again from this page, or save it as JPG.","الصورة دي المتصفح مش قادر يقراها. صوّرها تاني بالكاميرا من هنا، أو حوّلها JPG."),
"badtype_spec":("This spec file type cannot be read. Use Excel, CSV, Word, PDF, TXT or an image.","نوع ملف المواصفات هذا لا يمكن قراءته. استخدم Excel أو CSV أو Word أو PDF أو TXT أو صورة."),
"route_used":("cleaned copy: %s","نسخة منظّفة: %s"),
"lab_empty":("The reader came back with nothing for the label (busy or empty reply). Nothing was compared: check again in a minute.","القارئ رجع من غير أي نص من الملصق (مشغول أو رد فاضي). لم تتم المقارنة: أعد المحاولة بعد دقيقة."),
"badtype_lab":("This label file type cannot be read. Use an image, PDF, Word, Excel or a text file.","نوع ملف الملصق هذا لا يمكن قراءته. استخدم صورة أو PDF أو Word أو Excel أو ملف نصي."),
"lib_nav":("Product library","مكتبة الأصناف"),
"lib_ref":("Reference labels for","الملصقات المرجعية لـ"),
"lab_l":("Label","الملصق"),
"lab_h":("(photo or PDF)","(صورة أو PDF)"),
"check":("Check label","افحص الملصق"),
"reading":("Reading... can take up to a minute","جاري القراءة... قد تستغرق حتى دقيقة"),
"reader":("Reader","القارئ"),
"notcfg":("NOT CONFIGURED (no reader key)","غير مُعدّ (لا يوجد مفتاح قارئ)"),
"nokey_t":("This copy of the app has no picture reader connected yet","النسخة دي من التطبيق لسه مش موصولة بقارئ صور"),
"nokey_p":("Nothing is wrong with your label. This copy cannot read a photo until a reader key is added to it. The main app reads photos normally.","مفيش أي مشكلة في الملصق بتاعك. النسخة دي مش بتقرا صور لحد ما يتضاف لها مفتاح قارئ. النسخة الأساسية بتقرا الصور عادي."),
"hosted":("Hosted vision model","نموذج رؤية مستضاف"),
"ev_ok":("Ingredients: two reads by the same reader, and only the words both produced were compared · every other field: one reading","المكونات: قراءتين لنفس القارئ، واتقارن بس الكلام اللي اتفقوا عليه · باقي الحقول: قراءة واحدة"),
"ev_one":("Ingredients: one reading only, so a difference on this line would not be confirmed - a line whose two sides read the same stands as compared · every other field: one reading","المكونات: قراءة واحدة بس، فأي فرق على السطر ده مش هيتأكد — والسطر اللي طرفيه بيقولوا نفس الكلام بيتقارن عادي · باقي الحقول: قراءة واحدة"),
"inc_absent":("The second reading failed three times, so this line is not confirmed. The words above come from one reading.","القراءة التانية فشلت ٣ مرات، فالسطر ده غير حاسم. الكلمات اللي فوق من قراءة واحدة."),
"inc_thin":("The second reading failed three times, so this line is not confirmed. The words above come from one reading.","القراءة التانية فشلت ٣ مرات، فالسطر ده غير حاسم. الكلمات اللي فوق من قراءة واحدة."),
"one_read_note":("This line rests on one reading: the second reading of this photo did not come back. The two sides read the same, so there is no difference here to confirm.","السطر ده قائم على قراءة واحدة: القراءة التانية للصورة مش رجعت. الطرفين بيقولوا نفس الكلام، فمفيش فرق هنا محتاج تأكيد."),
"ev1":("one reading","قراءة واحدة"),
"ev2":("two readings","قراءتين"),
"sm_same":("The two files read as {p}% the same words. That is not proof they are the same file, so the comparison below is shown as it is.","الملفين فيهم نفس الكلام تقريبًا ({p}٪). ده مش دليل إنهم نفس الملف، فالمقارنة تحت ظاهرة زي ما هي."),
"review":("Every result needs a human review before you rely on it.","كل نتيجة محتاجة مراجعة بشرية قبل ما تعتمد عليها."),
"rev_chip":("Needs review","محتاجة مراجعة"),
"evd":("Evidence","الدليل"),
"export":("Export Excel","تصدير Excel"),
"print":("Print / PDF","طباعة / PDF"),
"new":("New check","فحص جديد"),
"sp_none_h":("No spec table found in the picture","مش لاقي جدول المواصفات في الصورة"),
"sp_none_p":("The picture in the spec slot does not show the Field / English / Arabic table, or it is not clear enough for the reader to get even one line out of it.","الصورة اللي في خانة المواصفات مافيهاش جدول الحقل / الإنجليزي / العربي، أو مش واضحة كفاية لدرجة إن القارئ ماقرأش منها ولا سطر."),
"sp_none_b1":("Upload the original spec as Excel, CSV or PDF: those are read without the reader, so they come out exact and never depend on the free reader's quota.","ارفع أصل المواصفات كملف Excel أو CSV أو PDF: الملفات دي بتتقري من غير قارئ، فبتطلع مضبوطة ومابتتأثرش بحصة القارئ المجاني."),
"sp_none_b2":("Or send a straight, sharp picture of the whole table, taken close up with even light.","أو ابعت صورة مستقيمة وواضحة لكامل الجدول، قريبة منه والإضاءة كويسة."),
"sp_none_b3":("Check that the first slot has the data sheet, not the label picture.","اتأكد إن الخانة الأولى فيها ورقة الداتا، مش صورة الملصق."),
"rb_h":("The free reader is out of its daily quota","القارئ المجاني وصل حده اليومي"),
"rb_h2":("Both free readers are out of their daily quota","القارئين المجانيين الاتنين وصلوا حدهم اليومي"),
"rb_p2":("Both picture readers are paused until their free quota comes back, so this is not about your picture and nothing was lost. Uploading the spec as Excel, CSV or PDF skips the readers completely.","قارئين الصور الاتنين واقفين لحد ما حصتهم المجانية ترجع، فالمشكلة مش في صورتك ومفيش حاجة ضاعت. لو رفعت المواصفات كملف Excel أو CSV أو PDF بتتقرا من غير أي قارئ خالص."),
"rb_p":("Reading pictures is paused until the free quota comes back. This is not about your picture.","قراءة الصور واقفة لحد ما حصة القارئ المجاني ترجع. المشكلة مش في صورتك."),
"rb_back":("It comes back in about {m} minutes.","يرجع بعد حوالي {m} دقيقة."),
"rb_day_unknown":("The daily budget is spent, and the reader did not say when it comes back. It is not a wait of a minute: it comes back on the provider's daily reset, and uploading the spec as Excel, CSV or PDF works now.","الحصة اليومية خلصت، والقارئ ما قالش امتى ترجع بالظبط. مش استنى دقيقة: بترجع مع تجديد الحصة اليومية عند المزوّد، ورفع المواصفات كملف Excel أو CSV أو PDF بيشتغل دلوقتي."),
"rb_b1":("Upload the spec as Excel, CSV or PDF now: no reader at all, and the result is exact.","ارفع المواصفات كملف Excel أو CSV أو PDF دلوقتي: من غير قارئ خالص، والنتيجة مضبوطة."),
"rb_b2":("Or try again once the quota is back.","أو جرّب تاني لما الحصة ترجع."),
"again":("Try again","جرّب تاني"),
"uploaded":("Label uploaded","الملصق المرفوع"),
"need":("lines flagged","سطر معلَّم"),
"of":("of","من"),
"warn_rep":("Review aid only. Not an approval and not a legal compliance verdict. A \"Best guess\" is never a confirmed match: check it by eye.","أداة مراجعة فقط. ليست اعتمادًا وليست حكمًا قانونيًا بالمطابقة. \"التخمين\" ليس مطابقة مؤكدة: افحصه بالعين."),
"attn":("Needs attention","يحتاج انتباه"),
"rw_h":("The reference for this product looks damaged","المواصفة المرجعية لهذا الصنف تبدو ناقصة أو مشوّهة"),
"rw_p":("Every difference below is measured against this reference, so it will show noise until the reference is fixed. Re-paste the reference text, or re-read it from the picture, then run the check again.","كل فرق بالأسفل مقيس على هذه المواصفة، فسيظهر تشويش حتى تُصلح المواصفة. أعد لصق نص المواصفة، أو أعد قراءتها من الصورة، ثم افحص مرة أخرى."),
"all":("All lines","كل السطور"),
"own_note_h":("Your own note, not part of the comparison","ملاحظتك أنت، مش جزء من المقارنة"),
"lang_mix":("The reference and the label are in two different languages, so the app does not compare them. Compare them by eye, or upload a copy in the same language.","المواصفات والملصق بلغتين مختلفتين، فالتطبيق مش بيقارن بينهم. قارنهم بعينك، أو ارفع نسخة من نفس اللغة."),
"lang_row":("two different languages, not compared","لغتان مختلفتان — مش مقارنة"),
"p_ref":("1) Reference spec: what you approved, and what the label is checked against","١) المواصفات المرجعية: اللي اعتمدته، والملصق بيتقارن عليها"),
"p_read":("2) What the app read from the label photo (a reading, not a verdict)","٢) اللي التطبيق قرأه من صورة الملصق (قراءة، مش حكم)"),
"p_cmp":("3) The comparison: every field, what the reference says and what the label says","٣) المقارنة: كل بند، اللي في المواصفات واللي في الملصق"),
"leg":("Match = the two sides say the same thing · Different = the two sides do not agree · Missing = the field is on one side only · Needs review = same meaning, worth a human eye","مطابق = الطرفين بيقولوا نفس الكلام · مختلف = الطرفين مش زي بعض · غير موجود = البند في طرف ومش في التاني · محتاجة مراجعة = نفس المعنى ومحتاجة عين بشرية"),
"rfail":("The comparison did not run: what came back from reading the label is not usable for comparing, because the lines came back stuck together instead of one field per line. The problem is the reading, not the label, and nothing was compared. Upload a clearer photo, or upload the label as Excel, CSV or PDF.","المقارنة ما اشتغلتش: اللي رجع من قراءة الملصق مش صالح للمقارنة، لأن السطور رجعت ملزوقة في بعضها بدل بند لكل سطر. المشكلة في القراءة مش في الملصق، ومفيش حاجة اتقارنت. ارفع صورة أوضح، أو ارفع الملصق كملف Excel أو CSV أو PDF."),
"th":(["Field","","Spec says","Label says","Status","Note / suggestion"],["الحقل","","المواصفة تقول","الملصق يقول","الحالة","ملاحظة / اقتراح"]),
"unclear":("unclear","غير واضح"),
"rej_h":("The picture is not clear enough","الصورة غير واضحة بما يكفي"),
"ex_h":("The file has no readable text","الملف غير واضح"),
"ex_p":("Nothing readable came out of the {slot} file ({f}), so nothing was compared. Upload it again, or a clearer copy of it.","لم يخرج أي نص مقروء من ملف {slot} ({f})، فلم تتم المقارنة. ارفع الملف مرة أخرى، أو نسخة أوضح منه."),
"shoot":("Take photo","صوّر"),
"need_spec":("Choose the spec file or take a photo of it.","اختَر ملف المواصفات أو صوّره."),
"need_label":("Choose the label file or take a photo of it.","اختَر ملف الملصق أو صوّره."),
"slot_spec":("spec","المواصفات"),
"slot_label":("label","الملصق"),
"rej_small":("The {slot} picture is {w} px wide, which is too small to read. Upload a sharper picture or the original file.","صورة {slot} عرضها {w} بكسل، وهذا أصغر من أن تُقرأ. ارفع صورة أوضح أو الملف الأصلي."),
"rej_blur":("The {slot} picture has no readable text in it: it is blank or too soft. Upload a clearer picture.","صورة {slot} لا تحتوي نصًا واضحًا: إما فارغة أو غير حادة. ارفع صورة أوضح."),
"unc_lab":("{n} lines could not be read from the label ({f}). Upload the label again, or a sharper photo of it.","{n} سطر لم يُقرأ من الملصق ({f}). ارفع الملصق مرة أخرى، أو صورة أوضح له."),
"unc_spec":("{n} lines could not be read from the spec ({f}). Upload the spec again, or the original Excel/CSV/PDF.","{n} سطر لم يُقرأ من المواصفات ({f}). ارفع المواصفات مرة أخرى، أو الملف الأصلي Excel/CSV/PDF."),
"sugg":("Suggested (for your review)","المقترح (للمراجعة)"),
"bestguess":("Best guess","تخمين"),
"err":("Could not process the files","تعذرت معالجة الملفات"),
"back":("Back","رجوع"),
"nopw":("App password is not configured. Set APP_PASSWORD.","كلمة مرور التطبيق غير مُعدّة. اضبط APP_PASSWORD."),
"sheet":("Label check","فحص الملصق"),
"xh":(["Field","Lang","Spec says","Label says","Status","Note","Suggested correction (for human review)"],["الحقل","اللغة","المواصفة تقول","الملصق يقول","الحالة","ملاحظة","التصحيح المقترح (للمراجعة البشرية)"]),
"xguess":("[GUESS]","[تخمين]"),
"xfoot":("Review aid only. Not an approval or compliance verdict.","أداة مراجعة فقط. ليست اعتمادًا أو حكمًا بالمطابقة."),
}
ST_AR={"Match":"مطابق","Different":"مختلف","Missing":"مش موجود في اللابل","Unreadable":"مش مقروء في الصورة","Reference":"مرجع فقط","Spelling":"فروق إملائية","Inconclusive":"غير حاسم","Review":"كلام مختلف محتاج تأكيد","Languages":"لغتان مختلفتان","NameReview":"راجع الاسم"}
ST_EN={"Match":"Match","Different":"Different","Missing":"Missing","Unreadable":"Unclear","Spelling":"Spelling difference","Reference":"Reference only","Inconclusive":"Not confirmed","Review":"Needs manual review","Languages":"Different languages","NameReview":"Check the name"}
def st_disp(k,L=None):
    L=L or lang()
    return ST_AR.get(k,k) if L=="ar" else ST_EN.get(k,k)
LG_AR={"en":"EN","ar":"ع"}
def _lg(c,L="ar"):
    """The language chip for a row, whatever script it was read in."""
    import langkit
    return langkit.label(c,L)
def lang():
    l=request.cookies.get("ui","ar"); return l if l in ("ar","en") else "ar"
CSS+=".evt{display:inline-block;margin-top:4px;font-size:11px;color:#555;border:1px solid #ccc;border-radius:10px;padding:1px 7px;background:#fff}"
def T(k,L=None):
    L=L or lang(); v=TX[k]; return v[1] if L=="ar" else v[0]
def _reader_line(rd,L=None):
    """The reader line as he sees it. The English line keeps the build detail; the Arabic one says only
    what read the photo and whether that reading was reused, and drops the route code, the read count
    and the provider name, which are our words and not his."""
    rd=(rd or "").strip(); L=L or lang()
    if L!="ar" or not rd: return rd
    low=rd.lower()
    if "not configured" in low or "غير مُعدّ" in rd: return rd
    bits=[]
    if "sticker" in low: bits.append("قارئ ملصق السعر، قراءتين متطابقتين")
    elif "hosted" in low or "vision" in low or "نموذج رؤية" in rd: bits.append("خدمة قراءة صور خارجية")
    elif "same file in both slots" in low: bits.append("نفس الصورة في الخانتين")
    else: bits.append("قارئ الصور")
    if "same reading as last time" in low: bits.append("قراءة محفوظة من آخر فحص لنفس الصورة")
    if "same file as the spec" in low: bits.append("نفس صورة المواصفة")
    if "close-up" in low or "قريبة" in rd: bits.append("قراءة قريبة إضافية")
    return " · ".join(bits)
def _is_ing_row(r):
    """Is this row the ingredients line? Recognised by what the row is, not by the exact English or Arabic
    spelling of its name: the same printed line read in French and in English has to get the same treatment.
    Before this, a row named "Ingredients" was held to the two-reading rule while its French twin, named
    "Ingrédients", was not - so one language of one printed line was a match and the other was left unconfirmed."""
    try:
        from checker import _is_ing as _ck_is_ing
        return bool(_ck_is_ing(r.get("field") or ""))
    except Exception:
        return (r.get("field") or "") in ("Ingredients","المكونات")
def _evidence_pass(rows,lab,L=None):
    """Which rows rest on two independent readings and which on one. The ingredients line is the one line two
    readings cover, in every language it is printed in. When the second reading is missing, empty or too thin
    to stand as a second opinion, an ingredients row that carries a difference is not confirmed: it is marked
    inconclusive, never left as a silent difference. A row whose two sides read the same is not turned into a
    non-verdict: nothing was guessed, it stands as compared, and it says which reading it rests on. Every other
    field is read once, and now says so."""
    L=L or lang()
    st=(lab or {}).get("second_read") or {}
    state=st.get("state") or "absent"
    out=[]
    for r in rows:
        r=dict(r)
        if _is_ing_row(r):
            if state=="ok": r["ev"]="double"
            else:
                r["ev"]="single"
                if r.get("status") in ("Different","Missing","Unreadable"):
                    if r.get("status")!="Unreadable":
                        r["status"]="Inconclusive"
                        r["note"]=T("inc_thin" if state=="thin" else "inc_absent",L)
                        r["fix"]=""; r.pop("hl_ref",None); r.pop("hl_lab",None)
                elif not r.get("note"):
                    r["note"]=T("one_read_note",L)
        else: r["ev"]="single"
        if r.get("status") not in ("Match","Reference","Spelling") or r.get("review_words"): r["review"]=True
        out.append(r)
    return out,T("ev_ok" if state=="ok" else "ev_one",L)
# field names he types in his own sheet, shown in Arabic on the Arabic page. A name with no entry stays exactly as he
# typed it. Only the label changes: the value, the matching and the comparison all keep his own name.
_FN_AR={"productname":"الاسم","product":"الاسم","ingredients":"المكونات","ingredient":"المكونات",
"allergens":"مسببات الحساسية","allergen":"مسببات الحساسية","standard":"المواصفة","standardno":"المواصفة","specification":"المواصفة",
"printedcode":"الكود المطبوع","exclusivity":"الحصرية","othertext":"نص إضافي","origin":"بلد المنشأ","countryoforigin":"بلد المنشأ","madein":"بلد المنشأ",
"shelflife":"مدة الصلاحية","piecesperbox":"عدد القطع","pieces":"عدد القطع","barcode":"الباركود","storage":"التخزين","registration no":"رقم التسجيل","registration number":"رقم التسجيل","ingredients":"المكونات","netweight":"الوزن الصافي","netcontent":"الوزن الصافي",
"priceperkg":"سعر الكيلو","total":"الإجمالي","weight":"الوزن","brand":"المحل / العلامة",
"productiondate":"تاريخ الإنتاج","expirydate":"تاريخ الانتهاء","expiry":"تاريخ الانتهاء","expirationdate":"تاريخ الانتهاء",
"address":"العنوان","manufactureraddress":"عنوان المصنع","manufacturer":"المصنع","factoryaddress":"عنوان المصنع","maker":"المصنع","distributor":"الموزع","vendor":"المورد"}
def _fnkey(f): return _re.sub(r"[^0-9a-z\u0600-\u06FF]+","",(f or "").lower())
def tfield(f,L):
    if L=="en": return f
    m=_re.match(r"^Ingredient (\d+)$",f)
    if m: return f"مكوّن {m.group(1)}"
    return _FN_AR.get(_fnkey(f),f)
_NP=[
(r"^the Arabic line was not read on the label, so it was not compared$",lambda m,L=None:"السطر العربي لم يُقرأ من الملصق، فلم تتم مقارنته"),
(r"^the label reads these words differently, so their absence is not proven - check them by eye: (.*)$",lambda m,L=None:"الملصق بيقرا الكلمات دي بشكل مختلف، فغيابها مش مؤكد - راجعها بالعين: "+m.group(1)),
(r"^words the label reads differently, so their absence is not proven \(manual review\): (.*)$",lambda m,L=None:"كلمات الملصق بيقراها بشكل مختلف، فغيابها مش مؤكد (مراجعة يدوية): "+m.group(1)),
(r"^words the label read that the reference does not contain - not proven extra \(manual review\): (.*)$",lambda m,L=None:"كلمات قرأها الملصق ومش موجودة في المواصفة - مش دليل إنها زيادة (مراجعة يدوية): "+m.group(1)),
(r"^reference words the label did not produce - not proven missing \(manual review\): (.*)$",lambda m,L=None:"كلمات في المواصفة ما قرأهاش الملصق - مش دليل إنها ناقصة (مراجعة يدوية): "+m.group(1)),
(r"^words on the label that are not in the reference \(manual review\): (.*)$",lambda m,L=None:"كلمات على الملصق ومش في المواصفة (مراجعة يدوية): "+m.group(1)),
(r"^words in the reference that are not on the label \(manual review\): (.*)$",lambda m,L=None:"كلمات في المواصفة ومش ظاهرة على الملصق (مراجعة يدوية): "+m.group(1)),
(r"^spelling only \(reference/label\): (.*)$",lambda m,L=None:"فروق إملائية فقط (المواصفة/الملصق): "+m.group(1)),
(r"^spelling differences: (.*)$",lambda m,L=None:"فروق إملائية: "+m.group(1)),
(r"^part of this line could not be read with confidence, so it was not compared$",lambda m,L=None:"جزء من هذا السطر لم يُقرأ بثقة، فلم تتم مقارنته"),
(r"^part of the label line could not be read, so it was not compared$",lambda m,L=None:"جزء من سطر الملصق لم يُقرأ، فلم تتم مقارنته"),
(r"^Take the photo again: fill the frame with the label, straight on, no flash$",lambda m,L=None:"صوّر تاني: املا الكادر بالملصق، عموديًا عليه، ومن غير فلاش"),
(r"^Take the photo again: fill the frame with the label, no flash$",lambda m,L=None:"صوّر تاني: املا الكادر بالملصق، ومن غير فلاش"),
(r"^Some words in the ingredients line could not be read with confidence[^$]*$",lambda m,L=None:"في كلمات في سطر المكونات مش مقروءة بثقة، ومش هحسبها فرق ولا هخمّنها"),
(r"^the two readings of this line differ - one reading: (.*?), the other: (.*)$",lambda m,L=None:"قراءتين للسطر ده مختلفين - قراءة: "+m.group(1)+"، والقراءة التانية: "+m.group(2)),
(r"^the label line could not be read, so it was not compared$",lambda m,L=None:"سطر الملصق لم يُقرأ، فلم تتم مقارنته"),
(r"^the spec line could not be read clearly, so it was not compared$",lambda m,L=None:"سطر المواصفات لم يُقرأ بوضوح، فلم تتم مقارنته"),
(r"^Upload the label again, or a sharper photo of this line$",lambda m,L=None:"ارفع الملصق مرة أخرى، أو صورة أوضح لهذا السطر"),
(r"^Upload the spec again, or the original Excel/CSV/PDF$",lambda m,L=None:"ارفع المواصفات مرة أخرى، أو الملف الأصلي Excel/CSV/PDF"),
(r"^Not found on label$",lambda m,L=None:"غير موجود على الملصق"),
(r"^only on the label: the reference upload has no such field$",lambda m,L=None:"موجود على الملصق بس: المواصفات مفيهاش البند ده"),
(r"^The second read failed three times, so this line is not confirmed\.$",lambda m,L=None:"القراءة التانية فشلت ٣ مرات، فالسطر ده مش مؤكد."),
(r"^only on the label: the reference has no line in this language$",lambda m,L=None:"موجود على الملصق بس: المواصفات مفيهاش سطر باللغة دي"),
(r"^the two reads of this line disagree, so it is not reported as a difference$",lambda m,L=None:"القراءتين للسطر ده مختلفين، فمش بيتحسب فرق"),
(r"^a separator is missing or added: the reference has (\d+), the label has (\d+)$",lambda m,L=None:f"فاصل ناقص أو زائد: المواصفات فيها {m.group(1)}، والملصق فيه {m.group(2)}"),
(r"^the E-number differs: (.*)$",lambda m,L=None:"رقم الـE مختلف: "+m.group(1)),
(r"^the reader combined this line with another field$",lambda m,L=None:"القارئ جمع السطر ده مع بند تاني"),
(r"^text on the photo did not fit a comparison field$",lambda m,L=None:"النص ده ظاهر في الصورة، والقارئ ما قدرش يربطه ببند للمقارنة"),
(r"^the words and numbers are the same; only a punctuation mark differs: (.*)$",lambda m,L=None:"الفرق في علامة ترقيم بس: "+m.group(1).replace("(nothing)","مش ظاهر")),
(r"^the words are the same; only a space differs: (.*)$",lambda m,L=None:"الكلام زي بعض؛ اللي مختلف مسافة بس: "+m.group(1).replace("(nothing)","مش ظاهر")),
(r"^the difference: (.*)$",lambda m,L=None:"الفرق: "+m.group(1).replace("(nothing)","غير موجود")),
(r"^a word in this line is not complete in the photo, so the printed text cannot be confirmed$",lambda m,L=None:"السطر مش واضح في الصورة، بصّ عليه"),
(r"^the label line could not be read clearly$",lambda m,L=None:"السطر ما اتقراش بوضوح من الملصق"),
(r"^the readings of this line do not agree$",lambda m,L=None:"السطر ده اتقرأ بشكلين مختلفين، بصّ عليه"),
(r"^the reference ends in the middle of the tax number$",lambda m,L=None:"النص المرجعي بيقف في نص الرقم الضريبي"),
(r"^the difference was not confirmed by a second read$",lambda m,L=None:"القراءة التانية ما أكدتش الفرق"),
(r"^the comparison could not run on this line$",lambda m,L=None:"المقارنة ما اشتغلتش على السطر ده"),


(r"^the barcode differs: (.*) / (.*)$",lambda m,L=None:"الباركود مختلف: "+m.group(1)+" / "+m.group(2)),
(r"^the date differs \(the reference: (.*), the label: (.*)\)$",lambda m,L=None:"التاريخ مختلف (المواصفات: "+m.group(1)+"، الملصق: "+m.group(2)+")"),
(r"^Add: (.*)$",lambda m,L=None:"أضف: "+m.group(1)),
(r"^gap or missing digit in the reading, so it was not compared$",lambda m,L=None:"فراغ أو رقم ناقص في القراءة، فلم تتم المقارنة"),
(r"^Label should read: (.*)$",lambda m,L=None:"يجب أن يُكتب على الملصق: "+m.group(1)),
(r"^Same number, different unit: spec (.*), label (.*)$",lambda m,L=None:f"نفس الرقم بوحدة مختلفة: المواصفة ({m.group(1)})، الملصق ({m.group(2)})"),
(r"^English and Arabic origin lines disagree \(EN: (.*), AR: (.*)\)$",lambda m,L=None:f"سطرا بلد المنشأ بالإنجليزي والعربي غير متفقين (EN: {m.group(1)}، AR: {m.group(2)})"),
(r"^Present in (Arabic|English) list, missing in (English|Arabic) list$",lambda m,L=None:"موجود في قائمة "+("العربية" if m.group(1)=="Arabic" else "الإنجليزية")+"، وناقص في قائمة "+("الإنجليزية" if m.group(2)=="English" else "العربية")),
(r"^same ingredient: the word (.*) only specifies it$",lambda m,L=None:"نفس المكوّن: كلمة ("+m.group(1)+") تحدد نوعه فقط"),
(r"^same ingredient, but a qualifier differs: (.*)$",lambda m,L=None:"نفس المكوّن، لكن الصفة مختلفة: "+m.group(1)),
(r"^same ingredient, but a word is added or missing: (.*)$",lambda m,L=None:"نفس المكوّن، لكن هناك كلمة زائدة أو ناقصة: "+m.group(1)),
(r"^same ingredient, but the E-number differs \((.*)\)$",lambda m,L=None:"نفس المكوّن، لكن رقم الـE مختلف ("+m.group(1)+")"),
(r"^same ingredient, but the number differs \((.*)\)$",lambda m,L=None:"نفس المكوّن، لكن الرقم مختلف ("+m.group(1)+")"),
(r"^the E-number differs \((.*)\)$",lambda m,L=None:"رقم الـE مختلف ("+m.group(1)+")"),
(r"^the number differs \((.*)\)$",lambda m,L=None:"الرقم مختلف ("+m.group(1)+")"),
(r"^a qualifier differs: (.*)$",lambda m,L=None:"الصفة مختلفة: "+m.group(1)),
(r"^a word is added or missing: (.*)$",lambda m,L=None:"هناك كلمة زائدة أو ناقصة: "+m.group(1)),
(r"^(.*) \(the label adds: (.*)\)$",lambda m,L=None:_tn(m.group(1),L)+" (الملصق يضيف: "+m.group(2)+")"),
(r"^(.*) \(the label is missing: (.*)\)$",lambda m,L=None:_tn(m.group(1),L)+" (الملصق ناقصه: "+m.group(2)+")"),
(r"^the E-number differs: the label has (.*), the reference does not; the reference has (.*), the label does not$",lambda m,L=None:"رقم الـE مختلف: الملصق فيه "+m.group(1)+" والمواصفات ليس فيها، والمواصفات فيها "+m.group(2)+" والملصق ليس فيه"),
(r"^the E-number differs: the label has (.*), the reference does not$",lambda m,L=None:"رقم الـE مختلف: الملصق فيه "+m.group(1)+" والمواصفات ليس فيها"),
(r"^the E-number differs: the reference has (.*), the label does not$",lambda m,L=None:"رقم الـE مختلف: المواصفات فيها "+m.group(1)+" والملصق ليس فيه"),
(r"^the label adds: (.*)$",lambda m,L=None:"الملصق يضيف: "+m.group(1)),
(r"^the label is missing: (.*)$",lambda m,L=None:"الملصق ناقصه: "+m.group(1)),
(r"^same ingredient, written differently on the label$",lambda m,L=None:"نفس المكوّن، مكتوب بشكل مختلف على الملصق"),
(r"^same ingredient, spelled slightly differently on the label$",lambda m,L=None:"نفس المكوّن، مكتوب بحروف مختلفة قليلًا على الملصق"),
(r"^same value, the label adds words$",lambda m,L=None:"نفس القيمة، والملصق فيه كلمات زائدة"),
(r"^same value, the unit is only written on one side$",lambda m,L=None:"نفس القيمة، والوحدة مكتوبة على ناحية واحدة فقط"),
(r"^missing from the label: (.*)$",lambda m,L=None:"غير موجود على الملصق: "+m.group(1)),
(r"^different on the label: (.*)$",lambda m,L=None:"مختلف على الملصق: "+_tn(m.group(1),L)),
(r"^the reference list is shorter than the label's \((\d+) words against (\d+)\): the extra words are on the label and missing from the reference, not a reading error$",lambda m,L=None:"قائمة المكونات في المواصفة أقصر من الملصق ("+m.group(1)+" كلمة مقابل "+m.group(2)+"): الكلمات الزرقاء موجودة على الملصق وناقصة من المواصفة، وليست خطأ في قراءة الملصق"),
(r"^words on the label that are not in the reference: (.*)$",lambda m,L=None:"كلمات على الملصق وليست في المواصفة: "+m.group(1)),
(r"^words in the reference that are not on the label: (.*)$",lambda m,L=None:"كلمات في المواصفة وليست على الملصق: "+m.group(1)),
(r"^E-numbers the label declares and the reference does not: (.*)$",lambda m,L=None:"أرقام E التي يذكرها الملصق ولا تذكرها المواصفة: "+m.group(1)),
(r"^E-numbers the reference declares and the label does not: (.*)$",lambda m,L=None:"أرقام E التي تذكرها المواصفة ولا يذكرها الملصق: "+m.group(1)),
(r"^(.*) \(different sub-list\)$",lambda m,L=None:m.group(1)+" (القائمة داخل الأقواس مختلفة)"),
(r"^his own note: shown for reference, not compared$",lambda m,L=None:"ملاحظتك أنت: معروضة للمراجعة فقط، ولا تدخل في المقارنة"),
(r"^same words in a different order$",lambda m,L=None:"نفس الكلمات بترتيب مختلف"),
(r"^same ingredient, but (.*)$",lambda m,L=None:"نفس المكوّن، لكن "+_tn(m.group(1),L)),

]
def tn(x,L=None):
    L=L or lang()
    if L=="en" or not x: return x
    return _tn(x,L)
def _tn(x,L):
    if " | " in x: return " | ".join(_tn(p,L) for p in x.split(" | "))
    for p,f in _NP:
        m=_re.match(p,x,_re.S)
        if m:
            y=f(m,L)
            if L=="ar": y=_re.sub(r"\+(\d+) more",lambda m:"+"+m.group(1)+" أخرى",y)
            return y
    return x
import requests as _rq, mimetypes as _mt
SPEC_PROMPT="""You read a photo or scan of a food product specification sheet for a quality-control review. Find the table with columns Field | English | Arabic and transcribe every row exactly as printed. Write every ingredient name exactly as the sheet prints it: if it says لبن write لبن, if it says لبن بقري keep بقري, and never add or drop a qualifier such as بقري أو جاموسي أو نباتي أو طبيعي أو بلدي. Do not correct, translate or complete anything. Keep Arabic-Indic digits as printed. If the sheet has no Arabic for a row, set ar to an empty string, and likewise for English. Each ingredient is its own row named Ingredient 1, Ingredient 2, and so on, in order. If a row is blurry, cut off or unclear, still give your best reading, put ? for any single character you cannot tell, and give LOW conf (below 0.6). conf is how sure you are of the exact characters of that row (1 = perfectly sharp).
Also give every row a "canon": one code from this fixed list that says what the row is, in English, so a row on a sheet written in one language can meet the same field on a label written in another: product_name, brand, net_weight, gross_weight, weight, price_per_kg, total, pieces, ingredients, allergens, storage, manufacturer, origin, production_date, expiry_date, barcode, tax_number, address, instructions, nutrition, standard, notes, other. Use "other" when nothing fits and never invent a code outside the list.
Return ONLY JSON: {"rows": [{"field": str, "en": str, "ar": str, "canon": str, "conf": 0-1}]}"""
SPEC_PASS_ADD="""
This table may be long, so you read it in parts. Return at most %d data rows in this part. %s
Return ONLY JSON: {"rows": [{"field": str, "en": str, "ar": str, "conf": 0-1}], "more": true or false, "total_rows": integer, your estimate of how many data rows the whole table has}. Set more to true if data rows remain after the ones you return, otherwise false."""
def _clean_rows(raw):
    out=[]
    for x in raw:
        if not isinstance(x,dict): continue
        f=str(x.get("field") or "").strip(); en=str(x.get("en") or "").strip(); ar=str(x.get("ar") or "").strip()
        try: c=float(x.get("conf",0) or 0)
        except Exception: c=0.0
        if not f or f.lower() in ("field","الحقل") or not (en or ar): continue
        # a row whose cells are only the column headings is the table header, not a product line
        _hdr={"en","english","eng","ar","arabic","ع","عربي","العربي","الانجليزي","الإنجليزي","القيمة","value"}
        if en.strip().lower() in _hdr and ar.strip().lower() in _hdr: continue
        if "?" in en+ar: c=min(c,0.4)
        out.append({"field":f,"en":en,"ar":ar,"canon":str(x.get("canon") or "").strip().lower(),"conf":c})
    return _dedupe_rows(out)
def _fkey(f):
    """Field-name key for spotting the same cell emitted twice in one read."""
    t=(f or "").strip().lower().rstrip(":").strip()
    return "".join(t.split())
def _name_key(v):
    """A product name as the same name: the Arabic spelling variants he never counts (hamza forms, ta-marbuta,
    alef-maksura) folded away, digits unified. Latin letters and accents stay exactly as printed."""
    import langkit as _lk
    t=_lk.digits(v or "")
    for a,b in (("\u0623","\u0627"),("\u0625","\u0627"),("\u0622","\u0627"),("\u0649","\u064a"),
                ("\u0629","\u0647"),("\u0624","\u0648"),("\u0626","\u064a")):
        t=t.replace(a,b)
    return "".join(ch for ch in t.lower() if ch.isalnum())
def _dedupe_rows(rows):
    """One field name is one value in a spec sheet. If a read emits the same name twice (usually the reader re-reading a cell as a continuation line), keep the better reading and drop the other, so the same file in both slots can never differ against itself."""
    out=[]; pos={}
    for x in rows:
        k=_fkey(x.get("field"))
        if not k: continue
        if k not in pos:
            pos[k]=len(out); out.append(x); continue
        prev=out[pos[k]]
        same=(prev.get("en","")==x.get("en","") and prev.get("ar","")==x.get("ar",""))
        if same: continue
        try: pc=float(prev.get("conf") or 0); xc=float(x.get("conf") or 0)
        except Exception: pc=xc=0.0
        plen=len(prev.get("en") or "")+len(prev.get("ar") or ""); xlen=len(x.get("en") or "")+len(x.get("ar") or "")
        if (xc,xlen)>(pc,plen): out[pos[k]]=x
    return out
class PhotoGate(Exception):
    """The photo itself is not good enough to compare: a retake is asked for before any verdict."""
    def __init__(self,codes):
        self.codes=list(codes or [])
        Exception.__init__(self,"," .join(self.codes))
class SpecEmpty(ValueError):
    """The spec read produced no rows at all: that needs its own page, not a one-line error."""
SPEC_NO_READER=("قراءة ورقة المواصفات من صورة محتاجة قارئ جداول، والتطبيق بقى بيقرا صور الملصقات بـ Azure Vision بس. "
                "ارفع المواصفات كملف Excel أو CSV أو PDF بجدول، أو استخدم صورة الملصق. / Reading a spec sheet from a photo needs a table reader; the app now reads label photos with Azure Vision only. "
                "Upload the spec as an Excel, CSV or PDF table.")
def _spec_from_rows(out):
    if not out: raise SpecEmpty("no spec rows")
    scal,ing=[],[]
    for x in out:
        if x["field"].lower().startswith("ingredient"): ing.append({"en":x["en"],"ar":x["ar"]})
        else: scal.append((x["field"],x["en"],x["ar"]))
    _raw=[]
    for x in out:
        for _ln in (x.get("raw") or "").splitlines():
            _ln=_ln.strip()
            if _ln and _ln not in _raw: _raw.append(_ln)
    d={"fields":scal,"ingredients":ing,
       "canon":{x["field"]:(x.get("canon") or "") for x in out},
       "gloss":{x["field"]:((x.get("en") or "").strip()) for x in out}}
    if _raw: d["raw_text"]="\n".join(_raw)     # every line the reference read returned, for the document check
    return d,out
def read_spec_pass(path, done=0, last=None, limit=10, nowait=False):
    """A spec sheet photographed on paper, read with the same reader as the label: Azure AI Vision returns every
    printed line in one call, and each line is mapped to the field names it prints. No chat reader, no paging:
    `more` is always False because one call already has the whole sheet."""
    return hosted.read_spec_pass(path, done, last, limit, nowait)
SPEC_TEXT_PROMPT="""You read a food product specification sheet that a quality-control engineer pasted as free text, and you turn the whole paste into structured rows with the columns Field | English | Arabic.

Rules:
- Every line of the paste must end up inside some row value. Drop nothing, shorten nothing.
- Copy each value verbatim, exactly as written, in full. Never translate, correct, complete or summarise, and never return only part of a value.
- An ingredient paragraph stays whole: return the entire paragraph from its first word to its last as the value of Ingredients (or split it into Ingredient 1, Ingredient 2, ... one row each, each copied verbatim in the printed order, the last one ending where the paragraph ends).
- Field names a spec sheet uses: Product Name, Ingredients, Allergens, Net Weight, Pieces per box, Shelf Life, Barcode, Origin, Standard, Production Date, Expiry Date.
- Put a value in the column of the language it is written in; leave the other empty.
- A line that is not a field value (a note, a count, a code) keeps its whole wording under the field name "ملاحظات".

Return ONLY JSON: {"rows": [{"field": str, "en": str, "ar": str, "conf": 0-1}]}"""
def _norm_cell(s):
    """Letters and digits only, so a line of the paste can be checked against the values read from it."""
    t=(s or "").replace("\u0640","")
    for a,b in (("\u0623","\u0627"),("\u0625","\u0627"),("\u0622","\u0627"),("\u0649","\u064a"),("\u0629","\u0647")):
        t=t.replace(a,b)
    return "".join(ch for ch in t if ch.isalnum() and not ("\u064b"<=ch<="\u0652"))
def _strip_lead_marks(v):
    """A bullet or dash in front of a value is the sheet's layout, not part of the value."""
    return (v or "").strip().lstrip("\u2022\u00b7*-\u2013\u2014").strip()
def _strip_self_label(f,v):
    """A value that starts by repeating its own field name keeps only the value."""
    m=_re.match(r"^\s*([^:\uff1a]{2,40})[:\uff1a]\s*(.+)$",v or "",_re.S)
    if m and _fkey(m.group(1))==_fkey(f): return m.group(2).strip()
    return v
def _latin(s):
    return sum(1 for ch in s if "a"<=ch.lower()<="z")>sum(1 for ch in s if "\u0600"<=ch<="\u06ff")
def _merge_read_rows(raw):
    """The same field name twice in one read is one value cut in two, not a duplicate: keep both halves instead of dropping one."""
    out=[];pos={}
    _hdr={"en","english","eng","ar","arabic","\u0639","\u0639\u0631\u0628\u064a","\u0627\u0644\u0639\u0631\u0628\u064a","\u0627\u0644\u0627\u0646\u062c\u0644\u064a\u0632\u064a","\u0627\u0644\u0625\u0646\u062c\u0644\u064a\u0632\u064a","\u0627\u0644\u0642\u064a\u0645\u0629","value"}
    for x in raw:
        if not isinstance(x,dict): continue
        f=str(x.get("field") or "").strip();en=str(x.get("en") or "").strip();ar=str(x.get("ar") or "").strip()
        try: c=float(x.get("conf",0) or 0)
        except Exception: c=0.0
        if not f or f.lower() in ("field","\u0627\u0644\u062d\u0642\u0644") or not (en or ar): continue
        if en.lower() in _hdr and ar.lower() in _hdr: continue
        en=_strip_lead_marks(_strip_self_label(f,en)); ar=_strip_lead_marks(_strip_self_label(f,ar))
        if not (en or ar): continue
        k=_fkey(f)
        if k in pos:
            r=out[pos[k]]
            for col,v in (("en",en),("ar",ar)):
                if v and v not in r[col]: r[col]=(r[col]+" "+v).strip()
            r["conf"]=max(r["conf"],c)
            continue
        pos[k]=len(out);out.append({"field":f,"en":en,"ar":ar,"conf":c})
    return out
def _cover_paste(rows,text):
    """Nothing he pasted may go missing: a value the reader cut short is completed from the line it came from, and a line it did not place is kept as its own row."""
    lines=[]
    for raw in (text or "").splitlines():
        for part in raw.replace("\u2022","\n\u2022").splitlines():
            L=part.strip().strip("\u2022").strip()
            if L: lines.append(L)
    if not lines: return rows
    for L in lines:
        m=_re.match(r"^([^:\uff1a]{2,40})[:\uff1a]\s*(.+)$",L)
        f=(m.group(1).strip() if m else "")
        body=(m.group(2).strip() if m else L)
        n=_norm_cell(body)
        if len(n)<3: continue
        if any(n in _norm_cell(r["en"]+" "+r["ar"]) for r in rows): continue
        frag=[r for r in rows if _norm_cell(r["en"]+" "+r["ar"]) and _norm_cell(r["en"]+" "+r["ar"]) in n]
        if frag and sum(len(_norm_cell(r["en"]+" "+r["ar"])) for r in frag)>=0.75*len(n): continue
        col="en" if _latin(body) else "ar"
        if len(frag)==1 and len(_norm_cell(frag[0]["en"]+" "+frag[0]["ar"]))>=6:
            frag[0][col]=body; continue
        hit=None
        if f:
            for r in rows:
                if _fkey(r["field"])==_fkey(f): hit=r; break
        if hit is None:
            for r in rows:
                if _fkey(r["field"])==_fkey("\u0645\u0644\u0627\u062d\u0638\u0627\u062a"): hit=r; break
        if hit is not None:
            hit[col]=(hit[col]+" \u2022 "+body).strip() if hit[col] else body
        else:
            rows.append({"field":f or "\u0645\u0644\u0627\u062d\u0638\u0627\u062a","en":body if col=="en" else "","ar":body if col=="ar" else "","conf":0.6})
    return rows
_ORIGIN_RX=_re.compile(r"(?:\u0628\u0644\u062f\s*\u0627\u0644\u0645\u0646\u0634\u0623|\u0628\u0644\u062f\s*\u0627\u0644\u0645\u0646\u0634\u0627|\u0635\u0646\u0639\s*\u0641\u064a|\u0645\u0646\u062a\u062c\s*\u0641\u064a|\u0627\u0646\u062a\u0627\u062c\s*\u0641\u064a|\u0625\u0646\u062a\u0627\u062c\s*\u0641\u064a|made\s+in|country\s+of\s+origin)\s*[:\-]?\s*([^\n\u060c,;]{2,40})",_re.I)
def _fill_origin(rows,text):
    """The origin is easy for the reader to fold into a note. When it did, his own words go in as the origin instead of leaving the field empty."""
    for r in rows:
        if "origin" in _fnkey(r["field"]) or "\u0645\u0646\u0634" in r["field"]: return rows
    m=_ORIGIN_RX.search(text or "")
    if not m: return rows
    v=m.group(1).strip(" .-\u060c\u061b")
    v=_re.sub(r"\s*(?:\u0645\.?\s*\u0645\.?\s*\u0645\.?|\u0645\u0645\u0645)\s*$","",v).strip()
    if len(v)<2: return rows
    col="en" if _latin(v) else "ar"
    rows.append({"field":"Origin" if col=="en" else "\u0628\u0644\u062f \u0627\u0644\u0645\u0646\u0634\u0623","en":v if col=="en" else "","ar":v if col=="ar" else "","conf":0.9})
    return rows
def _ground_rows(rows,text):
    """A row the reader returned is kept only when its value is literally in what he pasted. The reader is
    told never to translate and never to invent, but a paste is a model call, and a value that is not in the
    paste is not his data: it is dropped here, and _cover_paste then puts back every pasted line the reader
    missed, verbatim. Nothing that was not typed can reach the stored reference."""
    base=_norm_cell(text or "")
    if not base: return rows
    out=[]
    for r in rows or []:
        en=str(r.get("en") or ""); ar=str(r.get("ar") or "")
        keep=[]
        for col,v in (("en",en),("ar",ar)):
            n=_norm_cell(v)
            if v and n and n in base: keep.append((col,v))
        if not keep: continue
        r=dict(r); r["en"]=""; r["ar"]=""
        for col,v in keep: r[col]=v
        out.append(r)
    return out


def _script_ok(v,lang):
    """A value must be written in the script its column claims. Arabic in the Arabic column, and no Arabic in
    the Latin column. French, German, Spanish and English all live in the Latin column: that column is a
    script, not a language, so nothing is translated or reassigned here."""
    ar=any("\u0600"<=ch<="\u06ff" for ch in (v or ""))
    return ar if lang=="ar" else (not ar)


def _row_key(f,v):
    return (str(f or "").strip().lower(), _norm_cell(str(v or "")))


def _agree_rows(a,b):
    """A reference row is stored only when two independent reads of the same file agree on it: same field,
    same column, same value. A row only one read produced, or two reads that disagree, is kept but marked
    unconfirmed (conf below 0.6) so he sees it as something to check, never as settled reference. A value
    written in the wrong script for its column is dropped, and so is a row in a language the rest of the
    document does not use. Nothing is translated on this path."""
    if not a: return b or []
    if not b: return a
    have={_row_key(r.get("field"),r.get(lang)) for r in b for lang in ("en","ar") if str(r.get(lang) or "").strip()}
    out=[]
    for r in a:
        nr=dict(r); nr["en"]=""; nr["ar"]=""; ok=False
        for lang in ("en","ar"):
            v=str(r.get(lang) or "")
            if not v.strip(): continue
            if not _script_ok(v,lang): continue          # wrong script for the column: not his data
            nr[lang]=v
            if _row_key(r.get("field"),v) in have: ok=True
        if not (nr["en"].strip() or nr["ar"].strip()): continue
        nr["conf"]=1.0 if ok else 0.5                    # 0.5 shows in the app as a row to confirm
        if not ok: nr["unconfirmed"]=True
        out.append(nr)
    return out


def read_spec_text(text):
    """A pasted spec sheet needed a text reader; the app has none now. Upload the spec as Excel, CSV or PDF."""
    raise RuntimeError(SPEC_NO_READER)
REF_FIELDS=[("Product Name","",""),("Allergens","",""),("Standard","",""),("Origin","",""),
            ("Shelf Life","",""),("Pieces per box","",""),("Barcode","",""),("Net Weight","",""),
            ("Production Date","",""),("Expiry Date","","")]
def _read_any_rows(path):
    """One read of any written reference, as rows. Called twice by read_spec_any so the two readings can be
    compared before anything is stored."""
    lab=hosted.read_hosted(path,{"fields":list(REF_FIELDS),"ingredients":[]})
    rows=[]
    f=(lab or {}).get("fields") or {}
    for name,_,_ in REF_FIELDS:
        v=f.get(name) or {}
        en=str((v.get("en") or (None,0))[0] or "").strip()
        ar=str((v.get("ar") or (None,0))[0] or "").strip()
        if en or ar: rows.append({"field":name,"en":en,"ar":ar,"conf":1.0})
    ing=(lab or {}).get("ingredients") or {}
    aar=" ".join([str(x).strip() for x in (ing.get("ar") or []) if str(x).strip()])
    aen=" ".join([str(x).strip() for x in (ing.get("en") or []) if str(x).strip()])
    if aar or aen: rows.append({"field":"Ingredients","en":aen,"ar":aar,"conf":1.0})
    return rows


def read_spec_any(path):
    """Any written reference, not only a three-column table: a photo, a scan, a printed sheet, a label.
    Read twice: a row is kept as reference only where both readings agree."""
    rows=_read_any_rows(path)
    if not rows: raise SpecEmpty("no spec rows")
    try:
        alt=_read_any_rows(path)
        rows=_agree_rows(rows,alt)
    except Exception:
        rows=[dict(r,conf=0.5,unconfirmed=True) for r in rows]      # a single reading is not a reference
    if not rows: raise SpecEmpty("no spec rows")
    return _spec_from_rows(rows)[0]

def _retry_unclear_spec(path,spec):
    """The lines of a spec table photographed on paper that came back unclear get one more look, the same way
    the label does: two overlapping bands of the picture at full resolution, read with only those line names
    and no reference values in the prompt. A value that comes back fills its line; a line that stays empty is
    still shown as unread, never dropped."""
    try:
        uf=set(spec.get("unclear_fields") or ())
        names=[f for f,_e,_a in (spec.get("fields") or []) if f in uf]
        if not names: return spec
        sub={"fields":[(n,"","") for n in names],"ingredients":[],"plain_photo":True}
        got={}
        for a,b in ((0.0,0.55),(0.45,1.0)):
            bp=_band(path,a,b)
            if not bp: continue
            try: lab2=_cached_read(bp,sub,cache_bust="spec_unclear_band")
            except (hosted.RateWait,hosted.Busy): raise
            except Exception: continue
            for n in names:
                v=(lab2.get("fields") or {}).get(n) or {}
                val=next(((v.get(l) or (None,0))[0] for l in ("en","ar") if (v.get(l) or (None,0))[0]), "")
                if val: got.setdefault(n,[]).append(val)
        if not got: return spec
        fields=[]
        for f,en,ar in (spec.get("fields") or []):
            if f in got and got[f]:
                v=got[f][0]
                arv=bool(_re.search(r"[\u0600-\u06FF]",v))
                fields.append((f,(v if not arv else (en or "")),(v if arv else (ar or ""))))
                uf.discard(f)
            else: fields.append((f,en,ar))
        spec["fields"]=fields; spec["unclear_fields"]=sorted(uf)
        return spec
    except (hosted.RateWait,hosted.Busy): raise
    except Exception: return spec

def read_spec_image(path):
    sr=request.form.get("spec_rows") if request else None
    if sr:
        try:
            rw=_clean_rows(json.loads(sr)); rw,c,w,h=_cap_rows(rw,path)
            return _spec_from_rows(rw)
        except ValueError: raise
        except Exception: pass
    crows,ctotal=spec_cached(path)
    if crows:
        crows=_dedupe_rows(crows)
        crows,c,w,h=_cap_rows(crows,path)
        return _spec_from_rows(crows)
    rows,seen,done,last,limit=[],set(),0,None,10
    more=False; total=0
    for _ in range(16):
        try: new,more,total=read_spec_pass(path,done,last,limit)
        except ValueError as e:
            if str(e)=="SHRINK" and limit>2: limit=max(2,limit//2); continue
            if str(e)=="SHRINK": raise ValueError("جدول المواصفات في الصورة طويل ولم يُقرأ كاملًا. ارفع المواصفات كملف Excel أو CSV، أو صوّر الجدول أوضح. / The spec table in the image is too long to read.")
            raise
        added=0
        if rows and new and new[0]["field"]==rows[-1]["field"]: new=new[1:]
        for x in new:
            k=(x["field"],x["en"],x["ar"])
            if k not in seen: seen.add(k); rows.append(x); added+=1
        done=len(rows); last=[x["field"] for x in rows[-2:]]
        if not more or not added: break
    if more:
        # A table read in parts that stopped before the end is not the spec: every line the user typed has to
        # be in it, or the check compares against half a sheet and says nothing about the missing half.
        raise ValueError(("جدول المواصفات في الصورة ما اتقراش كله (%d سطر من %d). ارفع المواصفات كملف Excel أو CSV، أو صوّر الجدول أوضح."
                          " / The spec table in the photo was not read completely (%d rows of %d). Upload the spec as Excel or CSV, or photograph the table more clearly.")
                         % (len(rows), (total or 0), len(rows), (total or 0)))
    rows=_dedupe_rows(rows)
    # No second opinion here any more. The table reader copies what the sheet prints, line by line, so a generic
    # second read that only knows a fixed field list cannot confirm or deny those rows: it used to mark every row
    # it did not recognise as unclear (conf 0.5), which is why a photographed sheet compared on Origin alone.
    for r in rows: r.setdefault("conf",0.95)
    spec_store(path,rows)
    rows,c,w,h=_cap_rows(rows,path)
    return _spec_from_rows(rows)
@app.errorhandler(Exception)
def _safe_page(e):
    """The backstop: stored data that cannot be read degrades to a plain page, never a 500 with a stack."""
    from werkzeug.exceptions import HTTPException
    if isinstance(e, HTTPException): return e
    try:
        import traceback; traceback.print_exc()
    except Exception: pass
    L=lang()
    msg=("حصلت مشكلة في قراءة البيانات، والصفحة دي مش متاحة دلوقتي. جرّب تاني بعد شوية."
         if L=="ar" else "Something went wrong reading the stored data. This page is not available right now; try again in a moment.")
    home=("فحص جديد" if L=="ar" else "New check")
    return ("<html dir=%s><meta charset=utf-8><body style='font-family:system-ui;padding:40px;max-width:640px;margin:auto'>"
            "<h3>%s</h3><p><a href='/'>%s</a></p></body></html>")%("rtl" if L=="ar" else "ltr",msg,home), 500

@app.route("/spec_read",methods=["POST"])
def spec_read():
    d=tempfile.mkdtemp()
    try:
        f=request.files.get("spec")
        if not f: return json.dumps({"error":T("qp_none")}),400,{"Content-Type":"application/json"}
        pth=d+"/s.jpg"; f.save(pth)
        _why,_w,_h=_clarity(pth)
        if _why:
            return json.dumps({"error":_rej(_why,"spec",_w)[1]},ensure_ascii=False),400,{"Content-Type":"application/json"}
        try: last=json.loads(request.form.get("last") or "[]")
        except Exception: last=[]
        if not int(request.form.get("done") or 0):
            crows,ctotal=spec_cached(pth)
            if crows:
                crows=_dedupe_rows(crows)
                crows,c,w,h=_cap_rows(crows,pth)
                return json.dumps({"rows":crows,"more":False,"total":ctotal or len(crows)},ensure_ascii=False),200,{"Content-Type":"application/json"}
        try:
            rows,more,total=read_spec_pass(pth,int(request.form.get("done") or 0),[str(x) for x in last][:2],max(2,min(12,int(request.form.get("limit") or 10))),nowait=True)
        except hosted.RateWait as w:
                _r=float(hosted.LAST_RESET or 0)
                return json.dumps({"wait":w.secs,"why":hosted.LAST_LIMIT,"reset":_r}),200,{"Content-Type":"application/json"}
        except ValueError as e:
            if str(e)=="SHRINK": return json.dumps({"shrink":True}),200,{"Content-Type":"application/json"}
            return json.dumps({"error":str(e)[:300]},ensure_ascii=False),400,{"Content-Type":"application/json"}
        except Exception as e: return json.dumps({"error":str(e)[:300]},ensure_ascii=False),400,{"Content-Type":"application/json"}
        rows,c,w,h=_cap_rows(rows,pth)
        return json.dumps({"rows":rows,"more":more,"total":total},ensure_ascii=False),200,{"Content-Type":"application/json"}
    finally:
        import shutil; shutil.rmtree(d,ignore_errors=True)
def authed():
    return True  # login removed at the owner's request: the tool opens with no password
@app.before_request
def gate():
    return
LOGIN="""<!doctype html><html lang="{{L}}" dir="{{D}}"><meta charset=utf-8><meta name=viewport content="width=device-width"><style>{{css|safe}}</style><header><a class="sw noprint" href="/lang?l={{OL}}">{{OLN}}</a><b>{{T("title")}}</b></header><main><div class=card style="max-width:420px;margin:auto"><form method=post>
<label>{{T("pw")}}</label><input type=password name=pw autofocus required><p><button>{{T("enter")}}</button></p>{% if bad %}<div class=warn>{{T("badpw")}}</div>{% endif %}</form></div></main>"""
def ctx():
    L=lang(); return dict(spj=hosted.SPEC_JS,css=CSS,L=L,D="rtl" if L=="ar" else "ltr",T=T,OL="en" if L=="ar" else "ar",OLN="English" if L=="ar" else "العربية",B=BUILD)
@app.route("/lang")
def setlang():
    l=request.args.get("l","ar"); l=l if l in ("ar","en") else "ar"
    from urllib.parse import urlparse
    rp=urlparse(request.referrer or "/").path or "/"
    ok=rp=="/library" or (rp.startswith("/p/") and rp.count("/")==2)
    r=make_response(redirect("/login" if "/login" in rp else (rp if ok else "/"))); r.set_cookie("ui",l,max_age=60*60*24*365,samesite="Lax",secure=True); return r
@app.route("/login",methods=["GET","POST"])
def login():
    if not PW: return T("nopw"),503
    if request.method=="POST":
        time.sleep(1)
        if hmac.compare_digest(request.form.get("pw","").encode(),PW.encode()):
            r=make_response(redirect("/")); r.set_cookie("lc",ser.dumps("ok"),httponly=True,secure=True,samesite="Lax",max_age=60*60*12); return r
        return render_template_string(LOGIN,bad=True,**ctx()),401
    return render_template_string(LOGIN,bad=False,**ctx())
HOME="""<!doctype html><html lang="{{L}}" dir="{{D}}"><meta charset=utf-8><meta name=viewport content="width=device-width"><style>{{css|safe}}</style><header><a class="sw noprint" href="/lang?l={{OL}}">{{OLN}}</a><b>{{T("title")}}</b> <small style="color:#ffd54f;font-weight:700">{{B}}</small> &nbsp; <a href="/library" class=noprint style="color:#fff;font-size:14px;text-decoration:underline">{{T("lib_nav")}}</a></header><div class=layout><aside class=side>{{sb|safe}}</aside><div class=content>{{nokey|safe}}
<div class=card><h2 class=qc-h>&#9889; {{T("qc_h")}}</h2><p class=qc-s>{{T("qc_s")}}</p><form id=f method=post action=/check enctype=multipart/form-data>
<div class=qc-grid><div class=qc-box id=bx1><span class=qc-n>1</span><label for=sp>{{T("qc_1")}}</label><small>{{T("qc_any")}}</small><input type=file id=sp name=spec><input type=file id=spc name=spec_cam accept="image/*" capture="environment" style="position:absolute;width:1px;height:1px;opacity:0;pointer-events:none"><br><label for=spc class="btn qc-cam">{{T("shoot")}}</label><span class=qc-fn id=fn1></span>
{% if groups %}<label for=pd style="margin-top:12px">{{T("qp_l")}}</label><select id=pd class=dsel><option value="">{{T("qp_dept")}}</option>{% for g in groups %}<option value="{{loop.index0}}">{{g.name or T("qp_nodept")}}</option>{% endfor %}</select><select id=pp name=product_id class=dsel hidden style="margin-top:6px"></select><small id=ph hidden>{{T("qp_hint")}}</small>{% endif %}</div>
<div class=qc-box id=bx2><span class=qc-n>2</span><label for=lab>{{T("qc_2")}}</label><small>{{T("qc_any2")}}</small><input type=file id=lab name=label><input type=file id=lbc name=label_cam accept="image/*" capture="environment" style="position:absolute;width:1px;height:1px;opacity:0;pointer-events:none"><br><label for=lbc class="btn qc-cam">{{T("shoot")}}</label><span class=qc-fn id=fn2></span></div><div class=qc-box id=bx3><span class=qc-n>+</span><label for=lbe>{{T("qc_extra")}}</label><small>{{T("qc_extra_s")}}</small><input type=file id=lbe name=label_extra accept="image/*" multiple><span class=qc-fn id=fn3></span></div></div>
<div class=qc-save id=svw><label class=qs-l><input type=checkbox id=sv name=save_product value=1 onchange="document.getElementById('svf').hidden=!this.checked;document.getElementById('svn').required=this.checked"> {{T("qs_chk")}}</label>
<div id=svf hidden class=qs-f><input type=text id=svn name=save_name maxlength=120 placeholder="{{T('qs_name')}}"><input type=text name=save_code maxlength=60 placeholder="{{T('qs_code')}}"></div></div>
<div class=qc-go><button id=b>{{T("check")}}</button> <small id=s></small></div>
<div class=qc-steps>{% for x in qst %}<span>{{x}}</span>{% endfor %}</div></form>
</div>
<script>{{spj|safe}}</script><script>
const f=document.getElementById('f');
[['sp','fn1','bx1'],['lab','fn2','bx2']].forEach(([i,n,x])=>{const e=document.getElementById(i);e.addEventListener('change',()=>{document.getElementById(n).textContent=e.files[0]?'\u2713 '+e.files[0].name:'';document.getElementById(x).classList.toggle('has',!!e.files[0]);});});
[['spc','fn1','bx1','sp'],['lbc','fn2','bx2','lab']].forEach(([i,n,x,m])=>{const c=document.getElementById(i);if(!c)return;c.addEventListener('change',()=>{if(!c.files[0])return;document.getElementById(n).textContent='\u2713 '+c.files[0].name;document.getElementById(x).classList.add('has');try{const d=new DataTransfer();d.items.add(c.files[0]);document.getElementById(m).files=d.files;}catch(e){}});});
const G={{gj|safe}};const pd=document.getElementById('pd'),pp=document.getElementById('pp');
function prodChanged(){const v=pp?pp.value:'';const sp=document.getElementById('sp');sp.required=!v;sp.disabled=!!v;const ph=document.getElementById('ph');if(ph)ph.hidden=!v;document.getElementById('svw').style.display=v?'none':'';}
if(pd&&pp){pd.addEventListener('change',()=>{pp.innerHTML='';if(pd.value===''){pp.hidden=true;prodChanged();return;}const g=G[+pd.value];const o0=document.createElement('option');o0.value='';o0.textContent={{T('qp_prod')|tojson}};pp.appendChild(o0);for(const p of g.items){const o=document.createElement('option');o.value=p.id;o.textContent=p.name+(p.code?' ('+p.code+')':'')+(p.spec?'':' *');pp.appendChild(o);}pp.hidden=false;prodChanged();});pp.addEventListener('change',prodChanged);}
f.addEventListener('submit',async e=>{e.preventDefault();const s=document.getElementById('s');s.textContent={{T('reading')|tojson}};document.getElementById('b').disabled=true;
const hasf=i=>{const el=document.getElementById(i);return !!(el&&el.files&&el.files[0]);};
const byp=document.getElementById('pp')&&document.getElementById('pp').value;
if(!byp&&!hasf('sp')&&!hasf('spc')){alert({{T('need_spec')|tojson}});document.getElementById('b').disabled=false;s.textContent='';return;}
if(!byp&&!hasf('lab')&&!hasf('lbc')){alert({{T('need_label')|tojson}});document.getElementById('b').disabled=false;s.textContent='';return;}
const fd=new FormData(f);
async function shrink(inp,nm,maxpx){const file=inp.files[0];if(!file||!(file.type||'').startsWith('image/'))return true;
let src=null;try{src=await createImageBitmap(file);}catch(x){}
if(!src){src=await new Promise(r=>{const u=URL.createObjectURL(file);const im=new Image();im.onload=()=>{URL.revokeObjectURL(u);r(im);};im.onerror=()=>{URL.revokeObjectURL(u);r(null);};im.src=u;});}
if(!src){if(file.size>1500000){alert({{T('badimg')|tojson}});return false;}return true;}
const w0=src.width||src.naturalWidth,h0=src.height||src.naturalHeight;const k=Math.min(1,(maxpx||2000)/Math.max(w0,h0));
const c=document.createElement('canvas');c.width=Math.round(w0*k);c.height=Math.round(h0*k);const g2=c.getContext('2d');g2.fillStyle='#fff';g2.fillRect(0,0,c.width,c.height);g2.drawImage(src,0,0,c.width,c.height);
const enc=q=>new Promise(r=>c.toBlob(r,'image/jpeg',q));let blob=await enc(0.95);if(blob&&blob.size>2600000)blob=await enc(0.85);if(blob&&blob.size>2600000)blob=await enc(0.7);
if(blob){fd.set(nm,blob,nm+'.jpg');addSent(blob);}return true;}
const keepOrig=x=>!!x&&((x.type||'').indexOf('image/')!==0||x.size<=6000000);let sent=0;const addSent=x=>{if(x&&x.size)sent+=x.size;};
try{const sp0=document.getElementById('sp').files[0],lb0=document.getElementById('lab').files[0];if(sp0&&keepOrig(sp0)){fd.set('spec_orig',sp0,sp0.name||'spec');addSent(sp0);}if(lb0&&keepOrig(lb0)){fd.set('label_orig',lb0,lb0.name||'label');addSent(lb0);}}catch(x){}
const okL=await shrink(document.getElementById('lab'),'label',2000),okS=await shrink(document.getElementById('sp'),'spec',2000);
if(!okL||!okS){document.getElementById('b').disabled=false;s.textContent='';return;}
for(const [ci,nm] of [['spc','spec'],['lbc','label']]){const c=document.getElementById(ci);if(c&&c.files&&c.files[0]){try{if(keepOrig(c.files[0])){fd.set(nm+'_orig',c.files[0],c.files[0].name||nm);addSent(c.files[0]);}}catch(x){}await shrink(c,nm,2000);}}
async function shrinkTo(file,nm){if(!file)return;try{let src=null;try{src=await createImageBitmap(file);}catch(x){}
if(!src)return;const k=Math.min(1,2000/Math.max(src.width,src.height));const c=document.createElement('canvas');c.width=Math.round(src.width*k);c.height=Math.round(src.height*k);const g=c.getContext('2d');g.fillStyle='#fff';g.fillRect(0,0,c.width,c.height);g.drawImage(src,0,0,c.width,c.height);
const enc=q=>new Promise(r=>c.toBlob(r,'image/jpeg',q));let blob=await enc(0.95);if(blob&&blob.size>2600000)blob=await enc(0.85);if(blob&&blob.size>2600000)blob=await enc(0.7);if(blob){fd.append(nm,blob,nm+'.jpg');addSent(blob);}}catch(x){}}
try{fd.delete('label_extra');const le=document.getElementById('lbe');if(le&&le.files&&le.files.length){for(const f2 of Array.from(le.files).slice(0,4)){await shrinkTo(f2,'label_extra');}}}catch(x){}
const spf=fd.get('spec');if(spf&&spf.size&&(spf.type||'').startsWith('image/')){try{fd.set('spec_rows',JSON.stringify(await specPre(spf,s)));}catch(x){alert(x.message);location.reload();return;}}
if(sent>4200000){alert({{T('toobig')|tojson}});document.getElementById('b').disabled=false;s.textContent='';return;}
const r=await fetch('/check',{method:'POST',body:fd});if(r.status==413){alert({{T('toobig')|tojson}});document.getElementById('b').disabled=false;s.textContent='';return;}const t=await r.text();document.open();document.write(t);document.close();});
</script></div></div>"""
_HL_SPLIT=_re.compile(r"[^\s()\[\]{}«»<>\"'.,،;؛:!?؟\-–—_/\\|•*+=~^%$#@&…\u200b-\u200f\u061c\u202a-\u202e\u2066-\u2069\ufeff\u0640]+")
_HL_INV=_re.compile(r"[\u200b-\u200f\u061c\u202a-\u202e\u2066-\u2069\ufeff\u0640]")
_HL_GAP=_re.compile(r"^[\s\-–—_]*$")
def _hl(text,words,cls):
    """The same cell text, with the words that differ wrapped in a colour. Only the display changes: the words
    come from the word-by-word comparison the note reports, and are found here by the same rules (invisible
    marks dropped, E-numbers kept whole)."""
    if not text: return ""
    from checker import _wnorm
    ws=set(_wnorm(w) for w in (words or ()))
    if not ws: return html.escape(text)
    clean=[]; idx=[]
    for i,ch in enumerate(text):
        if _HL_INV.match(ch): continue
        clean.append(ch); idx.append(i)
    clean="".join(clean)
    toks=[(m.start(),m.end()) for m in _HL_SPLIT.finditer(clean)]
    spans=[]; i=0
    while i<len(toks):
        hit=None
        for n in (3,2,1):
            if i+n>len(toks): continue
            s0,e0=toks[i][0],toks[i+n-1][1]
            if n>1 and not _HL_GAP.match(clean[toks[i+n-2][1]:toks[i+n-1][0]]): continue
            if _wnorm(clean[s0:e0].replace(" ","")) in ws:
                hit=(s0,e0,n); break
        if hit:
            spans.append((hit[0],hit[1])); i+=hit[2]
        else:
            i+=1
    if not spans: return html.escape(text)
    out=[]; last=0
    for s0,e0 in spans:
        a,b=idx[s0],idx[e0-1]+1
        if a<last: continue
        out.append(html.escape(text[last:a]))
        out.append('<span class="%s">%s</span>'%(cls,html.escape(text[a:b])))
        last=b
    out.append(html.escape(text[last:]))
    return "".join(out)
def _hl_chars(text,spans,cls):
    """Wrap exact character spans in the report text. The differing characters themselves are marked, so a
    comma, an accent or one letter is visible in the line, not only named in a note."""
    if not spans: return html.escape(text)
    out=[]; last=0
    for a,b in sorted(spans):
        a=max(a,last); b=min(b,len(text))
        if b==a:
            out.append(html.escape(text[last:a]))
            out.append('<span class="dgap"></span>')
            last=a; continue
        if b<a: continue
        out.append(html.escape(text[last:a]))
        out.append('<span class="%s">%s</span>'%(cls,html.escape(text[a:b])))
        last=b
    out.append(html.escape(text[last:]))
    return "".join(out)

_AR_FOLD_CH={"\u0623":"\u0627","\u0625":"\u0627","\u0622":"\u0627","\u0671":"\u0627","\u0629":"\u0647",
             "\u0649":"\u064a","\u06a9":"\u0643","\u06cc":"\u064a","\u0624":"\u0648","\u0626":"\u064a"}
_AR_DROP=_re.compile(r"[\u064b-\u0652\u0670\u0640\u200b-\u200f\u061c\u202a-\u202e\u2066-\u2069\ufeff]")
def _fold_display(s):
    """The same text with the Arabic spelling variants folded and the invisible marks dropped, with the map
    back to the characters as printed. Hamza, ta-marbuta, alef-maksura and a diacritic are the same letter in
    the same word, so they are never pointed at as a difference. Latin text is left exactly as printed."""
    out=[]; idx=[]
    for i,ch in enumerate(s or ""):
        if _AR_DROP.match(ch): continue
        out.append(_AR_FOLD_CH.get(ch,ch)); idx.append(i)
    return "".join(out),idx
def _map_spans(spans,idx,n):
    out=[]
    for i1,i2 in spans:
        s0=idx[i1] if i1<len(idx) else n
        e0=(idx[i2-1]+1) if (i2>i1 and i2-1<len(idx)) else s0
        out.append((s0,e0))
    return out

def _diff_spans(a,b):
    """The character spans that differ between the reference line and the label line, on each side, so the
    report can point at the exact characters instead of describing them in a note."""
    import difflib
    sm=difflib.SequenceMatcher(None,a,b,autojunk=False)
    sa=[]; sb=[]
    for tag,i1,i2,j1,j2 in sm.get_opcodes():
        if tag=="equal": continue
        if i2>i1: sa.append((i1,i2))
        elif tag=="insert": sa.append((i1,i1))      # the label prints something the reference does not
        if j2>j1: sb.append((j1,j2))
        elif tag=="delete": sb.append((j1,j1))      # the reference has a character the label does not
    return sa,sb


def _mark_rows(rows):
    """Every row that came out different carries the differing characters themselves, both sides, so the
    difference is visible in the text and not only in a note. A missing or added stretch is marked the same
    way: what one side has and the other does not."""
    for r in rows:
        if r.get("status")!="Different": continue
        if r.get("hlc_ref") or r.get("hlc_lab") or r.get("hl_ref") or r.get("hl_lab"): continue
        sv=str(r.get("spec") or ""); lv=str(r.get("label") or "")
        if not sv or not lv or lv in ("\u2014","-",""): continue
        try:
            fa,ia=_fold_display(sv); fb,ib=_fold_display(lv)
            a,b=_diff_spans(fa,fb)
            a=_map_spans(a,ia,len(sv)); b=_map_spans(b,ib,len(lv))
        except Exception:
            continue
        if a: r["hlc_ref"]=a
        if b: r["hlc_lab"]=b
    return rows

def tbl(rows,L="ar",crops=False):
    th=TX["th"][1 if L=="ar" else 0]
    o="<table><tr>"+"".join(f"<th>{h}</th>" for h in th)+"</tr>"
    for r in rows:
        ar="rtl" if r["lang"]=="ar" else "ltr"
        lab='<i style="color:#6a1b9a">'+html.escape(T("unclear",L))+"</i>" if r["status"]=="Unreadable" else html.escape(r["label"])
        if r.get("hlc_ref"): spc=_hl_chars(r["spec"],r.get("hlc_ref"),"dref")
        elif r.get("hl_ref"): spc=_hl(r["spec"],r.get("hl_ref"),"dref")
        else: spc=html.escape(r["spec"])
        if r["status"]=="Unreadable": lbc=lab
        elif r.get("hlc_lab"): lbc=_hl_chars(r["label"],r.get("hlc_lab"),"dlab")
        elif r.get("hl_lab"): lbc=_hl(r["label"],r.get("hl_lab"),"dlab")
        else: lbc=lab
        _ev=('<br><span class=evt>'+T("ev2" if r.get("ev")=="double" else "ev1",L)+'</span>') if r.get("ev") else ''
        _bar=COL.get(r["status"],"#607d8b")
        _bg={"Different":"background:#fdecea","Missing":"background:#fff4e5"}.get(r["status"],"")
        o+=f'<tr style="{_bg}"><td style="border-inline-start:6px solid {_bar}">{html.escape(tfield(r["field"],L))}</td><td class=lang>{_lg(r["lang"],L)}</td><td dir=auto>{spc}</td><td dir=auto>{lbc}</td><td><span class=pill style="background:{COL[r["status"]]}">{st_disp(r["status"],L)}</span>{_ev}</td><td class=note>{html.escape(tn(r["note"],L))}{"<br><b>"+T("sugg",L)+":</b> "+html.escape(tn(r["fix"],L)) if r["fix"] else ""}</td></tr>'+((f'<tr><td colspan=6 style="padding:0 8px 10px">{r.get("crop_html")}</td></tr>') if (crops and r.get("crop_html")) else '')
    o+="</table>"
    if any(r.get("hl_ref") or r.get("hl_lab") for r in rows):
        o+='<div class="hleg">'+("الأحمر: كلمات في المواصفة ما قرأهاش الملصق — مش دليل إنها ناقصة &nbsp;·&nbsp; الأزرق: كلمات قرأها الملصق ومش في المواصفة — مش دليل إنها زيادة &nbsp;·&nbsp; «مراجعة يدوية»: السطر محتاج عين بشرية، ومش حكم بفرق" if L=="ar" else "Red: reference words the label reading did not produce - not proof they are missing &nbsp;·&nbsp; Blue: words the label read that the reference does not contain - not proof they are extra &nbsp;·&nbsp; Manual review: the row needs a human check, it is not a difference verdict")+'</div>'
    return o
_LANGNAME_AR={"ar":"عربي","en":"إنجليزي","fr":"فرنساوي","de":"ألماني","es":"إسباني","it":"إيطالي","pt":"برتغالي","nl":"هولندي","tr":"تركي","ru":"روسي","pl":"بولندي"}
_LANGNAME_EN={"ar":"Arabic","en":"English","fr":"French","de":"German","es":"Spanish","it":"Italian","pt":"Portuguese","nl":"Dutch","tr":"Turkish","ru":"Russian","pl":"Polish"}
def _lname(code,L="ar"):
    names=_LANGNAME_AR if L=="ar" else _LANGNAME_EN
    return names.get((code or "").split("/")[0], (code or "").upper())
def _langs_of(vals):
    """The languages a column of a document actually prints, most common first. Never assumed: if the
    document holds French and English, this says French and English, whatever the column was called."""
    import langkit
    seen={}
    for v in vals:
        v=str(v or "").strip()
        if len(v)<2: continue
        for code in str(langkit.lang_of(v)).split("/"):
            code=code.strip()
            if code and code!="und": seen[code]=seen.get(code,0)+1
    return [c for c,_ in sorted(seen.items(), key=lambda kv:-kv[1])]

def sr_html(srows):
    L=lang(); th=list(TX["sr_h"][1 if L=="ar" else 0])
    # The two value columns are named by the languages the document itself carries, never by a fixed pair.
    _la=_langs_of([x.get("en") for x in srows]); _lb=_langs_of([x.get("ar") for x in srows])
    if _la: th[1]=" / ".join(_lname(c,L) for c in _la[:2])
    if _lb: th[2]=" / ".join(_lname(c,L) for c in _lb[:2])
    o="<table><tr>"+"".join(f"<th>{h}</th>" for h in th)+"</tr>"
    for x in srows:
        c=float(x.get("rawconf",x.get("conf")) or 0)
        tag=('<span class=gtag>'+T("sr_g",L)+"</span>") if c<0.6 else ""
        _rl=_langs_of([x.get("en"),x.get("ar")])
        if _rl: tag=('<span class=lang>'+ " / ".join(_lname(z,L) for z in _rl[:2]) +'</span> ')+tag
        o+='<tr><td>%s</td><td class=ltr>%s</td><td class=rtl>%s</td><td>%s</td></tr>'%(html.escape(tfield(x.get("field") or "",L)),html.escape(x.get("en") or ""),html.escape(x.get("ar") or ""),tag)
    return o+"</table>"
REP="""<!doctype html><html lang="{{L}}" dir="{{D}}"><meta charset=utf-8><meta name=viewport content="width=device-width"><style>{{css|safe}}</style><header class=noprint><a class="sw noprint" href="/lang?l={{OL}}">{{OLN}}</a><b>{{T("title")}}</b> <form method=post action=/export style="display:inline"><input type=hidden name=rows value="{{rj}}"><input type=hidden name=ui value="{{L}}"><button style="background:#2e7d32">{{T("export")}}</button></form>
<button style="background:#555" onclick="print()">{{T("print")}}</button> <a class=btn style="background:#555" href=/>{{T("new")}}</a></header><main>
<div class=top><div class=card><h3 style="margin:0 0 6px">{{T("p_read")}}</h3><small>{{T("uploaded")}}</small><br>{{img|safe}}</div><div style="flex:1;min-width:320px"><div class="card sum"><b>{{n_issue}} {{T("of")}} {{n}} {{T("need")}}</b> &nbsp;<small>{{T("reader")}}: {{reader}}</small><br><br>
{% for lab,col,c in cnt %}<span style="background:{{col}}">{{lab}}: {{c}}</span>{% endfor %}{{rules_note|safe}}{% if ev %}<div style="margin-top:9px;font-size:13px;font-weight:600;color:#333">{{ev}}</div>{% endif %}

{% if ul %}<div class=warn>{{ul}}</div>{% endif %}{% if us %}<div class=warn>{{us}}</div>{% endif %}{% if lr %}<div class=warn style="background:#b71c1c;color:#fff;font-weight:700">{{lr}}</div>{% endif %}{% if smn %}<div class=warn>{{smn}}</div>{% endif %}</div>
{{photo_note|safe}}{% if issues %}<h3>{{T("attn")}}</h3>{{tbl(issues,L,True)|safe}}{% endif %}{{fold_match|safe}}{{label_only_note|safe}}</div></div>{% if refs %}<div class=card style="margin-top:16px"><h3>{{T("lib_ref")}} {{pname}}</h3><div class=top>{% for u in refs %}<img src="{{u}}">{% endfor %}</div></div>{% endif %}{% if srows %}<div class=card style="margin-top:16px"><h3>{{T("p_ref")}}</h3><p class=note style="margin:0 0 6px">{{srt}}</p>{% if lr %}<div class=warn style="background:#b71c1c;color:#fff;font-weight:700">{{lr}}</div>{% endif %}<div class=top>{% if sdata %}<div><small>{{T("sr_img")}}</small><br><img src="{{sdata}}"></div>{% endif %}<div style="flex:1;min-width:320px">{{sr|safe}}</div></div></div>{% endif %}{% if mtext %}<div class=card style="margin-top:16px"><h3>{{T("man_ref_t")}}</h3><pre dir=auto style="white-space:pre-wrap;font-size:14px;line-height:1.7;background:#fafbfc;border:1px solid #eee;border-radius:6px;padding:10px">{{mtext}}</pre></div>{% endif %}{{ownnotes|safe}}{{langwarn|safe}}{{legend|safe}}{% if read_fail %}{{rfail|safe}}{% endif %}<script>(function(){const f=document.getElementById('cuf');if(!f)return;
f.addEventListener('submit',async e=>{e.preventDefault();const inp=document.getElementById('cuin'),btn=document.getElementById('cub');const file=inp&&inp.files&&inp.files[0];if(!file)return;btn.disabled=true;
const fd=new FormData(f);let sent=0;
try{let src=null;try{src=await createImageBitmap(file);}catch(x){}
if(!src){src=await new Promise(r=>{const u=URL.createObjectURL(file);const im=new Image();im.onload=()=>{URL.revokeObjectURL(u);r(im);};im.onerror=()=>{URL.revokeObjectURL(u);r(null);};im.src=u;});}
if(src){const w0=src.width||src.naturalWidth,h0=src.height||src.naturalHeight;const k=Math.min(1,2000/Math.max(w0,h0));const c=document.createElement('canvas');c.width=Math.round(w0*k);c.height=Math.round(h0*k);const g=c.getContext('2d');g.fillStyle='#fff';g.fillRect(0,0,c.width,c.height);g.drawImage(src,0,0,c.width,c.height);
const enc=q=>new Promise(r=>c.toBlob(r,'image/jpeg',q));let blob=await enc(0.95);if(blob&&blob.size>2600000)blob=await enc(0.85);if(blob&&blob.size>2600000)blob=await enc(0.7);
if(blob){fd.set('closeup',blob,'closeup.jpg');sent=blob.size;}}else{sent=file.size;}
}catch(x){sent=file.size;}
if(sent>4200000){alert({{T('toobig')|tojson}});btn.disabled=false;return;}
const r=await fetch('/check',{method:'POST',body:fd});
if(r.status==413){alert({{T('toobig')|tojson}});btn.disabled=false;return;}
const t=await r.text();document.open();document.write(t);document.close();});})();</script></main>"""
@app.route("/")
def home():
    import storage
    try:
        idx=storage.load_index(); ps=sorted(idx["products"],key=lambda p:p["name"].lower()); names=depts_of(idx)
        groups=[{"name":n,"items":[p for p in ps if p.get("dept")==n]} for n in names]; groups=[g for g in groups if g["items"]]
        un=[p for p in ps if not p.get("dept")]
        if un: groups.append({"name":"","items":un})
    except Exception: groups=[]
    gj=json.dumps([{"name":g["name"],"items":[{"id":p["id"],"name":p["name"],"code":p.get("code",""),"spec":bool(p.get("spec"))} for p in g["items"]]} for g in groups]).replace("</","<\\/")
    _L0=lang()
    _nokey="" if hosted.provider() else ('<div class=card style="margin-bottom:14px;border:2px solid #b71c1c"><h3 style="color:#b71c1c;margin:0 0 6px">'+T("nokey_t",_L0)+'</h3><p style="margin:0">'+T("nokey_p",_L0)+'</p></div>')
    return render_template_string(HOME,groups=groups,gj=gj,sb=sidebar_html("quick"),nokey=_nokey,qst=TX["qc_st"][1 if lang()=="ar" else 0],reader=_reader_line((T("hosted")+" ("+hosted.provider()+")") if hosted.provider() else T("notcfg")),**ctx())
def sdata_for(paths,srows):
    return ("data:"+(_mt.guess_type(paths["spec"])[0] or "image/jpeg")+";base64,"+base64.b64encode(open(paths["spec"],"rb").read()).decode()) if srows else ""
def _sha(p):
    import hashlib
    h=hashlib.sha256()
    with open(p,"rb") as f:
        for b in iter(lambda: f.read(1<<20), b""): h.update(b)
    return h.hexdigest()
def _img_size(path):
    try:
        from PIL import Image
        im=Image.open(path); return im.size
    except Exception: return (0,0)
def _ceiling(path):
    """How much text this picture can honestly carry. A 1208 px wide screenshot of a six-column Arabic table cannot hold its cells, so every line read from it is a guess no matter what the model claims."""
    w,h=_img_size(path); m=max(w,h)
    if not w: return 1.0,w,h
    if m>=2000: c=1.0
    elif m>=1600: c=0.9
    elif m>=1300: c=0.8
    elif m>=1000: c=0.72
    elif m>=700: c=0.6
    else: c=0.45
    return c,w,h
SMALL_PX=int(os.environ.get("SMALL_PX","1000") or "1000")   # a label picture narrower than this is read, then asked for again only if the read is empty
REJ_MIN_PX=int(os.environ.get("REJ_MIN_PX","200") or "200")     # long side: only a thumbnail this small is refused before the read; anything bigger is read and judged on what comes back
REJ_MIN_EDGE=float(os.environ.get("REJ_MIN_EDGE","400") or "400")  # edge-strength variance: under this there is no text at all
def _clarity(path):
    """Is this picture clear enough to read at all? Called on upload, before anything is compared.
    Returns (reason key, width, height); an empty key means it passes."""
    path=_upright(path)
    w,h=_img_size(path)
    if not w: return "",0,0
    m=max(w,h)
    if m<REJ_MIN_PX: return "rej_small",w,h
    try:
        from PIL import Image, ImageFilter, ImageStat
        im=Image.open(path).convert("L"); k=1000.0/m
        if k<1: im=im.resize((max(1,int(w*k)),max(1,int(h*k))),Image.LANCZOS)
        v=ImageStat.Stat(im.filter(ImageFilter.FIND_EDGES)).var[0]
    except Exception: v=None
    if v is not None and v<REJ_MIN_EDGE: return "rej_blur",w,h
    return "",w,h
def _rej(key,slot,w):
    """The one short line shown when an upload is refused, naming the picture and what is wrong with it."""
    L=lang()
    return T("rej_h",L),T(key,L).replace("{slot}",T("slot_"+slot,L)).replace("{w}",str(w))
def _upright(path):
    """A phone photo carries the camera rotation in EXIF. Turn the pixels the right way up before anything reads them."""
    try:
        from PIL import Image, ImageOps
        im=Image.open(path)
        try: o=int((im.getexif() or {}).get(274) or 1)
        except Exception: o=1
        if o in (1,): return path
        out=os.path.splitext(path)[0]+"_up.png"
        ImageOps.exif_transpose(im).convert("RGB").save(out)
        return out
    except Exception:
        return path
_T={}
def _tick(name,t0):
    """Record how long one stage took, in memory only."""
    try: _T[name]=round(time.time()-t0,2)
    except Exception: pass

def _finish_cond(im,base):
    """The rest of the conditioning, shared by a fresh scan and a stored angle."""
    from PIL import Image, ImageOps, ImageFilter, ImageChops
    bg=im.filter(ImageFilter.GaussianBlur(radius=max(8,min(im.size)//24)))
    flat=ImageChops.subtract(im,bg,scale=1.0,offset=128)
    flat=ImageOps.autocontrast(flat,cutoff=1)
    sh=flat.filter(ImageFilter.UnsharpMask(radius=1.6,percent=150,threshold=3))
    p=base+"_cond.jpg"; sh.save(p,quality=92); return p

def _cond(path):
    """The conditioning stage: find the text block, straighten it, pull the faded print out of the paper,
    sharpen for small type and enlarge it. A phone photo of a carton is taken at an angle, lit badly and
    often a quarter of the frame; this hands the reader the print rather than the room around it."""
    from PIL import Image, ImageOps, ImageFilter
    up=_upright(path); base=os.path.splitext(path)[0]
    try:
        im=Image.open(up).convert("L")
        w,h=im.size
        # 1. auto-crop to the text block: drop the empty margins around the print
        inv=ImageOps.invert(im)
        ink=inv.point(lambda v: 255 if v>40 else 0)
        bb=ink.getbbox()
        if bb:
            bw,bh=bb[2]-bb[0],bb[3]-bb[1]
            if bw>w*0.25 and bh>h*0.15:
                pad=int(max(bw,bh)*0.02)
                im=im.crop((max(0,bb[0]-pad),max(0,bb[1]-pad),min(w,bb[2]+pad),min(h,bb[3]+pad)))
        # 2. deskew: the roll that makes the rows of print line up, with a confidence so a level photo is left alone
        small=im.copy(); small.thumbnail((320,320),Image.LANCZOS)   # the angle is a coarse estimate: 320px is plenty
        # and the scan costs a Python pixel loop per angle, so it runs once per photo, not once per check
        mask=small.point(lambda v: 255 if v<140 else 0)
        mw,mh=mask.size
        mask=mask.crop((int(mw*0.02),int(mh*0.02),int(mw*0.98),int(mh*0.98)))
        def _rowvar(img):
            w2,h2=img.size; p=img.load(); prof=[0]*h2
            for y in range(h2):
                s=0
                for x in range(0,w2,2): s+=p[x,y]
                prof[y]=s
            m2=sum(prof)/h2
            return sum((v-m2)**2 for v in prof)
        def _scan(lo,hi,step):
            out=[]; a=lo
            while a<=hi+1e-9:
                out.append((_rowvar(mask.rotate(a,resample=Image.BILINEAR,expand=False,fillcolor=0)),round(a,2)))
                a+=step
            out.sort(reverse=True)
            return out
        _cache_key="angle/%s.json"%_sha(path)
        try:
            import storage as _st
            _raw=_st.get(_cache_key)
            if _raw:
                _d=json.loads(_raw.decode("utf-8"))
                _ang=float(_d.get("angle") or 0.0)
                if abs(_ang)>=0.5:
                    im=im.rotate(_ang,resample=Image.BICUBIC,expand=True,fillcolor=255)
                return ("conditioned",_finish_cond(im,base),_ang,float(_d.get("conf") or 0.0))
        except Exception:
            pass
        coarse=_scan(-6.0,6.0,1.0)
        bang=coarse[0][1]
        fine=_scan(max(-6.0,bang-1.0),min(6.0,bang+1.0),0.25)
        best,bang=fine[0]
        med=sorted(s for s,_ in coarse)[len(coarse)//2]
        conf=(best-med)/med if med else 0.0
        deskew=bang if (abs(bang)>=0.5 and conf>=0.5) else 0.0
        if abs(deskew)>=0.5:
            im=im.rotate(deskew,resample=Image.BICUBIC,expand=True,fillcolor=255)
        try:
            import storage as _st
            _st.put("angle/%s.json"%_sha(path), json.dumps({"angle":deskew,"conf":round(conf,2)}).encode("utf-8"), "application/json")
        except Exception:
            pass
        # 3. local contrast (CLAHE in spirit): divide out the lighting, then stretch
        bg=im.filter(ImageFilter.GaussianBlur(radius=max(8,min(im.size)//24)))
        from PIL import ImageChops
        flat=ImageChops.subtract(im,bg,scale=1.0,offset=128)   # local mean to mid-grey: the lighting drops out, the print stays
        flat=ImageOps.autocontrast(flat,cutoff=1)
        # 4. sharpen for small type without eating the diacritics. No upscale: measured on his carton, enlarging
        #    the photo to 2400px made the reader lose the ingredients line altogether.
        sh=flat.filter(ImageFilter.UnsharpMask(radius=1.6,percent=150,threshold=3))
        p=base+"_cond.jpg"; sh.save(p,quality=92)
        return ("conditioned",p,deskew,round(conf,2))
    except Exception:
        return None

def _prep(path, route_indices=None):
    """The label as the reader should see it: upright first, then cleaned copies that fight what a phone does to print.
    Returns [(name, path)] in the order they are tried. Route positions: 0 gray+upscale+denoise, 1 as-is,
    2 moire-kill, 3 ink-only, 4 conditioned copy. route_indices builds only those positions (None builds all),
    so a check that reads one route does not pay for, or leave behind, the files of the others."""
    from PIL import Image, ImageOps, ImageFilter
    want=None if route_indices is None else set(route_indices)
    def need(i): return want is None or i in want
    up=_upright(path); base=os.path.splitext(path)[0]
    out={}
    if need(1): out[1]=("as-is",up)
    if need(0) or need(2) or need(3):
        try:
            im=Image.open(up).convert("L")
            w,h=im.size; m=max(w,h) or 1
            k=max(1.0,float(UPSCALE_TO)/m)
            if k>1: im=im.resize((int(w*k),int(h*k)),Image.LANCZOS)
            im=ImageOps.autocontrast(im,cutoff=2)
            if need(0):
                g=im.filter(ImageFilter.MedianFilter(3)).filter(ImageFilter.UnsharpMask(radius=2,percent=170,threshold=2))
                p1=base+"_r1.jpg"; g.save(p1,quality=90); out[0]=("gray+upscale+denoise",p1)
            if need(2) or need(3):
                h2=im.filter(ImageFilter.MedianFilter(5)).filter(ImageFilter.UnsharpMask(radius=3,percent=200,threshold=1))
                if need(2):
                    p2=base+"_r2.jpg"; h2.save(p2,quality=90); out[2]=("moire-kill",p2)
                if need(3):
                    hist=im.histogram(); tot=sum(hist) or 1
                    mean=sum(i*c for i,c in enumerate(hist))/tot
                    b=h2.point(lambda v: 255 if v>mean*0.92 else 0)
                    p3=base+"_r3.jpg"; b.save(p3,quality=90); out[3]=("ink-only",p3)
        except Exception: pass
    if need(4):
        c=_cond(path)
        if c: out[4]=(c[0],c[1])   # the conditioned copy is a second opinion, never the first read
    return [out[i] for i in sorted(out)]
def _read_score(lab):
    f=(lab or {}).get("fields") or {}
    nf=sum(1 for k in f if any((f[k].get(l) or (None,0))[0] for l in ("en","ar")))
    ing=((lab or {}).get("ingredients") or {}).get("ar") or []
    nw=sum(len((x or "").split()) for x in ing)
    return nf*20+nw
READ_GOOD=int(os.environ.get("READ_GOOD","110") or "110")
def _read_once(path,spec,cache_bust=""):
    """Read the label through more than one cleaned copy and keep the reading that recovers the most."""
    _tp=time.time()
    want=request.args.get("route") or request.form.get("route")
    if want in (None,""):
        routes=_prep(path,[0]) or _prep(path,[1])      # one whole-photo read per check; the photo as it is if the cleaned copy fails
    else:
        try: routes=_prep(path,[int(want)])
        except Exception: routes=[]
        if not routes: routes=_prep(path)             # an unusable route number reads every route, as before
    _tick("prep",_tp)
    t0=time.time()
    best=None; best_score=-1; best_name=""; last=None
    for name,rp in routes:
        if best is not None and time.time()-t0>18: break
        try: lab=_cached_read(rp,spec,cache_bust=(str(cache_bust)+":"+name if cache_bust else ""))
        except Exception as e:
            last=e; continue
        sc=_read_score(lab)
        if sc>best_score: best,best_score,best_name=lab,sc,name
        if sc>=READ_GOOD: break
    if best is None:
        if last: raise last
        raise RuntimeError(T("lab_empty"))
    best["reader"]=(best.get("reader") or "")+" · "+(T("route_used")%best_name if "%s" in T("route_used") else best_name)
    best["route"]=best_name
    return best
UPSCALE_TO=int(os.environ.get("UPSCALE_TO","2400") or "2400")   # what the reader is shown: a phone photo is enlarged before it is read
TILE_MIN=int(os.environ.get("TILE_MIN","1600") or "1600")        # below this the photo is read whole AND in enlarged bands
BAND_GAP=float(os.environ.get("BAND_GAP","1") or "1")
BAND_CAP=float(os.environ.get("BAND_CAP","42") or "42")
TAIL_SPANS=[(0.44,0.72),(0.54,0.84)]
CARD_SPANS=[(0.22,0.66),(0.48,1.0)]   # a card photo read whole loses the small print: two big overlapping bands keep it
BAND_TRIGGER_WORDS=int(os.environ.get("BAND_TRIGGER_WORDS","40") or "40")

BOT_SPAN=(0.58,1.0)   # the address / manufacturer block printed at the foot of a card
def _bot_strip(path,level=1):
    """The whole foot of the card on its own, enlarged, across the full width of the photo with its white
    margins: every column and the address line above them stay inside the frame. level 2 is a different
    enhancement, for a line the first one still cannot show."""
    from PIL import Image, ImageOps, ImageFilter
    up=_upright(path); base=os.path.splitext(path)[0]
    try:
        im=Image.open(up).convert("L"); w,h=im.size
        c=im.crop((0,int(h*BOT_SPAN[0]),w,h))      # the whole width, white margin included: never cut a column
        if c.width<40 or c.height<30: return None
        k=max(1.0,2100.0/c.width)
        c=c.resize((int(c.width*k),int(c.height*k)),Image.LANCZOS)
        if level==1:
            c=ImageOps.autocontrast(c,cutoff=1).filter(ImageFilter.MedianFilter(3)).filter(ImageFilter.UnsharpMask(radius=3,percent=180,threshold=2))
        else:
            c=ImageOps.equalize(c).filter(ImageFilter.MedianFilter(5)).filter(ImageFilter.UnsharpMask(radius=4,percent=220,threshold=1))
        p="%s_bot%d.jpg"%(base,level); c.save(p,quality=92); return p
    except Exception: return None

def _num_digits(v):
    return _re.sub(r"\D","",str(v or ""))

def _numeric_fields(spec):
    """The fields whose reference value carries a number: a date, a weight, a registration number. These are
    the ones a reader can hand back straight from the spec it was shown, so they need a reading taken without
    the reference in front of it."""
    out=[]
    for f,en,ar in ((spec or {}).get("fields") or []):
        if _re.search(r"\d", str(en or "")+str(ar or "")): out.append(f)
    return out

def _numeric_witness(lab,spec):
    """A number that came back as the spec's own value is only a reading if something read the line without
    the reference in front of it. The foot strip already does that - its spec has the foot and the numeric
    values blanked - so no extra photo read is needed: what that strip produced is the witness.
    A number nobody read spec-free is not evidence, so it is dropped rather than compared."""
    nf=_numeric_fields(spec)
    if not nf or not (lab or {}).get("num_free_seen"): return lab
    free=(lab or {}).get("num_free") or {}
    fields=lab.setdefault("fields",{})
    specval=dict((f,(en or ar or "")) for f,en,ar in ((spec or {}).get("fields") or []))
    for f in nf:
        cur=fields.get(f) or {}
        val=next(((cur[l][0],float(cur[l][1] or 0)) for l in ("en","ar") if (cur.get(l) or (None,0))[0]), ("",0.0))
        if not val[0] or _num_digits(val[0])!=_num_digits(specval.get(f)): continue   # differs from the spec: no echo to guard against
        w=free.get(f)
        if w and _num_digits(w)!=_num_digits(specval.get(f)):
            continue                                        # the strip read it differently: the merge already used that
        for l in ("en","ar"):
            if (cur.get(l) or (None,0))[0]:
                cur[l]=(cur[l][0],0.3)                      # the only reading of this number came from the spec
        fields[f]=cur
    return lab

def _strip_spec(spec):
    """The same fields, with the foot values blanked: the reader must read the print, not the sheet."""
    out={"fields":[(f,("" if _foot_field(f) else en),("" if _foot_field(f) else ar)) for f,en,ar in (spec.get("fields") or [])],
         "ingredients":spec.get("ingredients") or [],"no_weak_repair":True}
    return out

_FOOT_KW=("address","manufacturer","factory","maker","distributor","supplier","vendor","العنوان","عنوان","المصنع","مصنع")
def _foot_field(f):
    """A field the foot of the card carries: the address and maker lines."""
    k=(f or "").lower()
    return any(x in k for x in _FOOT_KW) or any(x in (f or "") for x in _FOOT_KW)

def _weak_fields(lab,spec,foot_only=None):
    """Fields the reading has not settled: nothing there, or a value it is not sure of."""
    n=0
    f=(lab or {}).get("fields") or {}
    for k,_en,_ar in (spec or {}).get("fields") or []:
        v=f.get(k) or {}
        try: best=max([float((v.get(l) or (None,0))[1] or 0) for l in ("en","ar")] or [0])
        except Exception: best=0.0
        if best<0.5:
            if foot_only is True and not _foot_field(k): continue
            if foot_only is False and _foot_field(k): continue
            n+=1
    return n

def _ings_of(lab,lang):
    v=((lab or {}).get("ingredients") or {}).get(lang) or []
    if isinstance(v,str): v=[v]
    return [str(x).strip() for x in v if str(x).strip()]

def _seam(base,extra):
    """Add only what the second read brings: find where its text starts inside the text already read,
    so the overlap is not counted twice, and never repeat a word back to back."""
    if not extra: return base
    kb=[_fkey(x) for x in base]; ke=[_fkey(x) for x in extra]; cut=0
    for n in range(min(6,len(ke)),1,-1):
        for i in range(len(kb)-n,-1,-1):
            if kb[i:i+n]==ke[:n]: cut=n; break
        if cut: break
    add=extra[cut:] if cut else [x for x in extra if _fkey(x) not in kb]
    out=list(base)
    for x in add:
        if out and _fkey(out[-1])==_fkey(x): continue
        out.append(x)
    return out

def _missing_from_spec(lab,spec):
    """How many of the spec's own ingredient words this reading did not find. Zero means the label was
    read through, so there is nothing to re-read; a number means the reading came back short."""
    try:
        from checker import split_ing
    except Exception:
        return 0
    want=[]
    for x in (spec.get("ingredients") or []):
        for lang in ("ar","en"):
            if x.get(lang): want+=split_ing(x[lang])
    if not want: return 0
    have=set(_fkey(w) for w in _ings_of(lab,"ar")+_ings_of(lab,"en"))
    return sum(1 for w in want if _fkey(w) and _fkey(w) not in have)

def _band(path,a,b):
    """One horizontal slice of the photo, enlarged so the print is big: the pass that reads a tail the
    full-frame read dropped."""
    from PIL import Image, ImageOps, ImageFilter
    up=_upright(path); base=os.path.splitext(path)[0]
    try:
        im=Image.open(up).convert("L"); w,h=im.size
        c=im.crop((0,int(h*a),w,int(h*b)))
        if c.width<20 or c.height<20: return None
        k=max(1.0,2600.0/c.width)
        c=c.resize((int(c.width*k),int(c.height*k)),Image.LANCZOS)
        c=ImageOps.autocontrast(c,cutoff=2).filter(ImageFilter.UnsharpMask(radius=2,percent=150,threshold=3))
        p="%s_tail%d.jpg"%(base,int(a*100)); c.save(p,quality=90); return p
    except Exception: return None

def _same_text(a,b):
    """Do two readings say the same thing? Spelling and separator noise is fine, a different word is not."""
    ka=[_fkey(w) for w in str(a or "").split() if _fkey(w)]
    kb=[_fkey(w) for w in str(b or "").split() if _fkey(w)]
    if not ka or not kb: return True
    if "".join(ka)=="".join(kb): return True
    return len(set(ka)&set(kb))/float(max(len(set(ka)),len(set(kb))))>=0.5

def _dedupe_run(text,minwords=14):
    """The model sometimes transcribes the same block twice inside one line (once as printed, once
    normalised). Find the earliest place where the rest of the line is mostly words already said and cut
    there, so the block comes back once, in the label's own words."""
    w=str(text or "").split()
    if len(w)<2*minwords: return text
    keys=[_fkey(x) for x in w]
    for j in range(minwords,len(w)-minwords+1):
        if not keys[j]: continue
        if str(w[j-1])[-1:] not in "\u060c,.-)": continue      # only cut at a separator
        head=set(k for k in keys[:j] if k)
        tail=[k for k in keys[j:] if k]
        if not tail: break
        cov=sum(1 for k in tail if k in head)/float(len(tail))
        if cov>=0.55: return " ".join(w[:j]).rstrip(" \u060c,.-(")
    return text

def _dedupe_items(items):
    """One ingredient, once: the model sometimes transcribes the same block twice in one reply (once as printed,
    once normalised). An item whose words are almost all words already in hand adds nothing, so it is dropped."""
    out=[]; seen=set()
    for it in (items or []):
        ws=[_fkey(w) for w in str(it or "").split() if _fkey(w)]
        if not ws: continue
        new=[w for w in ws if w not in seen]
        if out and len(new)<=0.3*len(ws): continue
        out.append(_dedupe_run(it)); seen.update(ws)
    return out

def _balfree(items):
    """True when a read's brackets all close: no group was left open, so the reading did not stop inside one."""
    t=" ".join(x for x in (items or []) if x)
    return (t.count("(")+t.count("[")+t.count("{")==t.count(")")+t.count("]")+t.count("}"))
def _merge_lab(lab,lab2,spec,same_block=False,prefer_extra=False):
    """Fold a second reading into the first: its extra ingredient words go after the first read's, and a
    field only changes when the first read had nothing there."""
    out={"fields":dict((lab or {}).get("fields") or {}),
         "ingredients":{},
         "reader":(lab.get("reader") or "")}
    for lang in ("ar","en"):
        base=_dedupe_items(_ings_of(lab,lang)); extra=_dedupe_items(_ings_of(lab2,lang))
        bw=[_fkey(w) for x in base for w in (x or "").split() if _fkey(w)]
        ew=[_fkey(w) for x in extra for w in (x or "").split() if _fkey(w)]
        if base and extra and same_block:
            # two reads of the same block are never stitched together: the text shown is one reading, whole.
            # A read that stops inside a bracket group is a partial read and never beats a whole one; between
            # two whole ones the longer reading wins. The other reading still counts as a witness in compare().
            _ab,_bb=_balfree(base),_balfree(extra)
            if _ab!=_bb: out["ingredients"][lang]=base if _ab else extra
            else: out["ingredients"][lang]=base if len(bw)>=len(ew) else extra
            continue
        if base and extra:
            cov=len(set(bw)&set(ew))/max(1,len(set(bw)))
            if (cov>=0.35 if same_block else cov>=0.6) and len(ew)>=len(bw)*(0.7 if same_block else 0.8):
                # both read the same block: keep the whole-frame transcription, which is one pass over the
                # whole label, unless the band brings at least twice as much text
                out["ingredients"][lang]=extra if len(bw)<len(ew)*0.5 else base
                continue
        out["ingredients"][lang]=_seam(base,extra)
    for lang in ("ar","en"):
        try: out["ingredients"][lang]=_dedupe_items(out["ingredients"].get(lang))
        except Exception: pass
    for f,en,ar in spec["fields"]:
        cur=(out["fields"].get(f) or {})
        got=((lab2 or {}).get("fields") or {}).get(f) or {}
        if not any((cur.get(l) or (None,0))[0] for l in ("en","ar")):
            if any((got.get(l) or (None,0))[0] for l in ("en","ar")):
                out["fields"][f]=got
        elif any((got.get(l) or (None,0))[0] for l in ("en","ar")):
            # a band read that sees the line clearly beats a whole-frame read that only half saw it
            def _cf(v):
                try: return max(float((v.get(l) or (None,0))[1] or 0) for l in ("en","ar"))
                except Exception: return 0.0
            if _cf(got)>_cf(cur)+0.15: out["fields"][f]=got
        if prefer_extra and any((got.get(l) or (None,0))[0] for l in ("en","ar")):
            def _cf2(v):
                try: return max(float((v.get(l) or (None,0))[1] or 0) for l in ("en","ar"))
                except Exception: return 0.0
            if _cf2(got)>=0.6:
                out["fields"][f]=got     # the crop is the better witness only if the two reads agree:
                # fall through to the disagreement check below instead of skipping it
        # two reads of the same line that do not agree are not a reading: show it as unclear, never pick one
        try:
            fin=out["fields"].get(f) or {}
            if any((fin.get(l) or (None,0))[0] for l in ("en","ar")) and any((got.get(l) or (None,0))[0] for l in ("en","ar")):
                _a=" ".join(str((fin.get(l) or ("",))[0] or "") for l in ("en","ar"))
                _b=" ".join(str((got.get(l) or ("",))[0] or "") for l in ("en","ar"))
                if not _same_text(_a,_b):
                    # Two reads of the same line that do not agree are not a verdict, and they are not a
                    # failed read either: the line was read twice and the two readings differ. Keep the
                    # text, record the other reading, and let the row say exactly that. Calling a line
                    # the reader produced "unreadable" is what tells him to re-shoot a label it read.
                    # Keep the confidence cap as well: a line two reads disagree about can never come out
                    # of the comparison as a Match or a Different, because the cap sends it down the
                    # "not a reading" path. The row is then rewritten as Review with both readings, so it
                    # is shown as what it is instead of asking him to re-shoot a label that was read.
                    for l in ("en","ar"):
                        if (fin.get(l) or (None,0))[0]:
                            fin[l]=(fin[l][0],min(float(fin[l][1] or 0),0.35))
                    out.setdefault("disagree",{})[f]=_b
                    out["fields"][f]=fin
        except Exception: pass
    return out

CU_SALT="closeup-v1"

def _cu_spec(spec):
    """The spec as plain JSON, so it can ride in the page and come back unchanged."""
    return {"fields":[list(x) for x in ((spec or {}).get("fields") or [])],
            "ingredients":[{"en":(x or {}).get("en") or "","ar":(x or {}).get("ar") or ""} for x in ((spec or {}).get("ingredients") or [])]}

def _cu_token(spec,lab,names):
    try:
        return ser.dumps({"s":_cu_spec(spec),"l":lab,"n":names or {}},salt=CU_SALT)
    except Exception:
        return ""

def _cu_pre(st):
    """Turn a close-up page state back into what run_report needs: spec with its tuples, the reading, the names."""
    spec=dict((st or {}).get("s") or {})
    spec["fields"]=[tuple(x) for x in (spec.get("fields") or [])]
    spec.pop("unclear_fields",None); spec.pop("unclear_vals",None)
    return {"spec":spec,"lab":(st or {}).get("l") or {},"nm":(st or {}).get("n") or {},"img":(st or {}).get("img") or ""}

def _read_stops_midline(lab):
    """True only when the label's own ingredient line visibly stops part-way: it ends on a dangling connector
    or a one-letter stub, or it ends still inside an open bracket. A line that ends on a closing bracket or a
    finished word was read to its end, so it is never offered for a close-up, however many of the sheet's
    words it does not contain. A stray bracket in the middle does not make the line truncated."""
    txt=" ".join(_ings_of(lab,"ar")+_ings_of(lab,"en")).strip()
    if not txt: return False
    ch=txt[-1]
    if ch in ")].!\u061f": return False                      # the line closed off
    if ch in "(-,\u060c:\u061b\u0648": return True          # it stops on a bracket, a dash or a conjunction
    depth=0
    for c in txt:
        if c in "([{": depth+=1
        elif c in ")]}": depth=max(0,depth-1)
    if depth>0: return True                                   # it stops inside a bracket
    tail=[t for t in _re.split(r"[\s\u060c,;.]+", txt) if t]
    if tail and len(tail[-1].strip(") ]}"))<=1: return True
    return False

def _read_panel(lab,L):
    """The checker's own reading of the ingredients line, shown in place of any request for another photo.
    When the line was read to its end there is nothing left to photograph: he sees the text instead."""
    got=_ings_of(lab,"ar") or _ings_of(lab,"en")
    txt=" ".join(x for x in got if x).strip()
    if not txt: return ""
    ar=(L!="en")
    h='<div class=card style="margin-top:16px;border:2px solid #2e7d32">'
    h+='<h3 style="color:#2e7d32">'+("قرأت سطر المكونات كاملًا" if ar else "The ingredients line was read in full")+'</h3>'
    h+='<p class=note style="margin:0 0 8px">'+("هذا نص الملصق كما قرأه الفاحص، من أوله إلى آخره. لا حاجة لصورة أخرى لهذا السطر." if ar else "This is the label line exactly as the checker read it, start to end. No further photo is needed for this line.")+'</p>'
    h+='<p style="direction:rtl;text-align:start;background:#f6fbf6;border-radius:8px;padding:10px">'+html.escape(txt)+'</p></div>'
    return h

def _cu_card(spec,lab,names,L):
    """One optional extra photo of just the tail, offered only when the ingredients line still came back short.
    The result above it stands whether he takes it or not, so it can never block or fail the check."""
    if not _read_stops_midline(lab): return ""     # a line read to its end is never asked for again
    tok=_cu_token(spec,lab,names)
    if not tok or len(tok)>200000: return ""
    ar=(L!="en")
    h='<div class=card style="margin-top:16px;border:2px solid #1a3a5c">'
    h+='<h3>'+("\u0622\u062e\u0631 \u062c\u0632\u0621 \u0645\u0646 \u0633\u0637\u0631 \u0627\u0644\u0645\u0643\u0648\u0646\u0627\u062a \u0644\u0633\u0647 \u0646\u0627\u0642\u0635" if ar else "The end of the ingredients line is still short")+'</h3>'
    h+='<p>'+("\u0644\u0648 \u062a\u062d\u0628\u060c \u0635\u0648\u0651\u0631 \u0622\u062e\u0631 \u062c\u0632\u0621 \u0645\u0646 \u0633\u0637\u0631 \u0627\u0644\u0645\u0643\u0648\u0646\u0627\u062a \u0644\u0648\u062d\u062f\u0647 \u0648\u0639\u0646 \u0642\u0631\u0628: \u0642\u0631\u0651\u0628 \u0627\u0644\u0643\u0627\u0645\u064a\u0631\u0627 \u0639\u0644\u0649 \u0622\u062e\u0631 \u0633\u0637\u0631\u064a\u0646 \u0648\u062e\u0644\u0651\u064a\u0647\u0645 \u064a\u0645\u0644\u0648\u0627 \u0627\u0644\u0635\u0648\u0631\u0629\u060c \u0645\u0646 \u063a\u064a\u0631 \u0641\u0644\u0627\u0634." if ar else
                "If you like, photograph just the end of the ingredients line up close: fill the frame with the last two lines, no flash.")+'</p>'
    h+='<form method=post action="/check" enctype="multipart/form-data" id=cuf>'
    h+='<input type=hidden name=cu_state value="'+html.escape(tok)+'">'
    h+='<label>'+("\u0635\u0648\u0631\u0629 \u0627\u0644\u0642\u0631\u064a\u0628" if ar else "Close-up photo")+'</label>'
    h+='<input type=file name=closeup id=cuin accept="image/*" capture="environment" required>'
    h+='<div style="margin-top:10px"><button type=submit id=cub>'+("\u0627\u0642\u0631\u0623 \u0635\u0648\u0631\u0629 \u0627\u0644\u0642\u0631\u064a\u0628" if ar else "Read the close-up")+'</button></div>'
    h+='<p class=note style="margin-top:8px">'+("\u062e\u0637\u0648\u0629 \u0627\u062e\u062a\u064a\u0627\u0631\u064a\u0629: \u0627\u0644\u0646\u062a\u064a\u062c\u0629 \u0627\u0644\u0644\u064a \u0641\u0648\u0642 \u0643\u0627\u0645\u0644\u0629 \u0645\u0646 \u063a\u064a\u0631\u0647\u0627." if ar else "Optional: the result above is complete without it.")+'</p>'
    h+='</form></div>'
    return h


def _prep_route(path,name):
    """The file for one named route from _prep, or None."""
    try:
        for n,p in _prep(path):
            if n==name: return p
    except Exception: pass
    return None

def _agree_merge(lab,lab2):
    """Two independent readings of the same photo must agree: a word is put forward only when both produced it.
    Words only one reading gave are refused - never guessed, never written into a difference list."""
    if not isinstance(lab2,dict) or not lab2:
        lab["second_read"]={"state":"absent"}; return lab
    import re as _re
    _wa=sum(len((x or "").split()) for l in ("ar","en") for x in ((lab.get("ingredients") or {}).get(l) or []))
    _wb=sum(len((x or "").split()) for l in ("ar","en") for x in ((lab2.get("ingredients") or {}).get(l) or []))
    _cov=(_wb/float(_wa)) if _wa else 0.0
    if not _wa or _wb<int(os.environ.get("AGREE_MIN_WORDS","8") or "8") or _cov<float(os.environ.get("AGREE_MIN_COV","0.6") or "0.6"):
        # too thin to be a second opinion: nothing is refused on it, and the line will be shown as not confirmed
        lab["second_read"]={"state":("empty" if not _wb else "thin"),"cov":round(_cov,3),"words":_wb,"of":_wa}
        return lab
    refused=[]
    for lang in ("ar","en"):
        a=(lab.get("ingredients") or {}).get(lang) or []
        b=(lab2.get("ingredients") or {}).get(lang) or []
        if not a or not b: continue
        def _norm(w):
            w=w.replace("\u0640","")
            for x,y in (("\u0623","\u0627"),("\u0625","\u0627"),("\u0622","\u0627"),("\u0649","\u064a"),("\u0629","\u0647"),("\u0624","\u0648"),("\u0626","\u064a")):
                w=w.replace(x,y)
            return _re.sub(r"[^\w\u0600-\u06FF]","",w).lower()
        bw=set()
        for it in b:
            for w in (it or "").split():
                k=_norm(w)
                if k: bw.add(k)
        kept=[]; lost=0
        for it in a:
            words=[w for w in (it or "").split() if w]
            keep=[w for w in words if _norm(w) and _norm(w) in bw]
            for w in words:
                k=_norm(w)
                if k and k not in bw:
                    lost+=1
                    if w not in refused: refused.append(w)
            if keep: kept.append(" ".join(keep))
        if lost:
            lab.setdefault("ingredients",{})[lang]=kept
    if refused: lab["refused_words"]=refused
    lab["second_read"]={"state":"ok","cov":round(_cov,3),"words":_wb,"of":_wa,"refused":len(refused)}
    return lab


def _persp(path):
    """The label block squared up: the four corners of the print are found and warped into a rectangle, so a
    carton photographed receding is read as if it were shot straight on. A view for the eye, never a vote."""
    from PIL import Image
    import math
    try:
        up=_upright(path); im=Image.open(up).convert("L")
        w,h=im.size
        mask=im.point(lambda v: 255 if v<150 else 0); px=mask.load()
        pts=[(x,y) for y in range(0,h,3) for x in range(0,w,3) if px[x,y]]
        if len(pts)<500: return None
        ex=lambda f: max(pts,key=f)
        tl=ex(lambda p:-(p[0]+p[1])); br=ex(lambda p:p[0]+p[1]); tr=ex(lambda p:p[0]-p[1]); bl=ex(lambda p:p[1]-p[0])
        d=lambda a,b: math.hypot(a[0]-b[0],a[1]-b[1])
        W=int((d(tl,tr)+d(bl,br))/2); H=int((d(tl,bl)+d(tr,br))/2)
        if W<120 or H<80: return None
        out=im.transform((W,H),Image.QUAD,data=(tl[0],tl[1],bl[0],bl[1],br[0],br[1],tr[0],tr[1]),resample=Image.BICUBIC)
        p=os.path.splitext(path)[0]+"_warp.jpg"
        out.save(p,quality=92)
        return p
    except Exception:
        return None

def _crop_uri(im,w=560,quality=80):
    """A readable inline copy of one strip of the photo."""
    try:
        import io as _io
        from PIL import Image, ImageOps
        if im.size[0]>w:
            k=w/float(im.size[0]); im=im.resize((max(1,int(im.size[0]*k)),max(1,int(im.size[1]*k))),Image.LANCZOS)
        b=_io.BytesIO(); im.convert("RGB").save(b,"JPEG",quality=quality)
        return "data:image/jpeg;base64,"+base64.b64encode(b.getvalue()).decode()
    except Exception: return ""

def _line_strips(path,maxn=6):
    """The ingredients block split into its printed lines, each enlarged and cleaned, so a doubtful word can be
    looked at in the pixels instead of being taken on trust."""
    from PIL import Image, ImageOps, ImageFilter
    try:
        up=_upright(path); im=Image.open(up).convert("L")
        w,h=im.size
        reg=im.crop((0,int(h*0.15),w,int(h*0.44)))
        rw,rh=reg.size; px=reg.load()
        prof=[sum(1 for x in range(0,rw,2) if px[x,y]<150) for y in range(rh)]
        thr=max(3.0,0.22*max(prof or [0]))     # a gap between two printed lines is relative to the densest row
        bands=[]; start=None
        for y,v in enumerate(prof):
            if v>thr and start is None: start=y
            elif v<=thr and start is not None:
                if y-start>8: bands.append((start,y))
                start=None
        if start is not None and rh-start>8: bands.append((start,rh))
        if not bands: return []
        if bands and bands[0][0]<=6: bands=bands[1:]      # a line cut by the top of the block is not shown half
        out=[]
        for a,b in bands[:maxn]:
            c=reg.crop((0,max(0,a-9),rw,min(rh,b+9)))
            k=max(1.0, 1600.0/max(1,c.size[0]))
            c=c.resize((int(c.size[0]*k),int(c.size[1]*k)),Image.LANCZOS)
            c=ImageOps.autocontrast(c,cutoff=1).filter(ImageFilter.UnsharpMask(radius=1.4,percent=140,threshold=3))
            u=_crop_uri(c,1100)
            if u: out.append(u)
        return out
    except Exception:
        return []

def _crop_card(path,L="ar",warp=False,refused=None):
    """The pixels behind a row, under the row: the printed lines of the ingredients block, and on request the
    same block squared up, so he settles a doubtful word with his own eyes."""
    strips=_line_strips(path)
    wp=_persp(path) if warp else None
    if not strips and not wp: return ""
    ar=(L!="en")
    h='<div class=card style="margin-top:14px;border:2px solid #37474f">'
    h+='<h3 style="color:#263238;margin-top:0">'+("الصورة اللي الحكم ده جاي منها" if ar else "The pixels this verdict came from")+'</h3>'
    h+='<p class=note style="margin:0 0 10px">'+("سطور سطر المكونات من صورتك، مكبّرة ومن غير أي تعديل على الكلام. راجع الكلمة بنفسك قبل ما تعتمد النتيجة." if ar else "The ingredients lines from your photo, enlarged, with nothing added to the text. Check the word yourself before you act on the result.")+'</p>'
    if refused:
        h+='<div style="background:#fdecea;border:1px solid #f5c6c0;border-radius:8px;padding:10px;margin:0 0 14px;line-height:1.9;clear:both">'
        h+='<b>'+("الكلمات اللي مش هتتحسب (القراءتين مش متفقين عليها):" if ar else "Words not counted (the two readings did not agree):")+'</b> '
        h+='<span style="direction:rtl;unicode-bidi:plaintext">'+html.escape(" · ".join(refused))+'</span></div>'
    for u in strips:
        h+='<img src="'+u+'" style="display:block;width:100%;margin:6px 0;border:1px solid #cfd8dc;border-radius:6px">'
    if wp:
        h+='<details style="margin-top:8px"><summary style="cursor:pointer;font-weight:700">'+("شوف العلبة معدّلة بمستقيم (عشان الميل)" if ar else "See the label squared up (to take out the angle)")+'</summary>'
        h+='<img src="'+(_crop_uri(__import__("PIL.Image",fromlist=["Image"]).open(wp).convert("L"),620) or "")+'" style="display:block;max-width:100%;margin-top:8px;border:1px solid #cfd8dc;border-radius:6px"></details>'
    h+='</div>'
    return h

_NPOOL=None
def _echo_suspects(lab,spec):
    """The numeric fields whose reading is the spec's own value, digit for digit. That is the only shape an
    echo takes, so it is the only thing that pays for a second look."""
    specval=dict((f,(en or ar or "")) for f,en,ar in ((spec or {}).get("fields") or []))
    out=[]
    for f in _numeric_fields(spec):
        cur=((lab or {}).get("fields") or {}).get(f) or {}
        val=next((cur[l][0] for l in ("en","ar") if (cur.get(l) or (None,0))[0]), "")
        d=_num_digits(val); sv=_num_digits(specval.get(f))
        if d and sv and d==sv: out.append(f)
    return out

def _free_spec(spec,sus):
    """The whole sheet, with the numbers in question taken out of it: the field names still tell the reader
    which line to look for, and there is no reference value left for it to hand back."""
    S=set(sus)
    return {"fields":[(f,("" if f in S else en),("" if f in S else ar)) for f,en,ar in ((spec or {}).get("fields") or [])],
            "ingredients":(spec or {}).get("ingredients") or []}

def _apply_numfree(lab,spec,sus,free):
    """A number that matches the spec is a reading only when a pass without that number in front of the
    reader produced it. Anything the free pass produced is evidence; a number it did not produce is not
    proven, and is shown as unread rather than counted as a match."""
    specval=dict((f,(en or ar or "")) for f,en,ar in ((spec or {}).get("fields") or []))
    fields=lab.setdefault("fields",{})
    ff=(free or {}).get("fields") or {}
    proven=set(lab.get("numfree_ok") or ())
    for f in _numeric_fields(spec):
        cur=fields.get(f) or {}
        if f in proven: continue                       # a spec-free band read already produced this number
        val=next((cur[l][0] for l in ("en","ar") if (cur.get(l) or (None,0))[0]), "")
        if not val: continue
        if _num_digits(val)!=_num_digits(specval.get(f)): continue      # differs from the spec: no echo to guard against
        got=ff.get(f) or {}
        nv={}
        for l in ("en","ar"):
            if (got.get(l) or (None,0))[0]: nv[l]=(got[l][0],max(0.6,min(1.0,float(got[l][1] or 0))))
        if nv: fields[f]=nv                                              # read with no reference to copy: that is the reading
        else:
            for l in ("en","ar"):
                if (cur.get(l) or (None,0))[0]: cur[l]=(cur[l][0],0.3)   # nothing read it spec-free: not evidence
            fields[f]=cur
    lab["numbers_free"]=True
    return lab

def _retry_unread(path,spec,lab):
    """One pass over the lines the reading could not produce. The label is cut into two overlapping bands at
    full resolution and each band is read with only those lines asked for - and with their reference values
    taken out, so what comes back is a reading of the print and never the sheet copied back. A value is taken
    only when the two bands agree; anything still empty stays unread, with its reason."""
    try:
        f0=(lab or {}).get("fields") or {}
        # A line is worth the second look either because nothing came back for it, or because what came back
        # is the reference's own value - the one shape a copied answer takes.
        try: sus=set(_echo_suspects(lab,spec))
        except Exception: sus=set()
        miss=[f for f,_e,_a in (spec.get("fields") or [])
              if f in sus or not any(((f0.get(f) or {}).get(l) or (None,0))[0] for l in ("en","ar"))]
        if not miss: return lab
        # plain_photo asks for the field names only: no reference value goes into the prompt at all, so the
        # band read cannot hand the sheet back and has nothing to copy.
        sub={"fields":[(f,"","") for f,_e,_a in spec["fields"] if f in miss],"ingredients":[],"plain_photo":True}
        got={}
        for a,b in ((0.0,0.55),(0.45,1.0)):
            bp=_band(path,a,b)
            if not bp: continue
            try: lab2=_cached_read(bp,sub,cache_bust="unread_band2")
            except (hosted.RateWait,hosted.Busy): raise
            except Exception: continue
            for f in miss:
                v=(lab2.get("fields") or {}).get(f) or {}
                val=next(((v.get(l) or (None,0))[0] for l in ("en","ar") if (v.get(l) or (None,0))[0]), "")
                if val: got.setdefault(f,[]).append(val)
        fields=lab.setdefault("fields",{})
        ok=set(lab.get("numfree_ok") or ())
        for f,vals in got.items():
            if not vals: continue
            v=vals[0]
            cur=fields.get(f) or {}
            mainval=next(((cur.get(l) or (None,0))[0] for l in ("en","ar") if (cur.get(l) or (None,0))[0]), "")
            same=False
            try:
                if mainval and _num_digits(mainval) and _num_digits(mainval)==_num_digits(v): same=True
                elif mainval and _same_text(mainval,v): same=True
            except Exception: same=False
            if same:
                # The crop was read with no reference value in the prompt and it says what the whole-frame
                # read said: that number is on the print, so it is proven and the reading stands.
                ok.add(f); continue
            fields[f]={"en":(v,0.85),"ar":(v,0.85)}
            ok.add(f)                                     # read with no reference to copy: proven
        lab["numfree_ok"]=sorted(ok)
        lab["unread_retry"]=True
        return lab
    except (hosted.RateWait,hosted.Busy): raise
    except Exception: return lab


def _line_boxes(path):
    """Cut the label into its printed lines. A row-ink profile on the upright photo at 2x, with a valley
    split inside any block taller than 1.8x the median line height: two lines that touch are exactly how a
    reading loses the second one."""
    try:
        from PIL import Image, ImageOps, ImageStat
        up=_upright(path)
        im=Image.open(up).convert("RGB")
        if im.width<600: im=im.resize((im.width*2,im.height*2),Image.LANCZOS)
        g=ImageOps.autocontrast(im.convert("L"),cutoff=1)
        w,h=g.size
        rows=[255.0-ImageStat.Stat(g.crop((0,y,w,y+1))).mean[0] for y in range(h)]
        srt=sorted(rows); med=srt[len(srt)//2]; mx=max(rows)
        if mx<=med: return [],None
        thr=med+(mx-med)*0.22
        boxes=[];y=0
        while y<h:
            if rows[y]>thr:
                y0=y
                while y<h and rows[y]>thr*0.75: y+=1
                if y-y0>=6: boxes.append([y0,y])
            else: y+=1
        m=[]
        for b in boxes:
            if m and b[0]-m[-1][1]<=4: m[-1][1]=b[1]
            else: m.append(b)
        hs=sorted(b[1]-b[0] for b in m) or [1]
        med_h=hs[len(hs)//2] or 1
        def split(b):
            a,z=b
            if (z-a)<=1.8*med_h or (z-a)<12: return [b]
            seg=rows[a:z]; n=len(seg); p1=None
            for i in range(2,n-2):
                if seg[i]>=seg[i-1] and seg[i]>seg[i+1]: p1=i; break
            if p1 is None: return [b]
            for i in range(p1+2,n-2):
                if seg[i]<=seg[i-1] and seg[i]<=seg[i+1] and seg[i]<seg[p1]*0.97:
                    if i>=4 and (z-a-i)>=6: return split([a,a+i])+split([a+i,z])
                    break
            return [b]
        out=[]
        for b in m: out.extend(split(b))
        return [(a,z) for a,z in out if z-a>=6], im
    except Exception:
        return [],None

_CROP_ERR=[]
def _strip_crop(path,box,im,tag):
    """One printed line, cut out of the photo at full resolution, written where the reader can be shown it."""
    try:
        a,z=box
        c=im.crop((0,max(0,a-3),im.width,min(im.height,z+3)))
        try:
            from PIL import Image as _Im2
            w2,h2=c.size
            c=c.resize((max(1,w2*4),max(1,h2*4)),_Im2.LANCZOS)
            pad=_Im2.new("RGB",(c.width+60,c.height+40),(255,255,255)); pad.paste(c,(30,20)); c=pad
        except Exception: pass
        out=os.path.join(tempfile.gettempdir(),"strip_%s_%s.png"%(tag,hashlib.md5(open(path,"rb").read()).hexdigest()[:8]))
        c.save(out); return out
    except Exception as ex:
        _CROP_ERR.append(type(ex).__name__+": "+str(ex)[:100])
        return None

def _reading_is_merged(lab,spec):
    """The shape the reader returns when it hands back whole blocks instead of one field per line: almost no
    fields, and one of them carrying the whole card. An Azure reading is never that shape: it returns every
    printed line separately, so a low field count there means the label names its fields differently from the
    reference, not that the reading is unusable. Refusing it would throw away a reading that can be compared."""
    try:
        if str((lab or {}).get("reader") or "").startswith("Azure") and int((lab or {}).get("lines") or 0)>=8:
            return False
        n=len(spec.get("fields") or [])
        filled=[f for f,_e,_a in (spec.get("fields") or [])
                if any((((lab or {}).get("fields") or {}).get(f) or {}).get(l) or (None,0) for l in ("en","ar"))]
        longest=max([len(str(v)) for f in filled for l in ("en","ar")
                     for v in [((((lab or {}).get("fields") or {}).get(f) or {}).get(l) or ("",0))[0]]] or [0])
        return (n>=5 and len(filled)<=3) or longest>600
    except Exception:
        return False

def _strip_pass(path,spec,lab):
    """The repair pass. Only the lines the whole-photo read did not deliver are read, one printed line per
    request, cut out of the photo and enlarged. A line that still cannot be read keeps its reason; the rest of
    the comparison runs."""
    try:
        _fields=lab.setdefault("fields",{})
        _missing=[f for f,_e,_a in (spec.get("fields") or [])
                  if not any(((_fields.get(f) or {}).get(l) or (None,0))[0] for l in ("en","ar"))]
        if not _missing: return lab
        _ln=_lines_read(path,{"fields":[(f,"","") for f in _missing],"ingredients":[]})
        if _ln:
            _done=0
            for f,v in (_ln.get("fields") or {}).items():
                if f in _fields and any(((_fields[f].get(l) or (None,0))[0]) for l in ("en","ar")): continue
                _fields[f]=v; _done+=1
            lab["strip_pass"]=_done
            lab["strip_tried"]=_ln.get("lines_tried") or 0
            lab["strip_lines"]=_ln.get("lines") or 0
            for _e in (_ln.get("read_errors") or []): lab.setdefault("read_errors",[]).append(_e)
        return lab
    except (hosted.RateWait,hosted.Busy): raise
    except Exception as ex: return _note_error(lab,"strip",ex)
    try:
        boxes,im=_line_boxes(path)
        if len(boxes)<4 or im is None: return lab
        tag=str(abs(hash(tuple(boxes))))[:6]
        fields=lab.setdefault("fields",{})
        missing=[f for f,_e,_a in (spec.get("fields") or [])
                 if not any(((fields.get(f) or {}).get(l) or (None,0))[0] for l in ("en","ar"))]
        if not missing: return lab
        sub={"fields":[(f,"","") for f in missing],"ingredients":[],"plain_photo":True,"no_weak_repair":True}
        done=0; tried=0
        for i,b in enumerate(boxes):
            if not missing: break
            if tried>=8: break                     # a merged photo must not cost one call per printed line
            crop=_strip_crop(path,b,im,tag)
            if not crop: continue
            tried+=1
            try:
                l2=_cached_read(crop,dict(sub,fields=[(f,"","") for f in missing]),cache_bust="strip_v1_%d"%i)
            except (hosted.RateWait,hosted.Busy): raise
            except Exception: continue
            got=(l2.get("fields") or {})
            for f in list(missing):
                g=got.get(f) or {}
                val=next(((g.get(l) or (None,0))[0] for l in ("en","ar") if (g.get(l) or (None,0))[0]), "")
                if val:
                    fields[f]={"en":(val,0.85),"ar":(val,0.85)}
                    missing.remove(f); done+=1
        lab["strip_pass"]=done
        lab["strip_tried"]=tried
        lab["strip_lines"]=len(boxes)
        return lab
    except (hosted.RateWait,hosted.Busy): raise
    except Exception as ex: return _note_error(lab,"strip",ex)

def _lines_read(path,spec,max_lines=6):
    """The primary read for a photo label: every printed line is cut out of the photo and read on its own, one
    request per line, and the reading is assembled from those line reads. A line that cannot be read leaves its
    field empty with the reason on its own row; no whole-page read decides the comparison."""
    boxes,im=_line_boxes(path)
    if len(boxes)<4 or im is None:
        return {"fields":{},"ingredients":{"en":[],"ar":[]},"lines":len(boxes),
                "read_errors":["lines: the line detector found %d lines in this photo"%len(boxes)]}
    tag=str(abs(hash(tuple(boxes))))[:6]
    fields={}; ing={"en":[],"ar":[]}; errs=[]; tried=0; _empty=0
    names=[f for f,_,_ in (spec.get("fields") or [])]
    sub={"fields":[(f,"","") for f in names],"ingredients":[],"plain_photo":True,"no_weak_repair":True,"line_mode":True}
    for i,b in enumerate(boxes):
        if tried>=max_lines: break
        crop=_strip_crop(path,b,im,tag)
        if not crop:
            errs.append("line %d: the crop could not be written (%s)"%(i,(_CROP_ERR[-1] if _CROP_ERR else "no detail"))); continue
        tried+=1
        try:
            l2=_cached_read(crop,sub,cache_bust="line_v1_%d"%i)
        except (hosted.RateWait,hosted.Busy): raise
        except Exception as ex:
            errs.append("line %d: %s"%(i,(type(ex).__name__+": "+str(ex))[:100])); continue
        _got=0
        for f,v in (l2.get("fields") or {}).items():
            if f in fields: continue
            val=next(((v.get(l) or (None,0))[0] for l in ("en","ar") if (v.get(l) or (None,0))[0]), "")
            if val: fields[f]={"en":(val,0.85),"ar":(val,0.85)}; _got+=1
        if _got: _empty=0
        if not _got:
            _empty+=1
            if _empty>=3:
                errs.append("stopped after %d lines in a row came back empty: the reader is not answering"%_empty)
                break
            _h=b[1]-b[0]
            _why=("too small to read" if _h<10 else ("cut off at the edge of the photo" if (b[0]<=2 or b[1]>=im.height-2) else "blurred or faint: the reader returned nothing for this line"))
            errs.append("line %d (%d px tall): %s"%(i,_h,_why))
        for l in ("en","ar"):
            for x in ((l2.get("ingredients") or {}).get(l) or []):
                if x and x not in ing[l]: ing[l].append(x)
    out={"fields":fields,"ingredients":ing,"reader":"line by line","lines":len(boxes),"lines_tried":tried}
    if errs: out["read_errors"]=errs[:4]
    return out

def _lines_cached(path,spec):
    """The stored line-by-line reading of this exact photo, if there is one: a repeat check costs nothing."""
    try:
        import storage
        raw=storage.get(_rc_key(path,spec,""))
        if raw:
            d=json.loads(raw.decode("utf-8"))
            r=(d.get("reading") or {}) if isinstance(d,dict) else {}
            if r.get("line_read"): return r
    except Exception: pass
    return None

def _read_best(path,spec,small_w=0,orig=None):
    """Read the label once. Only when that reading comes back short does it read the photo again, as
    enlarged horizontal bands, and fold them in: a card photo read whole loses the small print, and the
    same card read in two big overlapping bands keeps it. One read on a sharp photo, up to three on a
    phone photo. A provider hiccup never ends the check: the first read is retried inside hosted, and a
    band that fails leaves the reading already in hand standing."""
    t0=time.time(); reads=1
    _tr=time.time()
    lab=_read_once(path,spec)
    _tick("first_read",_tr)
    if lab.get("_stored"):
        # this exact photo was read and repaired when it was first checked: a repeat costs no reader call at all
        lab["reads"]=0
        lab["reader"]=(lab.get("reader") or "")+" · repeat: no reader call"
        return lab
    try:
        _az1=str(lab.get("reader") or "").startswith("Azure")
        if (not _az1) and (not lab.get("line_read")) and (request.args.get("strip")=="1" or ((_reading_is_merged(lab,spec) or _needs_repair(lab,spec)) and lab.get("strip_attempted")!="v2")):
            lab=_strip_pass(path,spec,lab)
            lab["strip_attempted"]="v2"          # a repair is done once per photo, never on every check
            try:
                import storage as _stq
                _mq={"captured_at":int(time.time()),"pipeline":PIPELINE_VERSION,"rule_version_judged":"unknown"}
                _stq.put(_rc_key(path,spec,""),json.dumps({"_rec":_mq,"reading":lab},ensure_ascii=False).encode("utf-8"),"application/json")
            except Exception as ex: _note_error(lab,"store",ex)
    except (hosted.RateWait,hosted.Busy): raise
    except Exception as ex: _note_error(lab,"strip",ex)
    _nfut=None
    alts={"ar":list(_ings_of(lab,"ar")),"en":list(_ings_of(lab,"en"))}
    try: miss=_missing_from_spec(lab,spec)
    except Exception: miss=0
    try: nw=sum(len((x or "").split()) for x in _ings_of(lab,"ar"))
    except Exception: nw=0
    try: _pw,_ph=_img_size(_upright(path))
    except Exception: _pw,_ph=(small_w or 0,0)
    dense=max(_pw,_ph)<TILE_MIN
    spans=CARD_SPANS if dense else TAIL_SPANS
    try: _wnf=_weak_fields(lab,spec,foot_only=False)
    except Exception: _wnf=1
    if os.environ.get("READ_EXTRAS","0")=="1" and (nw<BAND_TRIGGER_WORDS or _wnf>0 or miss>0) and time.time()-t0<BAND_CAP-20:
        for a,b in spans:
            if time.time()-t0>BAND_CAP-14: break      # never start a band that cannot finish in time
            bp=_band(path,a,b)
            if not bp: break
            time.sleep(BAND_GAP)
            try:
                lab2=_cached_read(bp,spec); reads+=1
            except Exception:
                break
            if _read_score(lab2)<=0: continue
            for _l in ("ar","en"): alts[_l]+=_ings_of(lab2,_l)
            before=miss
            try: lab3=_merge_lab(lab,lab2,spec,same_block=True)
            except Exception: break
            try: miss=_missing_from_spec(lab3,spec)
            except Exception: miss=before
            lab=lab3
            if miss<before: break
    _tick("bands",t0)
    # the foot of the card gets its own enhanced pass. Always, when the spec asks for a foot line: a whole-frame
    # read of a washed foot is not evidence, and one that answers anyway is answering from the product, not the
    # print. The enlarged strip is the only witness that actually saw that line.
    foot=[f for f,_en,_ar in (spec.get("fields") or []) if _foot_field(f)]
    if os.environ.get("READ_EXTRAS","0")=="1" and foot and time.time()-t0<BAND_CAP-18:
        for level in (1,2):
            if time.time()-t0>BAND_CAP-12: break
            bp=_bot_strip(path,level)
            if not bp: break
            time.sleep(BAND_GAP)
            try:
                lab2=_cached_read(bp,_strip_spec(spec)); reads+=1
            except Exception:
                continue
            lab2={"fields":dict((k,v) for k,v in ((lab2.get("fields") or {})).items() if _foot_field(k)),
                  "ingredients":{"ar":[],"en":[]},"reader":lab2.get("reader") or ""}
            if not any(any((v.get(l) or (None,0))[0] for l in ("en","ar")) for v in lab2["fields"].values()): continue
            try: lab=_merge_lab(lab,lab2,spec,same_block=True,prefer_extra=True)
            except Exception: break
            try: weak=_weak_fields(lab,spec,foot_only=True)
            except Exception: weak=0
            if not weak: break
    try:
        for lang in ("ar","en"):
            lab["ingredients"][lang]=_dedupe_items((lab.get("ingredients") or {}).get(lang))
    except Exception: pass
    lab["reader"]=(lab.get("reader") or "")+" · reads: %d"%reads
    lab["reads"]=reads
    lab["spec_missing"]=miss
    lab["alt_ings"]=alts          # every pass is a witness: a word no single pass kept is still on the label
    # Two independent readings must agree. The plain read is the reading; the conditioned copy is a second
    # opinion at native size, and a word survives only when both produced it. Measured on his carton: 45 words
    # agreed, 43 right. The warped copy is never a vote - it shares the reader's bias.
    _tick("foot",t0)
    if os.environ.get("AGREE","0")=="1":
        last_state={"state":"absent","why":"no copy"}
        try:
            alt=_prep_route(path,"conditioned")
            if alt:
                for attempt in range(1,3):
                    try:
                        lab2=_cached_read(alt,spec,cache_bust="agree_retry_%d"%attempt)
                        candidate=_agree_merge(dict(lab),lab2)
                        state=(candidate.get("second_read") or {}).get("state") or "absent"
                        if state=="ok":
                            candidate["second_read"]["attempts"]=attempt
                            lab=candidate
                            break
                        last_state=candidate.get("second_read") or {"state":"absent"}
                    except Exception as exc:
                        last_state={"state":"absent","why":type(exc).__name__}
                else:
                    lab["second_read"]={"state":"failed_three","attempts":3,"last_state":last_state.get("state","absent")}
            else:
                lab["second_read"]={"state":"failed_three","attempts":3,"last_state":"absent"}
        except Exception as exc:
            lab["second_read"]={"state":"failed_three","attempts":3,"last_state":"absent","why":type(exc).__name__}
    _tick("agree_and_total",t0)
    return lab

def _fold(html_body,title):
    """A panel behind one toggle, closed by default."""
    if not html_body: return ""
    return ('<details style="margin-top:14px"><summary style="cursor:pointer;font-weight:700;padding:8px 0">'
            +html.escape(title)+'</summary>'+html_body+'</details>')

def _photo_panel(rows,lab,L):
    """What the reader did get, what it did not, and what to change in the photo. Shown only when the picture was the problem."""
    miss=[r for r in rows if r["status"]=="Unreadable"]
    empty=[]
    f=(lab or {}).get("fields") or {}
    have=set()
    for r in rows:
        lv=(r.get("label") or "").strip()
        if lv not in ("", "\u2014", "-"): have.add(r["field"])
    for r in rows:
        if r["status"] in ("Match","Reference","Spelling"): continue
        lv=(r.get("label") or "").strip()
        sv=(r.get("spec") or "").strip()
        if r["field"] in have or not sv: continue      # the label does print this line, in the other language
        if lv in ("", "\u2014", "-"): empty.append(tfield(r["field"],L))
    if not miss and not empty: return ""
    got=((lab or {}).get("ingredients") or {}).get("ar") or []
    gotxt=" ".join(x for x in got if x)[:900] or (lab.get("text") or "")[:900]
    ar=L=="ar"
    h='<div class=card style="margin-top:16px;border:2px solid #b71c1c"><h3 style="color:#b71c1c">'+("ما قرأته من الصورة وما لم أقرأه" if ar else "What the photo gave and what it did not")+'</h3>'
    h+='<p><b>'+("قرأت:" if ar else "Read:")+'</b> '+(html.escape(gotxt) if gotxt else ("لا شيء" if ar else "nothing"))+'</p>'
    if empty: h+='<p><b>'+("لم أقرأ:" if ar else "Not read:")+'</b> '+html.escape("، ".join(empty) if ar else ", ".join(empty))+'</p>'
    tips=(["املأ الكادر بالملصق: قرّب الكاميرا حتى يشغل الملصق الصورة كلها",
           "صوّر عموديًا على الملصق، لا بزاوية: خلّي الكاميرا موازية للسطح",
           "ابعد الفلاش وتجنّب اللمعان: غيّر زاوية التصوير لو ظهر بريق على السطح",
           "استخدم إضاءة جانبية هادئة بدل ضوء السقف المباشر"] if ar else
          ["Fill the frame with the label: move closer until it covers the picture",
           "Shoot straight on, not at an angle: keep the camera parallel to the surface",
           "No flash and no glare: change the angle if the surface throws a highlight",
           "Use soft side light instead of direct ceiling light"])
    h+='<p style="margin-bottom:4px"><b>'+("غيّر الصورة هكذا:" if ar else "Change the photo like this:")+'</b></p><ul style="line-height:1.9;padding-inline-start:20px;margin:0">'+''.join('<li>'+t+'</li>' for t in tips)+'</ul></div>'
    return h
def _cap_rows(rows,path):
    """Hold every read confidence at or below what the pixels can support. Stored rows stay raw; the cap is applied on the way out."""
    c,w,h=_ceiling(path)
    if c>=0.99 or not rows: return rows,c,w,h
    for x in rows:
        try: xc=float(x.get("conf") or 0)
        except Exception: xc=0.0
        x["rawconf"]=xc
        x["conf"]=min(xc,c) if xc else c
        if w<1000 and len((x.get("en") or "")+(x.get("ar") or ""))>140: x["conf"]=min(x["conf"],0.4)
        x["lowres"]=True
    return rows,c,w,h
def _pdf_to_img(path,dpi=300,maxpx=2000):
    """A scanned PDF has no text layer, so pdfplumber finds no table. Render its pages to one picture and read that instead of refusing the file."""
    try: import pymupdf as fitz
    except Exception: import fitz
    from PIL import Image
    doc=fitz.open(path); ims=[]
    for pg in doc:
        pix=pg.get_pixmap(dpi=dpi)
        ims.append(Image.frombytes("RGB",[pix.width,pix.height],pix.samples))
    if not ims: raise ValueError("The PDF has no pages.")
    if len(ims)>1:
        W=max(i.width for i in ims); H=sum(i.height for i in ims)
        c=Image.new("RGB",(W,H),"white"); y=0
        for i in ims: c.paste(i,(0,y)); y+=i.height
        ims=[c]
    im=ims[0]; m=max(im.size)
    if m>maxpx:
        k=maxpx/float(m); im=im.resize((max(1,int(im.width*k)),max(1,int(im.height*k))),Image.LANCZOS)
    out=path+".png"; im.save(out); return out
def _same_file(a,b):
    """True when the spec upload and the label upload are the same bytes (same photo sent twice)."""
    try: return os.path.getsize(a)==os.path.getsize(b) and _sha(a)==_sha(b)
    except Exception: return False
_IMG_EXT=(".jpg",".jpeg",".png",".webp",".bmp",".gif",".tif",".tiff")
def _grid(path,n=512):
    from PIL import Image
    im=Image.open(path).convert("L").resize((n,n),Image.LANCZOS)
    return im.tobytes()
def _same_grid(a,b,n=512,blk=8,limit=8.0):
    pa,pb=_grid(a,n),_grid(b,n)
    for by in range(0,n,blk):
        for bx in range(0,n,blk):
            s=0
            for y in range(by,by+blk):
                row=y*n
                for x in range(bx,bx+blk):
                    s+=abs(pa[row+x]-pb[row+x])
            if s/(blk*blk)>limit: return False
    return True
def _same_picture(a,b,n=512,blk=8,limit=8.0,limit_rot=10.0):
    """Same picture with different bytes (re-saved, re-encoded, JPEG vs PNG, or sent sideways): identical
    pixel size and no 8x8 block of the image differs by more than `limit` on average. A changed digit or
    cell fails this, so a real edit is never treated as the same picture. A photo uploaded a quarter turn
    round has its width and height swapped, so the same test runs against the other file turned upright."""
    try:
        if not (a.lower().endswith(_IMG_EXT) and b.lower().endswith(_IMG_EXT)): return False
        from PIL import Image
        ia,ib=Image.open(a),Image.open(b)
        if ia.size==ib.size and _same_grid(a,b,n,blk,limit): return True
        if ib.size==(ia.size[1],ia.size[0]) or ib.size==ia.size:
            base=os.path.splitext(b)[0]
            for k,rot in (("r90",Image.ROTATE_90),("r270",Image.ROTATE_270),("r180",Image.ROTATE_180)):
                try:
                    t="%s_%s.png"%(base,k); ib.transpose(rot).save(t)
                    if _same_grid(a,t,n,blk,limit_rot): return True
                except Exception: pass
        return False
    except Exception: return False
def _thumb(path,w=300):
    """A small inline copy of one upload, so he can see the two side by side and judge the guard himself."""
    try:
        import io as _io
        from PIL import Image
        im=Image.open(path).convert("RGB")
        if im.size[0]>w:
            k=w/float(im.size[0]); im=im.resize((max(1,int(im.size[0]*k)),max(1,int(im.size[1]*k))),Image.LANCZOS)
        b=_io.BytesIO(); im.save(b,"JPEG",quality=72)
        return "data:image/jpeg;base64,"+base64.b64encode(b.getvalue()).decode()
    except Exception: return ""
def _same_page(a,b,L,same_text=False,checks=""):
    """The third state: the two uploads are one document, so there is no difference to report. Both pictures
    are shown side by side so he can see why."""
    ar=(L!="en")
    h3="\u0627\u0644\u0627\u062a\u0646\u064a\u0646 \u0646\u0641\u0633 \u0627\u0644\u0635\u0648\u0631\u0629" if not same_text else "\u0627\u0644\u0627\u062a\u0646\u064a\u0646 \u0646\u0641\u0633 \u0627\u0644\u0643\u0644\u0627\u0645"
    if not ar: h3="The two uploads are the same picture" if not same_text else "Both uploads read as the same text"
    p=("الملف اللي في خانة المواصفات هو نفس صورة الملصق، يمكن ملفوفة بزاوية مختلفة. مفيش فروق اتحسبت: الصورة مش بتختلف عن نفسها. حطّ ورقة المواصفات في خانة المواصفات، أو اختار الصنف من المكتبة."
       if not same_text else
       "الملفين مش نفس الملف، لكن اللي اتقرأ منهم هو نفس الكلام تقريبًا، يعني غالبًا نفس الملصق مصوّر مرتين. مفيش فروق اتحسبت. لو المواصفات المفروض تكون ورقة مختلفة، ارفع الورقة الأصلية.")
    if not ar:
        p=("The file in the specification slot is the same picture as the label, possibly turned. Nothing was compared: a picture cannot differ from itself. Put the specification sheet in the specification slot, or pick the product from the library."
           if not same_text else
           "These are not the same file, but both read as the same text, so this is most likely the same label photographed twice. Nothing was compared. If the specification should be a different document, upload the sheet itself.")
    ta,tb=_thumb(a),_thumb(b)
    h='<main><div class=card style="border:2px solid #b26a00;background:#fff8e1"><h3 style="color:#8a5a00;margin-top:0">'+h3+'</h3><p style="margin:0 0 12px">'+p+'</p>'
    h+='<div style="display:flex;gap:14px;flex-wrap:wrap">'
    for img,cap in ((ta,("المواصفات" if ar else "Specification")),(tb,("الملصق" if ar else "Label"))):
        h+='<div style="flex:1;min-width:220px"><div style="font-weight:700;margin-bottom:4px">'+cap+'</div>'
        h+=('<img src="'+img+'" style="max-width:100%;border:1px solid #ddd;border-radius:6px">' if img else '<div class=note>—</div>')
        h+='</div>'
    h+='</div>'+(checks or '')+'<div style="margin-top:16px"><a class=btn href="/">'+T("again")+'</a></div></div></main>'
    return render_template_string('<!doctype html><html lang="{{L}}" dir="{{D}}"><meta charset=utf-8><meta name=viewport content="width=device-width"><style>{{css|safe}}</style>'+h+'</html>',**ctx())
def _text_overlap(spec,lab):
    """How much of what the two uploads say is the same text. Two photos of one carton read the same words even
    when their pixels do not hash alike."""
    try:
        import re as _re
        def _toks(v):
            out=[]
            for f,en,ar in (spec.get("fields") or []): out+=_re.split(r"[\s\u060c,;:.()\-/]+",(en or "")+" "+(ar or ""))
            for x in (spec.get("ingredients") or []): out+=_re.split(r"[\s\u060c,;:.()\-/]+",(x.get("en") or "")+" "+(x.get("ar") or ""))
            return set(w for w in (_norm_cell(y) for y in out) if len(w)>=3)
        a=_toks(spec)
        b=set()
        for k in ("ar","en"):
            for x in ((lab or {}).get("ingredients") or {}).get(k) or []:
                b.update(w for w in (_norm_cell(y) for y in _re.split(r"[\s\u060c,;:.()\-/]+",x or "")) if len(w)>=3)
        for k,v in ((lab or {}).get("fields") or {}).items():
            for l in ("ar","en"):
                t=(v.get(l) or (None,0))[0]
                if t: b.update(w for w in (_norm_cell(y) for y in _re.split(r"[\s\u060c,;:.()\-/]+",t)) if len(w)>=3)
        if len(a)<15 or len(b)<15: return 0.0
        return len(a&b)/float(len(a|b))
    except Exception: return 0.0
def _unread_card(lab,L):
    """The honest state for a photo that cannot be judged: say the picture is the problem, name how to fix it,
    and never let a guess stand in for the print."""
    ar=(L!="en")
    h='<div class="card" style="border:2px solid #6a1b9a;background:#f7f1fb">'
    h+='<h3 style="color:#4a148c;margin-top:0">'+("\u0627\u0644\u0635\u0648\u0631\u0629 \u0645\u0634 \u0648\u0627\u0636\u062d\u0629 \u0643\u0641\u0627\u064a\u0629 \u0644\u0644\u062d\u0643\u0645" if ar else "The photo is not clear enough to judge")+'</h3>'
    h+='<p style="margin:0 0 10px">'+("في كلمات في سطر المكونات مش مقروءة بثقة، ومش هحسبها فرق ولا هخمّنها. صوّر العلبة تاني بالطريقة دي:" if ar else "Some words in the ingredients line could not be read with confidence. They are not counted as differences and not guessed. Photograph the carton again like this:")+'</p>'
    tips=(["قرّب الكاميرا لحد ما الملصق يملا الصورة كلها، واقرأ الكلام بعينك قبل ما تصوّر",
           "صوّر عموديًا على العلبة، مش بزاوية",
           "من غير فلاش، وإضاءة هادية من الجنب بدل لمبة السقف",
           "لو السطر طويل، صوّر آخر جزئين قريب في صورة زيادة"] if ar else
          ["Move closer until the label fills the frame, and check the print reads with your eye first",
           "Shoot straight on, not at an angle",
           "No flash, soft side light instead of a ceiling lamp",
           "For a long line, add a close-up of its last two lines as an extra photo"])
    h+='<ul style="line-height:1.9;padding-inline-start:20px;margin:0">'+''.join('<li>'+t+'</li>' for t in tips)+'</ul></div>'
    return h
def _same_card(L):
    """The one thing to say when both slots hold the same picture: a picture cannot differ from itself."""
    ar=(L!="en")
    h='<div class="card" style="margin-top:16px;border:2px solid #b26a00;background:#fff8e1">'
    h+='<h3 style="color:#8a5a00;margin-top:0">'+("\u0627\u0644\u0627\u062a\u0646\u064a\u0646 \u0646\u0641\u0633 \u0627\u0644\u0635\u0648\u0631\u0629" if ar else "The two uploads are the same picture")+'</h3>'
    h+='<p class=note style="margin:0">'+("الملف اللي في خانة المواصفات هو نفس صورة الملصق، يمكن بزاوية مختلفة. مفيش فروق اتحسبت، لأن الصورة مش بتختلف عن نفسها. حطّ ورقة المواصفات في خانة المواصفات، أو اختار الصنف من المكتبة." if ar else "The file in the specification slot is the same picture as the label, possibly turned. No differences were counted: a picture cannot differ from itself. Put the specification sheet in the specification slot, or pick the product from the library.")+'</p></div>'
    return h
def _empty_reading(lab):
    """True when the reader came back with nothing usable: that is a failure to show as an error, never a page of false differences."""
    if not lab: return True
    for f,v in (lab.get("fields") or {}).items():
        for l in ("en","ar"):
            if (v.get(l) or (None,0))[0]: return False
    for l in ("en","ar"):
        for x in (lab.get("ingredients") or {}).get(l) or []:
            if x: return False
    return True
def lab_from_rows(srows):
    """The label reading of an image that is byte-identical to the spec upload: reuse the spec rows instead of reading the same photo a second time (a second read can word lines differently)."""
    from checker import split_ing
    fields={}; ien=[]; iar=[]
    for x in srows:
        c=1.0   # one reading used for both sides: there is nothing to be unsure about between them
        if str(x["field"]).lower().startswith("ingredient"):
            if x.get("en"): ien+=split_ing(x["en"])
            if x.get("ar"): iar+=split_ing(x["ar"])
        else:
            if x["field"] in fields and not (x.get("en") or x.get("ar")): continue
            if x["field"] not in fields or (x.get("en") or x.get("ar")):
                fields[x["field"]]={"en":(x.get("en") or None,c),"ar":(x.get("ar") or None,c)}
    return {"fields":fields,"ingredients":{"en":ien,"ar":iar},"reader":"Hosted vision model - same file as the spec, so the one reading is used for both sides"}
def lab_from_spec(spec):
    """One file in both slots: the spec is compared with itself, so nothing can differ."""
    from checker import split_ing
    fields={f:{"en":(en or None,1.0),"ar":(ar or None,1.0)} for f,en,ar in spec["fields"]}
    ing={"en":[],"ar":[]}
    for x in (spec.get("ingredients") or []):
        if x.get("en"): ing["en"]+=split_ing(x["en"])
        if x.get("ar"): ing["ar"]+=split_ing(x["ar"])
    return {"fields":fields,"ingredients":ing,"reader":"same file in both slots - the spec is compared with itself / نفس الملف في الخانتين"}
def _spec_key(path):
    import hashlib
    sig=(READER_VERSION+str(hosted.MAX_OUT)+",".join(hosted.providers()))
    return "sr/%s-%s.json"%(_sha(path),hashlib.sha256(sig.encode()).hexdigest()[:12])
def spec_cached(path):
    """Rows of a spec photo that was already read: re-checking the same sheet must not call the reader again."""
    try:
        import storage
        raw=storage.get(_spec_key(path))
        if raw:
            d=json.loads(raw.decode("utf-8"))
            if d.get("rows"): return d["rows"],int(d.get("total") or 0)
    except Exception: pass
    return None,0
def spec_store(path,rows,total=0):
    try:
        import storage
        storage.put(_spec_key(path),json.dumps({"rows":rows,"total":total},ensure_ascii=False).encode("utf-8"),"application/json")
    except Exception: pass
def _rc_key(path,spec,cache_bust=""):
    """Where one reading of one photo under one reader configuration lives. The reader configuration is
    part of the key, so a different provider or model never silently reuses another one's reading."""
    sig=json.dumps([[f,e,a] for f,e,a in spec["fields"]],ensure_ascii=False)
    return "rc/%s-%s.json"%( _sha(path), __import__("hashlib").sha256((READER_VERSION+sig+",".join(hosted.providers())+str(cache_bust)).encode()).hexdigest()[:12])
READ_TIMEOUT=float(os.environ.get("READ_TIMEOUT","45") or "45")   # seconds one provider call may take
_POOL=None
def _read_with_timeout(path,spec):
    """One provider call, bounded. A read that has not answered inside READ_TIMEOUT is abandoned and the
    caller moves on to the next route or provider, so a slow reader can never hang a whole check: this is
    what let a single photo read run for over a minute this afternoon."""
    global _POOL
    import concurrent.futures as _cf
    if _POOL is None: _POOL=_cf.ThreadPoolExecutor(max_workers=2)
    fut=_POOL.submit(hosted.read_hosted,path,spec)
    try:
        return fut.result(timeout=READ_TIMEOUT)
    except _cf.TimeoutError:
        # The abandoned call keeps its worker busy until the reader answers. Two of those and the pool is dead, so
        # every later check times out with an empty reading - which is what made the first check work and the rest
        # fail. A fresh pool per timeout means a slow photo costs that one check, never the ones after it.
        try:
            _POOL.shutdown(wait=False); _POOL=_cf.ThreadPoolExecutor(max_workers=2)
        except Exception: _POOL=None
        raise RuntimeError("read timed out after %ss" % int(READ_TIMEOUT))

def _note_error(lab,where,ex):
    """A failure in a reading or strip path is shown on the page with its name, never swallowed: a silent
    failure is worse than a visible one, because it looks like the reader simply could not see the line."""
    try:
        lab=lab if isinstance(lab,dict) else {}
        lab.setdefault("read_errors",[]).append("%s: %s"%(where,(type(ex).__name__+": "+str(ex)).strip()[:120]))
        return lab
    except Exception:
        return lab

def _reading_is_weak(lab,spec):
    """A reading not worth keeping as the final answer for a photo: the reader handed back blocks instead of
    printed lines, or it filled less than half of the reference's fields. A photo read badly once must not be
    frozen into the store, or every later check of that photo inherits the same bad reading."""
    try:
        if (lab or {}).get("truncated"): return True
        if _reading_is_merged(lab,spec): return True
        fields=spec.get("fields") or []
        if not fields: return False
        have=sum(1 for f,_e,_a in fields
                 if any((((lab or {}).get("fields") or {}).get(f) or {}).get(l) or (None,0) for l in ("en","ar")))
        return have*2<len(fields)
    except Exception:
        return False

def _needs_repair(lab,spec):
    """The reading is worth repairing when it is weak, or when the reference asks for a line the reading did not
    deliver at all: those are exactly the lines the per-line pass is for."""
    try:
        if _reading_is_weak(lab,spec): return True
        f=(lab or {}).get("fields") or {}
        for name,_e,_a in (spec.get("fields") or []):
            v=f.get(name) or {}
            if not any((v.get(l) or (None,0))[0] for l in ("en","ar")): return True
        return False
    except Exception:
        return False

def _cached_read_ex(path,spec,cache_bust=""):
    """Read a label image once per file content, and return the reading with the record that says when it
    was taken, which pipeline read it and which rule version last judged it. The reading is evidence; the
    verdict is always worked out fresh from it, so no stored verdict can outlive the rules."""
    import storage
    key=None
    try:
        key=_rc_key(path,spec,cache_bust)
        raw=storage.get(key)
        if raw:
            d=json.loads(raw.decode("utf-8"))
            if isinstance(d,dict) and d.get("reading") is not None:
                lab=d.get("reading") or {}
                meta=dict(d.get("_rec") or {})
                if meta.get("pipeline") not in (None,"","unknown") and meta.get("pipeline")!=PIPELINE_VERSION:
                    # Read by an older pipeline. The reading is still what the reader saw on this photo, so it
                    # stands: a deploy must not change the reading of a photo that has not changed. The verdict
                    # is worked out fresh from it, and the page says it was judged under older rules.
                    meta["stale"]=True
                try:
                    _az2=str(lab.get("reader") or "").startswith("Azure")
                    if (not _az2) and _needs_repair(lab,spec) and lab.get("strip_attempted")!="v2" and not spec.get("no_weak_repair"):
                        lab=_strip_pass(path,spec,lab)
                        lab["strip_attempted"]="v2"
                        if _reading_is_weak(lab,spec): lab["weak_reading"]=True
                        try: storage.put(key,json.dumps({"_rec":meta,"reading":lab},ensure_ascii=False).encode("utf-8"),"application/json")
                        except Exception as ex: _note_error(lab,"store",ex)
                except (hosted.RateWait,hosted.Busy): raise
                except Exception as ex: _note_error(lab,"strip",ex)
                lab["reader"]=(lab.get("reader") or "")+" (same reading as last time this file was checked)"
                lab["_stored"]=True
                return lab,meta
            else:
                # A reading stored before records existed. It keeps serving, and the page shows its age.
                d["reader"]=(d.get("reader") or "")+" (same reading as last time this file was checked)"
                return d,{"captured_at":0,"pipeline":"unknown","rule_version_judged":"unknown","legacy":True}
    except Exception: key=None
    try: _PROBE["calls"]=_PROBE.get("calls",0)+1
    except Exception: pass
    lab=_read_with_timeout(path,spec)
    if _empty_reading(lab): raise RuntimeError(T("lab_empty"))
    try:
        _az=str(lab.get("reader") or "").startswith("Azure")
        # Azure Read returns every printed line of the photo in one call, so a strip pass cannot add a line it
        # did not already have: it only re-reads crops of the same picture. Skipping it is what keeps a check
        # to one call instead of twenty. A weak Azure reading is reported as weak, never repaired by re-reading.
        if (not _az) and _needs_repair(lab,spec) and lab.get("strip_attempted")!="v2" and not spec.get("no_weak_repair"):
            lab=_strip_pass(path,spec,lab)
            lab["strip_attempted"]="v2"
            if _reading_is_weak(lab,spec): lab["weak_reading"]=True
    except (hosted.RateWait,hosted.Busy): raise
    except Exception: pass
    meta={"captured_at":int(time.time()),"pipeline":PIPELINE_VERSION,"rule_version_judged":"unknown"}
    if key:
        try: storage.put(key,json.dumps({"_rec":meta,"reading":lab},ensure_ascii=False).encode("utf-8"),"application/json")
        except Exception: pass
    return lab,meta
def _mark_judged(path,spec,cache_bust,meta,lab):
    """Remember which rule version judged this reading, so the page can say when a verdict was worked out
    under older rules. Only the record is rewritten; the reading itself never changes."""
    try:
        import storage
        meta=dict(meta or {}); meta["rule_version_judged"]=__import__("checker").RULE_VERSION
        storage.put(_rc_key(path,spec,cache_bust),json.dumps({"_rec":meta,"reading":lab or {}},ensure_ascii=False).encode("utf-8"),"application/json")
    except Exception: pass
def _cached_read(path,spec,cache_bust=""):
    """The reading only, for the callers that do not show its age."""
    lab,meta=_cached_read_ex(path,spec,cache_bust)
    return lab
def _rwtext(code,L):
    if code=="unclosed_bracket":
        return "قوس غير مغلق في المواصفة، فجزء منها لم يُقرأ كمكونات منفصلة" if L=="ar" else "an unclosed bracket in the reference, so part of it was not split into separate ingredients"
    if code.startswith("cut:"):
        t=code[4:]
        return ("النص ينتهي في منتصف كلمة عند \u00ab…%s\u00bb"%t) if L=="ar" else ("the text stops mid-word at \u00ab\u2026%s\u00bb"%t)
    if code.startswith("count:"):
        _,a,b=code.split(":")
        return ("المواصفة تسرد %s مكونًا والملصق يسرد %s"%(a,b)) if L=="ar" else ("the reference lists %s ingredients and the label lists %s"%(a,b))
    return code
_READ_META={}
def _read_plain_label(path,spec,closeups=()):
    """Target the printed lines independently without giving the photo reader the reference answers."""
    from checker import PLAIN_FIELD_ORDER, compare_plain_photo
    reader_spec={"plain_photo":True,"fields":[(name,"","") for name in PLAIN_FIELD_ORDER],"ingredients":[]}
    original=_upright(path)
    lab,_rmeta=_cached_read_ex(original,reader_spec,cache_bust="plain-photo-v1-original")
    rows=compare_plain_photo(spec,lab)
    # If the photo did not produce a clean line, try a second rendering. Re-read an apparent
    # difference before calling it different; an uncertain side can never prove a difference.
    # A second pass costs another picture read, so it is only spent on a line that could not be read or
    # is unconfirmed. A line that merely needs his eye is not a reason to read the photo again.
    if os.environ.get("AGREE","1")=="1" and any(r["status"] in ("Inconclusive","Unreadable") for r in rows):
        alt=_prep_route(original,"conditioned")
        views=[p for p in closeups if p.lower().endswith(_IMG_EXT)]
        views+=[alt]*2 if alt else []
        views=[p for p in views if _sha(p)!=_sha(original)][:2]
        other=[]
        for attempt,view in enumerate(views,1):
            try:
                other.append(_cached_read(_upright(view),reader_spec,cache_bust="plain-photo-v1-second-%d"%attempt))
                rows=compare_plain_photo(spec,lab,other)
                if not any(r["status"]=="Inconclusive" for r in rows): break
            except (hosted.RateWait,hosted.Busy): break
            except Exception: continue
    _rv=(_rmeta or {}).get("rule_version_judged")
    _now=__import__("checker").RULE_VERSION
    # Shown to him only when the record says a known, older rule version judged it. A record that predates
    # this scheme has no version, so the verdicts on the page are simply current: nothing to explain.
    _stale=bool(_rv) and _rv not in ("unknown",) and _rv!=_now
    _READ_META["plain"]=_rmeta; _READ_META["stale"]=_stale
    if _rmeta is not None and _rv!=_now:
        # The verdicts on this page were just worked out under the current rules. Record that, so the
        # line explaining the change is shown once and the record never keeps an older rule version.
        _mark_judged(original,reader_spec,"plain-photo-v1-original",_rmeta,lab)
    return lab,rows

def _mark_disagree(rows,lab):
    """A line the app read twice with two different results is shown as what it is: two readings of one
    line, for his eye. It is never a failed read (that asks him to re-shoot a label the app already read)
    and never a verdict taken from one of the two readings, so it is never a Match or a Different."""
    dis=(lab or {}).get("disagree") or {}
    if not dis: return rows
    def _k(x):
        return _re.sub(r"[^a-z0-9\u0600-\u06ff]+","",str(x or "").lower())
    byk=dict((_k(f),v) for f,v in dis.items())
    for r in rows or []:
        other=dis.get(r.get("field")) or byk.get(_k(r.get("field")))
        if not other: continue
        mine=(r.get("label") or "").strip()
        if mine in ("","\u2014"): mine=""
        parts=[x.strip() for x in (mine,str(other)) if x and x.strip()]
        if len(parts)<2 or _same_text(parts[0],parts[1]): continue
        r["status"]="Review"
        r["note"]="the two readings of this line differ - one reading: %s, the other: %s" % (parts[0],parts[1])
        r["fix"]=""
        if not mine: r["label"]=parts[0]
    return rows

def _dedupe_result_rows(rows):
    """One line, one row. A field that came back twice - once compared against the spec value, once as a
    stray line carrying no reference value at all - is still one field: the row with nothing to compare
    against is dropped when a comparable row for the same field exists."""
    def _empty(v): return (v or "").strip() in ("","\u2014","-")
    out=[]; have={}
    for r in rows or []:
        f=r.get("field"); sv=r.get("spec")
        key=(f,r.get("lang"))
        if key in have:
            i=have[key]
            if _empty(sv) and not _empty(out[i].get("spec")): continue
            if not _empty(sv) and _empty(out[i].get("spec")): out[i]=r; continue
            continue
        if _empty(sv) and r.get("status") in ("Missing","Unreadable"):
            if any(x.get("field")==f and not _empty(x.get("spec")) for x in out): continue
        have[key]=len(out); out.append(r)
    return out

def _origin_row(f):
    """Is this row the country of origin? Recognised by what the row is, in either language."""
    t=(f or "").strip().lower()
    return ("منشأ" in t) or ("منشا" in t) or ("origin" in t) or t in ("بلد","country")

def _origin_settles(sv, lv):
    """بلد المنشأ is the country and the Egyptian standard number. When both sides carry the same country words and
    the same standard number, the order the two numbers are printed in is not a difference about the product. A
    number that differs, or a number missing from one side, is never settled here: it stays a difference."""
    try:
        import re as _re
        def _d(t):
            return str(t or "").translate(str.maketrans("\u0660\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669","0123456789"))
        a=_d(sv); b=_d(lv)
        if not a.strip() or not b.strip(): return False
        num=lambda t: sorted(_re.findall(r"\d{3,}", t))
        na,nb=num(a),num(b)
        if not nb or na!=nb: return False
        stop={"\u0635\u0646\u0639","\u0641\u0649","\u0641\u064a","\u0645\u0646","made","in","origin","country","of","the","\u0628\u0644\u062f","\u0627\u0644\u0645\u0646\u0634\u0623","\u0627\u0644\u0645\u0646\u0634\u0627"}
        wa={w for w in _re.split(r"[^0-9A-Za-z\u0621-\u064A]+", a) if w and not w.isdigit()}
        wb=[w for w in _re.split(r"[^0-9A-Za-z\u0621-\u064A]+", b) if w and not w.isdigit() and w not in stop and len(w)>1]
        if not wb: return False
        return all(w in wa for w in wb) and na==nb
    except Exception:
        return False


def _ensure_every_field(rows,spec,lab,L):
    """Every field the reference carries gets a row of its own. A line the app could not confirm from the
    photo is shown as unread with the reason - never left out, so a line that was missed can never look like
    a line the reference does not have."""
    try:
        out=list(rows or [])
        have=set()
        # A row's field is its MEANING, not the language it is shown in: the page prints a known English field
        # name in Arabic, and the reference carries the English name, so the two spellings must be the same field
        # or a row that already matched is added again as an unread line and stops the whole comparison.
        try:
            import hosted as _hs
        except Exception:
            _hs=None
        for r in out:
            k=_fkey(r.get("field") or "")
            if k: have.add(k)
            if _hs is not None:
                try:
                    c=_hs._canon_key(r.get("field") or "")
                    if c: have.add(_fkey(c))
                except Exception: pass
        for f,en,ar in (spec.get("fields") or []):
            k=_fkey(f)
            if not k or k in have: continue
            if _hs is not None:
                try:
                    c=_hs._canon_key(f)
                    if c and _fkey(c) in have: continue
                except Exception: pass
            sv=(en or ar or "")
            out.append({"field":f,"lang":("ar" if L=="ar" else "en"),"spec":sv,"label":"",
                        "status":"Unreadable",
                        "note":("this line could not be confirmed from the photo, so it was not compared" if L=="en"
                                else "السطر ده ما اتأكدش من الصورة، فما اتصورش بحاجة"),
                        "fix":("Take the photo again, or photograph this line on its own" if L=="en"
                               else "صوّر الملصق تاني، أو صوّر السطر ده لوحده"),
                        "guess":False,"conf":None})
            have.add(k)
        return out
    except Exception:
        return rows

def _pdf_label_text(path,max_pages=4):
    """The printed text of a label PDF, line by line, in reading order, one column at a time.

    A PDF carries its own characters: exact, no model, no quota. The only hard part is layout - two or three
    columns of print whose lines must not be interleaved - so lines are grouped into columns by where they start
    on the page, and each column is read top to bottom before the next one begins.
    """
    import pymupdf
    out=[]
    with pymupdf.open(path) as doc:
        for i,page in enumerate(doc):
            if i>=max_pages: break
            lines=[]
            for b in page.get_text("dict").get("blocks",[]):
                for ln in b.get("lines",[]):
                    t="".join(sp.get("text","") for sp in ln.get("spans",[])).strip()
                    if not t: continue
                    x0,y0,x1,y1=ln.get("bbox",(0,0,0,0))
                    lines.append((x0,y0,t))
            if not lines: continue
            xs=sorted(x for x,_,_ in lines)
            gap,cut=0.0,None
            for a,b2 in zip(xs,xs[1:]):
                if b2-a>gap: gap,cut=b2-a,(a+b2)/2.0
            cols=None
            if cut is not None and gap>=page.rect.width*0.12:
                left=[l for l in lines if l[0]<cut]; right=[l for l in lines if l[0]>=cut]
                if left and right and min(len(left),len(right))>1: cols=[left,right]
            if cols is None: cols=[lines]
            for col in cols:
                out.extend(t for _,_,t in sorted(col,key=lambda l:(l[1],l[0])))
    return "\n".join(out)

def run_report(label_path,spec,srows,sdata,extra=None,same_file=False,spec_path=None,names=None,pre=None,small_w=0,stk=None,preview_path=None):
    _pdfsrc=None
    if pre and not spec.get("plain_reference"):
        kind,payload="image",""; lab=pre.get("lab") or {}; limg=pre.get("img") or ""
        if _empty_reading(lab): raise RuntimeError(T("lab_empty"))
        try: lab=anyfields.split_blocks(lab)
        except Exception: pass
    else:
        pre=None
        kind,payload=label_input(label_path)
        if kind=="image" and label_path.lower().endswith(".pdf"):
            # a PDF that carries a real text layer is read from its own characters: exact, and no reader call.
            # Only a scanned PDF (empty or junk layer) is rendered and read as a picture.
            _pt=""
            try: _pt=_pdf_label_text(label_path)
            except Exception: _pt=""
            if len(_pt)>=40 and len(_pt.split())>=8:
                _pdfsrc=label_path
                try:
                    _pft=label_path+".txt"; open(_pft,"w",encoding="utf-8").write(_pt); label_path=_pft
                except Exception: pass
                kind,payload="text",_pt[:20000]
    plain_rows=None
    if kind=="image" and spec.get("plain_reference") and not same_file:
        source=payload or label_path
        lab,plain_rows=_read_plain_label(source,spec,(extra or {}).get("photo_closeups",()))
        shown=_upright(source)
        data=base64.b64encode(open(shown,"rb").read()).decode()
        mime="image/png" if shown.endswith(".png") else "image/jpeg"
        limg=f'<img src="data:{mime};base64,{data}">'
    elif pre:
        pass
    elif kind=="image":
        lab=(lab_from_rows(srows) if srows else lab_from_spec(spec)) if same_file else _read_best(payload,spec,small_w=small_w,orig=label_path)
        if _empty_reading(lab): raise RuntimeError(T("lab_empty"))
        if not same_file:
            # What the reader's own line boxes say about the photo: a tilt, or print too small to read. A photo
            # that cannot be read is sent back for a retake, never compared and judged.
            _gi=((lab.get("_geom") or {}).get("issues") or [])
            if _gi: raise PhotoGate(_gi)
            # A reading that came back short is read once more, whole, and the two readings are folded into one
            # line list: a line the first read lost is taken from the second, and nothing is invented - only
            # lines that are actually in one of the two readings are kept.
            try:
                _wk=_weak_fields(lab,spec)
            except Exception:
                _wk=0
            if _wk>0:
                try:
                    _lab2=_read_once(_upright(label_path),spec,cache_bust="second-full-v1")
                    _l1=[l for l in (lab.get("text") or "").splitlines() if l.strip()]
                    _l2=[l for l in ((_lab2 or {}).get("text") or "").splitlines() if l.strip()]
                    _have={supervisor.norm_line(x) for x in _l1}
                    _extra=[x for x in _l2 if supervisor.norm_line(x) not in _have]
                    if _extra:
                        _all=_l1+_extra
                        _rm=hosted._map_azure(_all,spec)
                        for _k in ("fields","ingredients"):
                            if _rm.get(_k): lab[_k]=_rm[_k]
                        lab["text"]="\n".join(_all)
                        lab["reader"]=(lab.get("reader") or "")+" · second read added %d line(s)"%len(_extra)
                except (hosted.RateWait,hosted.Busy): raise
                except Exception: pass
            # The text supervisor: a line the model cannot believe is read again from its own region once, and
            # only a line still unresolved is left as غير حاسم.
            try: lab=supervisor.supervise_label(label_path,lab,spec)
            except (hosted.RateWait,hosted.Busy): raise
            except Exception as _se: _note_error(lab,"supervisor",_se)
            # A line that could not be read is never compared around: the check stops here and asks for a better
            # photo, naming the line and where it sits. The text model has no say in any verdict - it only chose
            # which lines to read again.
            _unres=((lab.get("supervised") or {}).get("unresolved_detail") or [])
            if _unres:
                # Only a line that belongs to a row being compared can stop the report. Junk in the footer or the
                # print stamp that names no row is listed in the reading, never a reason to withhold the comparison.
                try: _blocking,_noise=supervisor.split_unresolved(lab,spec)
                except Exception: _blocking,_noise=_unres,[]
                if _blocking:
                    raise PhotoGate(["unclear:"+" ؛ ".join("«%s» (%s)"%(str(u.get("line") or "")[:70],u.get("where") or "") for u in _blocking[:4])])
                if _noise:
                    lab["reader"]=(lab.get("reader") or "")+" · %d line(s) not read, tied to no row: %s"%(
                        len(_noise),"، ".join("«%s»"%str(u.get("line") or "")[:40] for u in _noise[:4]))
            # A row whose printed line never came back from the reader is unresolved too: the absence of a line is
            # not a match and not a difference, and it must stop the report exactly like a flagged line does.
            _pre=[]
            try: _pre=compare(spec,lab) or []
            except Exception: _pre=[]
            # The rows are judged where they are actually built, further down: an early copy of the comparison is
            # not the comparison the page shows, and a gate on it fires on the wrong thing.
            try:
                import hashlib as _hl
                _rb=open(label_path,"rb").read()
                lab["_input"]={"source":("original file" if (preview_path and label_path!=preview_path) else "page copy"),"bytes":len(_rb),"sha":_hl.sha1(_rb).hexdigest()[:8]}
            except Exception: pass
        try: _fk0=set((lab.get("fields") or {}).keys())
        except Exception: _fk0=set()
        try: lab=anyfields.split_blocks(lab)      # a read that came back as blobs: one printed line, one field
        except Exception: pass
        try:
            _fk1=set((lab.get("fields") or {}).keys())
            if _fk0 and _fk1!=_fk0:
                lab["_split_note"]="split_blocks %d->%d keys, lost: %s"%(len(_fk0),len(_fk1),", ".join(sorted(_fk0-_fk1))[:90])
        except Exception: pass
        except Exception: pass
        shown=_upright(preview_path or payload)
        data=base64.b64encode(open(shown,"rb").read()).decode()
        mime="image/png" if shown.endswith(".png") else "image/jpeg"
        limg=f'<img src="data:{mime};base64,{data}">'
    else:
        if same_file:
            lab=lab_from_spec(spec)
        else:
            # a Word/Excel/CSV label has a deterministic reader that keeps the header: read the file, not the model
            try: lab=parse_label_file(label_path)
            except EmptyExtract: lab=None
            except Exception: lab=None
            if not lab and _pdfsrc:
                # the text layer gave no field rows: the PDF is a scan, so render the page and read the picture
                payload=to_image(_pdfsrc)
                lab=_read_best(payload,spec,small_w=small_w)
                if _empty_reading(lab): raise RuntimeError(T("lab_empty"))
                try: lab=anyfields.split_blocks(lab)
                except Exception: pass
                shown=_upright(payload)
                data=base64.b64encode(open(shown,"rb").read()).decode()
                mime="image/png" if shown.endswith(".png") else "image/jpeg"
                limg=f'<img src="data:{mime};base64,{data}">'
            elif not lab: lab=hosted.read_hosted_text(payload,spec)
        if isinstance(lab,dict) and payload: lab.setdefault("text",payload)
        limg='<div class="filetile" style="max-width:430px;max-height:320px;overflow:auto;white-space:pre-wrap;text-align:start">'+html.escape(payload[:1500])+'</div>'
    from checker import _loose
    if srows:                      # a spec line the sheet picture did not give clearly is not compared against anything
        uf,uv=set(),set()
        for x in srows:
            if float(x.get("rawconf",x.get("conf")) or 0)>=0.6: continue
            if str(x.get("field","")).lower().startswith("ingredient"):
                for cell in (x.get("en"),x.get("ar")):
                    if cell: uv.add(_loose(cell))
            else: uf.add(x["field"])
        spec["unclear_fields"],spec["unclear_vals"]=uf,uv
    _L=lang()
    _ov=1.0 if same_file else _text_overlap(spec,lab)
    rows=plain_rows if plain_rows is not None else compare(spec,lab)
    if plain_rows is None:
        rows=_dedupe_result_rows(_mark_disagree(rows,lab))
    if stk and plain_rows is None:
        try:
            _gen=any((d or {}).get("kind")=="generic" for d in stk.values())
            rows=(anyfields.g_fold if _gen else sticker.fold_rows)(rows,spec,lab,stk,_L)
        except Exception:
            # a crash here must not quietly fall back to the old loose comparison: say so instead
            rows=[dict(r,status="Unreadable",note="the comparison could not run on this line",fix="") for r in rows] if rows else rows
    # Whatever produced these rows (a fold, a sticker sheet, or plain compare on a text label), the language
    # rule and the strict letter-for-letter comparison decide the last word on every row.
    try:
        if plain_rows is None: rows=anyfields.finalize(rows,spec,lab,_L)
    except Exception:
        rows=[dict(r,status="Unreadable",note="the comparison could not run on this line",fix="") for r in rows] if rows else rows
    # A field can be cut, joined or split differently on the two sides and still carry the same data. Before a
    # line is called a difference, every word of it has to be missing from the other side's whole reading.
    try:
        if plain_rows is None: rows=anyfields.reconcile(rows,spec,lab,srows,_L)
    except Exception:
        pass
    # Two documents are only "in different languages" when their own text says so. One Latin fragment inside an
    # Arabic label (a brand handle, CALL US, a file stamp) is not a language: when the two sides share a
    # language, a row that met the other script is a mapping artifact, not a reason to refuse the comparison.
    try:
        import langkit as _lk2
        _slines=[x for f,en,ar in (spec.get("fields") or []) for x in (en,ar) if x]
        _slines.append(str(spec.get("raw_text") or ""))
        _llines=list((lab.get("text") or "").splitlines())
        for _d in (lab.get("fields") or {}).values():
            if isinstance(_d,dict):
                for _sl in ("en","ar"):
                    _c=_d.get(_sl)
                    if isinstance(_c,(list,tuple)) and _c: _llines.append(str(_c[0] or ""))
        _sl=_lk2.doc_langs(_slines); _ll=_lk2.doc_langs(_llines)
        if set(_sl) & set(_ll):
            for r in rows:
                if r.get("status")=="Languages":
                    r.update(status="Inconclusive",fix="",review=True,
                             note=("السطر ده في الطرفين بلغتين، والوثيقة نفسها فيها اللغة دي على الطرف التاني - مش فرق ومش مطابقة" if _L=="ar"
                                   else "this line meets two scripts, but the other side does carry that language - neither a match nor a difference"))
                    for k in ("hl_ref","hl_lab","hlc_ref","hlc_lab","needs_second"): r.pop(k,None)
    except Exception:
        pass
    # No flagged line holds a row here any more. A line that could not be read stops the check before this point
    # (PhotoGate above); a line that was read stands as the reader read it. The text model only flags lines to read again.
    # A difference is never reported from one read. Verify candidate Differences with up to three fresh reads.
    try:
        _sec=[r for r in rows if r.get("needs_second") and r.get("status")=="Different"]
        if _sec and kind=="image" and label_path:
            import langkit as _lkss
            _confirmed=set(); _alts={}
            try: _ps=list(hosted.providers() or [])
            except Exception: _ps=[]
            try: _allp=[_p for _p in ("gemini","groq","openrouter") if os.environ.get(hosted.PROVIDERS[_p][1])]
            except Exception: _allp=[]
            _used=_ps[0] if _ps else None
            # a second opinion from the other model, not the one whose budget just failed
            _others=[_p for _p in _allp if _p!=_used]
            for _attempt in range(1,4):
                _prev=getattr(hosted,"FORCE_READER","")
                try:
                    if _others: hosted.FORCE_READER=_others[(_attempt-1)%len(_others)]
                    _lab2=_read_once(_upright(label_path),spec,cache_bust="corroborate_%s_%d"%(hosted.FORCE_READER or "same",_attempt))
                except Exception: continue
                finally:
                    try: hosted.FORCE_READER=_prev
                    except Exception: pass
                if not _lab2: continue
                if "rows" in _lab2: _l2=anyfields.g_lab_of(_lab2) or {}
                else: _l2=_lab2                     # a field-list reading: the fields are already the answer
                _f2=(_l2 or {}).get("fields") or {}; _c2=(_l2 or {}).get("canon") or {}
                for r in _sec:
                    if id(r) in _confirmed: continue
                    _nm=next((_n for _n in _f2 if anyfields._nname(_n)==anyfields._nname(r.get("field") or "")),None)
                    if not _nm:
                        _cc=(spec.get("canon") or {}).get(r.get("field") or "")
                        if _cc: _nm=next((_n for _n,_cn in _c2.items() if _cn==_cc),None)
                    if not _nm: continue
                    _v2=(_f2.get(_nm) or {}).get("en") or (_f2.get(_nm) or {}).get("ar") or (None,0)
                    _v2=_v2[0] if isinstance(_v2,tuple) else _v2
                    if _v2 and _lkss.norm(_v2)==_lkss.norm(r.get("label") or ""):
                        r.pop("needs_second",None); _confirmed.add(id(r))
                    elif _v2:
                        _alts[id(r)]=_v2
            for r in _sec:
                if id(r) in _alts:
                    # A corroborating read came back and did not say what the first one said. The field is
                    # not established either way, so it is shown as unconfirmed with both candidate readings
                    # and never as a difference: a difference here would send him to change a correct label.
                    r.update(status="Review",fix="",review=True,
                             note="the two readings of this line differ - one reading: %s, the other: %s" % (r.get("label") or "", _alts[id(r)]))
                    r.pop("hl_ref",None); r.pop("hl_lab",None); r.pop("needs_second",None)
                    continue
                if id(r) not in _confirmed:
                    # The corroborating read could not be obtained (the free reader refused or was busy).
                    # A legible value that differs from the reference is still a difference, and hiding it
                    # was the bug: it disappeared into the unreadable bucket. It stays a difference and says
                    # plainly that it rests on one reading.
                    _sv, _lv = r.get("spec") or "", r.get("label") or ""
                    try:
                        from checker import cmp as _cmpf
                        _fmt = bool(_lv) and _cmpf(_sv, _lv, 1.0)[0] == "Match"
                    except Exception:
                        _fmt = False
                    if _fmt:
                        # only case, spacing or punctuation differs: the strict pass was harsher than the
                        # reference itself, and it is not a finding about the product.
                        r.update(status="Match", note="", fix="")
                    else:
                        # No second reading came back, so the difference is not confirmed: it is shown as
                        # unconfirmed with both texts, never as a verdict about the label.
                        r.update(status="Inconclusive",fix="",review=True,
                                 note="the reference says %s, the label says %s - one reading: the second read of the photo did not come back" % (_sv, _lv))
                    r.pop("hl_ref",None); r.pop("hl_lab",None); r.pop("needs_second",None)
    except Exception:
        for r in rows:
            if r.get("needs_second"):
                _sv, _lv = r.get("spec") or "", r.get("label") or ""
                try:
                    from checker import cmp as _cmpf
                    _fmt = bool(_lv) and _cmpf(_sv, _lv, 1.0)[0] == "Match"
                except Exception:
                    _fmt = False
                if _fmt:
                    r.update(status="Match", note="", fix="")
                else:
                    r.update(status="Inconclusive",fix="",review=True,
                             note="the reference says %s, the label says %s - one reading: the second read of the photo did not come back" % (_sv, _lv))
                r.pop("needs_second",None)
    # Every line the reference carries is in the report, whatever the fold or the comparison did with it.
    rows=_ensure_every_field(rows,spec,lab,_L)
    # Text similarity is never proof that the two uploads are one document. Only the file check and the
    # picture-identity check above may skip the comparison; when the words look alike the page says so
    # neutrally and the comparison stays visible.
    smn=(T("sm_same",_L).replace("{p}",str(int(round(_ov*100)))) if (not same_file and _ov>=0.75) else "")
    ev=""
    if "second_read" in (lab or {}):
        try: rows,ev=_evidence_pass(rows,lab,_L)
        except Exception: ev=""
    try:
        if label_path and any((r.get("field") in ("Ingredients","\u0627\u0644\u0645\u0643\u0648\u0646\u0627\u062a")) and r.get("status")!="Match" for r in rows):
            _cc=_crop_card(label_path,lang(),warp=True,refused=(lab.get("refused_words") or None))
            if _cc:
                for r in rows:
                    if r.get("field") in ("Ingredients","\u0627\u0644\u0645\u0643\u0648\u0646\u0627\u062a"): r["crop_html"]=_fold(_cc,"الصورة اللي الحكم ده جاي منها" if lang()=="ar" else "The pixels this verdict came from")
    except Exception: pass
    lr=""
    if srows and spec_path:
        c,w,h=_ceiling(spec_path)
        if c<0.6: lr=T("lowrep").replace("{w}",str(w))
    nm=names or {}
    nu_lab=sum(1 for r in rows if r["status"]=="Unreadable" and not r.get("specside"))
    nu_spec=sum(1 for r in rows if r["status"]=="Unreadable" and r.get("specside"))
    L0=lang()
    ul=(T("unc_lab",L0).replace("{n}",str(nu_lab)).replace("{f}",nm.get("label") or ("the label" if L0=="en" else "الملصق"))) if nu_lab else ""
    us=(T("unc_spec",L0).replace("{n}",str(nu_spec)).replace("{f}",nm.get("spec") or ("the spec" if L0=="en" else "المواصفات"))) if nu_spec else ""
    # A product name the reader is not sure of is not a difference: it is a row to check by eye. The row says
    # so, shows what the reader read and what the reference says, and stays out of the four verdict counts.
    # A name a photo cannot settle must never make a correct label look wrong.
    try:
        _nf=None
        for _f,_en,_ar in (spec.get("fields") or []):
            if _fkey(_f) in ("productname","اسم","الاسم","اسمالمنتج","الصنف","name","itemname"): _nf=_f; break
        if _nf:
            _sv=""
            for _f,_en,_ar in (spec.get("fields") or []):
                if _f==_nf: _sv=(_ar or _en or "").strip(); break
            import difflib as _dl
            for r in rows:
                if _fkey(r.get("field") or "")!=_fkey(_nf): continue
                _lv=str(r.get("label") or "").strip()
                if _lv in ("","\u2014","?"):
                    _doubt=True
                else:
                    _a=_name_key(_lv); _b=_name_key(_sv)
                    _rr=_dl.SequenceMatcher(None,_a,_b).ratio() if (_a and _b) else 0.0
                    _doubt=("?" in _lv) or (0.45<=_rr<0.999)
                if _doubt:
                    _why=("القارئ قرأ: " if L0=="ar" else "the reader read: ")+(_lv if _lv not in ("","\u2014","?") else ("لا شيء" if L0=="ar" else "nothing"))
                    if _sv: _why+=((" · المواصفة تقول: " if L0=="ar" else " · the reference says: ")+_sv)
                    r["status"]="NameReview"; r["note"]=_why; r["fix"]=""
    except Exception: pass
    try:
        for _r in rows:
            if _origin_row(_r.get("field")) and _r.get("status") in ("Different","Inconclusive"):
                if _origin_settles(_r.get("spec"),_r.get("label")):
                    _r.update(status="Match",fix="",note="",review=False)
                    for _k in ("hl_ref","hl_lab","hlc_ref","hlc_lab","needs_second"): _r.pop(_k,None)
    except Exception: pass
    cnt={}
    for r in rows: cnt[r["status"]]=cnt.get(r["status"],0)+1
    _inc=cnt.pop("Inconclusive",0)
    _pn=cnt.pop("Review",0)+cnt.pop("Languages",0)+cnt.pop("Spelling",0)+cnt.pop("Reference",0)
    if _pn: cnt["Unreadable"]=cnt.get("Unreadable",0)+_pn
    # A doubtful name is its own chip: it is not a wrong verdict and it is not an unread line either - the
    # reader did read something, we just cannot stand behind the word.
    _nr=cnt.pop("NameReview",0)
    for _k in ("Match","Different","Missing","Unreadable"): cnt.setdefault(_k,0)
    issues=[r for r in rows if r["status"] not in ("Match","Reference","Spelling")]
    _photo=[r for r in issues if r["status"] in ("Review","Unreadable","Inconclusive","Languages")]
    issues=[r for r in issues if r not in _photo]
    photo_note=""
    if _photo:
        _by={"blind":[],"ink":[],"dis":[],"unconf":[]}
        _seen=[]
        for r in _photo:
            _nt=r.get("note") or ""
            _k="unconf" if r.get("status")=="Inconclusive" else ("ink" if "not complete in the photo" in _nt else ("dis" if ("do not agree" in _nt or "differ" in _nt) else "blind"))
            _n=tfield(r["field"],L0)
            if _n in _seen: continue
            _seen.append(_n); _by[_k].append(_n)
        _sep="، " if L0=="ar" else ", "
        _lines=[]
        if _by["blind"]:
            _lines.append(("السطر ده مش مقروء في الصورة: " if L0=="ar" else "This line cannot be read in the photo: ")+_sep.join(_by["blind"]))
        if _by["ink"]:
            _lines.append(("في كلمة ناقصة في الصورة هنا: " if L0=="ar" else "A word is not complete in the photo here: ")+_sep.join(_by["ink"]))
        if _by["dis"]:
            _lines.append(("السطر ده اتقرأ بشكلين مختلفين: " if L0=="ar" else "This line was read two different ways: ")+_sep.join(_by["dis"]))
        if _by["unconf"]:
            _lines.append(("السطر ده مش مؤكد، مش فرق: " if L0=="ar" else "Not confirmed, not a difference: ")+_sep.join(_by["unconf"]))
        _fix=("قرّب الكاميرا على السطر ده وصوّره لوحده في نور عادي من غير فلاش." if L0=="ar"
              else "Move the camera closer to that line and photograph it on its own, in plain light without flash.")
        if _by["unconf"] and not (_by["blind"] or _by["ink"] or _by["dis"]):
            _fix=("القراءة التانية للصورة مش رجعت، فمش بحسبه فرق. جرّب الفحص تاني بعد شوية، أو صوّر السطر ده لوحده." if L0=="ar"
                  else "The second reading of the photo did not come back, so this is not counted as a difference. Run the check again in a moment, or photograph that line on its own.")
        photo_note=('<div class=warn style="border-inline-start:6px solid #6a1b9a;margin:0 0 14px">'
                    +"<br>".join(_lines)+"<br>"+_fix+'</div>')
        _allf=[]
        for r in _photo:
            _n=tfield(r["field"],L0)
            if _n not in _allf: _allf.append(_n)
        cnt["Unreadable"]=len(_allf)
    _lab_only=[r for r in issues if r["status"]=="Missing" and (r.get("spec") or "\u2014")=="\u2014"]
    issues=[r for r in issues if r not in _lab_only]
    if _lab_only: cnt["Missing"]=max(0,cnt.get("Missing",0)-len(_lab_only))
    _sev={"Different":0,"Missing":2}
    issues.sort(key=lambda r:_sev.get(r["status"],1))
    _matches=[r for r in rows if r["status"]=="Match"]
    fold_match=""
    if _matches:
        fold_match=('<details style="margin-top:16px"><summary style="cursor:pointer;font-weight:700;color:#2e7d32">'
                    +str(len(_matches))+(" حقول متطابقة" if L0=="ar" else " matching fields")
                    +'</summary><div style="margin-top:8px">'+tbl(_matches,L0)+'</div></details>')
    label_only_note=""
    if _lab_only:
        _nm="، ".join(tfield(r["field"],L0) for r in _lab_only)
        label_only_note=('<p class=note style="margin-top:12px">'
                         +("على الملصق بس ومش في المواصفات، وده مش عيب: "+_nm if L0=="ar" else "On the label only, not in the reference, which is not a defect: "+_nm)
                         +'</p>')
    _unc=[r for r in rows if r.get("field")=="Ingredients" and r["status"]=="Unreadable" and "confidence" in (r.get("note") or "")]
    if _unc: rows=[dict(r,note=r.get("note") or "",fix=r.get("fix") or "") for r in rows]
    _meta=_READ_META.get("plain") or {}
    _ver=""
    try:
        import checker as _ck
        _pl=str(_meta.get("pipeline") or "")
        # Version strings are ours, not his: they live inside the collapsed technical detail, never in the header.
        _ver=("قواعد "+str(_ck.RULE_VERSION))+((" · قراءة "+_pl) if _pl and _pl!="unknown" else "")
    except Exception: pass
    pp=_fold(_photo_panel(rows,lab,L0)+('<p class=note style="margin:8px 0 0;color:#777">'+html.escape(_ver)+'</p>' if _ver else ""),T("p_read",L0)) if kind=="image" else ""
    try: cu=_cu_card(spec,lab,names,L0) if (kind=="image" and not pre) else ""
    except Exception: cu=""
    try:
        if not cu and kind=="image" and not pre and any(r.get("field")=="Ingredients" and r.get("status") in ("Different","Inconclusive") for r in rows):
            cu=_read_panel(lab,L0)          # the line was read to its end: show the reading, never ask for another photo
    except Exception: pass
    # The screen has to explain itself: what the reference is, what was read from the photo, and what the
    # comparison says. And when the read came back unusable, the page says that in one sentence instead of
    # showing an empty table that reads like "your label is wrong".
    _usable=[r for r in rows if r.get("status") in ("Match","Different","Review","Spelling","Reference")]
    _blob=max([len(str(r.get("label") or "")) for r in rows] or [0])
    read_fail=bool((not rows) or (not _usable) or (_blob>600 and len(rows)<=3))
    legend='<div class=card style="margin-top:12px;background:#f7f9fc"><h3>'+T("p_cmp",L0)+'</h3><p class=note style="margin:0">'+T("leg",L0)+'</p></div>'
    rfail=('<div class=card style="margin-top:16px;border:2px solid #b71c1c"><h3 style="color:#b71c1c">'+T("p_cmp",L0)+'</h3><p style="margin:0;font-weight:700;color:#b71c1c">'+T("rfail",L0)+'</p></div>') if read_fail else ""
    _own=spec.get("own_notes") or []
    ownnotes=('' if not _own else '<div class=card style="margin-top:12px;background:#fafbfc"><h3 style="margin:0 0 6px">'+T("own_note_h",L0)+'</h3>'+''.join('<p style="margin:0 0 4px"><b>'+html.escape(str(a))+'</b>: '+html.escape(str(b))+'</p>' for a,b in _own)+'</div>')
    _mix=any(r.get("status")=="Languages" for r in rows)
    langwarn=('<div class=card style="margin-top:12px;border:2px solid #7b1fa2"><h3 style="color:#7b1fa2;margin:0 0 6px">'+T("p_cmp",L0)+'</h3><p style="margin:0;font-weight:700">'+T("lang_mix",L0)+'</p></div>') if _mix else ""
    rows=_mark_rows(rows); issues=_mark_rows(issues)

    _rl=_reader_line(lab["reader"],L0)
    try: _rl=_rl+" · "+_build_mark()+" · reader %s · calls=%d"%(READER_VERSION,_PROBE.get("calls",0),)
    except Exception: pass
    try: _rl+=" · gate: %d row(s), %d not settled"%(_gate_seen[0],_gate_seen[1])
    except Exception: pass
    try:
        if lab.get("strip_lines"):
            _rl+=" · strips: %d tried, %d read, of %d lines"%(lab.get("strip_tried") or 0,lab.get("strip_pass") or 0,lab.get("strip_lines") or 0)
        if lab.get("lines"): _rl+=" · lines: %d found, %d re-read line by line"%(lab.get("lines") or 0,lab.get("lines_tried") or 0)
        _sv=lab.get("supervised") or {}
        if _sv.get("flagged"): _rl+=" · supervisor: %d of %d lines flagged, %d read again, %d came back the same, %d repaired, %d unresolved"%(int(_sv.get("flagged") or 0),int(_sv.get("lines") or 0),int(_sv.get("reread_tried") or 0),int(_sv.get("reread_same") or 0),int(_sv.get("repaired") or 0),len(_sv.get("unresolved") or []))
        _ud=[u for u in (_sv.get("unresolved_detail") or []) if u]
        if _ud: _rl+=" · reasons: "+" ؛ ".join("«%s»: %s"%(str(u.get("line") or "")[:24], u.get("reason") or u.get("why") or "?") for u in _ud[:3])
        _rl+=" · geometry: %s item(s) from %s"%(int(_sv.get("geometry") or 0),_sv.get("geometry_source") or "-")
        if lab.get("_input"): _rl+=" · read input: %s, %d B, sha %s"%(lab["_input"].get("source"),int(lab["_input"].get("bytes") or 0),lab["_input"].get("sha"))
        if lab.get("_frame_wh"): _rl+=" · frame %dx%d (%s), %d line boxes"%(int(lab["_frame_wh"][0]),int(lab["_frame_wh"][1]),lab.get("_frame") or "-",len(lab.get("_items") or []))
        if _sv.get("geometry_sample"): _rl+=" [%s]"%", ".join(_sv.get("geometry_sample") or [])
        if lab.get("_union_second"): _rl+=" · extra reads added %d line(s)"%int(lab.get("_union_second") or 0)
        if lab.get("_union_note"): _rl+=" · passes: "+"; ".join(lab.get("_union_note") or [])
        try:
            _snt=getattr(hosted,"SENT",None) or []
            if _snt: _rl+=" · sent: "+", ".join("%d KB %dx%d"%(max(1,int(_b//1024)),int(_w),int(_h)) for _b,_w,_h in _snt[-6:])
        except Exception: pass
        try:
            if _pre: _rl+=" · rows: "+"; ".join("%s=%s"%(str(r.get("field") or "")[:18], r.get("status") or "?") for r in _pre[:8])
            if rows: _rl+=" · final rows: "+"; ".join("%s=%s"%(str(r.get("field") or "")[:18], r.get("status") or "?") for r in rows[:8])
            if lab.get("_split_note"): _rl+=" · "+lab["_split_note"]
        except Exception: pass
        if lab.get("truncated"): _rl+=" · truncated read"
        for _e in (lab.get("read_errors") or [])[:3]: _rl+=" · error "+_e
    except Exception: pass
    # THE GATE, on the rows this page is about to show: after the fold, the reconcile, the rows that absence
    # added and the difference marks. Inverted on purpose - a row passes only when it is a settled comparison,
    # the two sides match or they differ. Every other status (unread, not confirmed, absent, needs review, a
    # doubtful name, a spelling difference, or a status added later) stops the page here and names the line and
    # where it sits on the photo, so no row is ever given a partial verdict.
    _settled=("Match","Different")
    _open=[r for r in rows if str(r.get("status")) not in _settled]
    _open=[r for r in _open if not (r.get("status")=="Missing" and str(r.get("spec") or "\u2014") in ("\u2014","-",""))]
    # A row the page would show as unread only because the reading has no entry for that field is a line that did
    # not come back, and it stops the page. A row whose field IS in the reading, confidently, is a pipeline artifact,
    # not a missing line, and it never stops the page on its own.
    try:
        _labkeys=set()
        for _k,_d in (lab.get("fields") or {}).items():
            _cell=_d.get("ar") if isinstance(_d,dict) else None
            if not _cell and isinstance(_d,dict): _cell=_d.get("en")
            try: _cf=float(_cell[1]) if isinstance(_cell,(list,tuple)) and len(_cell)>1 else 1.0
            except Exception: _cf=1.0
            if _cf>=0.6: _labkeys.add(_fkey(_k))
        if _labkeys:
            _open=[r for r in _open if _fkey(r.get("field") or "") not in _labkeys]
    except Exception: pass
    _gate_seen=(len(rows),len(_open))
    if _open:
        def _where_of(r):
            """Where this row's line sits on the sheet, from the reader's own line boxes."""
            try:
                _t=supervisor.norm_line(r.get("label") or "")
                _its=lab.get("_items") or []; _fr=lab.get("_frame_wh")
                if _t and _its and _fr:
                    _i,_it=supervisor.match_line(_its,_t)
                    if _it is not None:
                        return supervisor.where_text([_it[1],_it[2],_it[4],_it[3]],_fr,_i,len(_its))
            except Exception: pass
            try:
                # a row whose line never came back has no box of its own: say where the reading stopped, which is
                # the place on the photo to look at and photograph
                _its=lab.get("_items") or []; _fr=lab.get("_frame_wh")
                if _its and _fr:
                    _low=max(_its,key=lambda it: it[2]+it[3])
                    _pct=int(round(100.0*min(1.0,(_low[2]+_low[3])/float(_fr[1]))))
                    return (("مش رجع من الصورة؛ آخر سطر اتقرأ كان عند حوالي %d%% من فوق"%_pct) if L0=="ar"
                            else ("did not come back from the photo; the last line that was read sits about %d%% down"%_pct))
            except Exception: pass
            return ""
        _gmsg=[]
        for r in _open[:4]:
            _w=_where_of(r) or ("السطر ده مش رجع من الصورة" if L0=="ar" else "this line did not come back from the photo")
            _nm=tfield(r.get("field") or "",L0); _raw=str(r.get("field") or "")
            if _raw and _raw.strip().lower()!=_nm.strip().lower(): _nm="%s (%s)"%(_nm,_raw)
            _gmsg.append("«%s» (%s)"%(_nm,_w))
        _pg=PhotoGate(["unclear:"+" ؛ ".join(_gmsg)])
        try: _pg.reader=_rl          # the stop page carries what the reader did, so a stop can be diagnosed
        except Exception: pass
        raise _pg
    _ca=_meta.get("captured_at") or 0
    if _ca:
        try: _rl+=" · "+("القراءة من " if L0=="ar" else "read on ")+time.strftime("%d/%m/%Y %H:%M",time.localtime(_ca))
        except Exception: pass
    elif _meta and "same reading as last time" in (lab.get("reader") or "").lower():
        # A reading stored before records existed: its age is unknown, so say that rather than nothing.
        _rl+=" · "+("قراءة قديمة" if L0=="ar" else "an older reading")
    rules_note=""
    if _READ_META.get("stale"):
        rules_note=('<p class=note style="margin:8px 0 0;color:#8a5a00">'
                    +("الحكم ده اتحسب بقواعد أقدم، واتحدث دلوقتي." if L0=="ar"
                      else "This verdict was worked out under older rules and has just been updated.")
                    +'</p>')
    _FOUR=("Match","Different","Missing","Unreadable")
    _cd={k:cnt.get(k,0) for k in _FOUR}
    _chips=[(st_disp(k,L0),COL[k],_cd[k]) for k in _FOUR]
    if _inc: _chips.append((st_disp("Inconclusive",L0),COL["Inconclusive"],_inc))
    if _nr: _chips.append((("راجع الاسم" if L0=="ar" else "Check the name"),COL["NameReview"],_nr))
    out=render_template_string(REP,COL=COL,ST=ST_AR,legend=legend,rfail=rfail,read_fail=read_fail,langwarn=langwarn,ownnotes=ownnotes,**ctx(),img=limg,n=len(rows),n_issue=len(issues),cnt=_chips,rules_note=rules_note,reader=_rl,ev=ev,smn=smn,issues=issues,rows=rows,tbl=tbl,fold_match=fold_match,label_only_note=label_only_note,photo_note=photo_note,rj=json.dumps(rows,ensure_ascii=False),srows=srows,sdata=sdata,sr=sr_html(srows) if srows else "",lr=lr,ul=ul,us=us,refs=(extra or {}).get("refs"),pname=(extra or {}).get("pname",""),srt=((extra or {}).get("srt") or T("sr_t")),mtext=((extra or {}).get("mtext") or ""))
    if _unc:
        try: out=out.replace("<main>","<main>"+_unread_card(lab,L0),1)
        except Exception: pass
    try:
        _raw=str((lab or {}).get("text") or "").strip()
        if _raw:
            _rlines=[x.strip() for x in _raw.splitlines() if x.strip()]
            _rhead=("اللي القارئ رجّعه من الصورة، سطراً سطراً (%d سطر)"%len(_rlines)) if L0=="ar" else ("What the reader returned from the photo, line by line (%d lines)"%len(_rlines))
            _rnote=("دي قراءة القارئ زي ما رجعت بالحرف، من غير أي تعديل. قارنها بالصورة اللي فوق وشوف بنفسك." if L0=="ar" else "This is the reader's own text, exactly as it came back, nothing added. Compare it with the photo above.")
            _rblk=('<details class="card" style="margin-top:16px"><summary style="cursor:pointer;font-weight:700">'+_rhead+'</summary>'
                   '<p class=note style="margin:8px 0 0">'+_rnote+'</p>'
                   '<pre dir=auto style="white-space:pre-wrap;font-size:14px;line-height:1.9;background:#fafbfc;border:1px solid #eee;border-radius:6px;padding:10px;margin:8px 0 0">'
                   +html.escape("\n".join(_rlines))+'</pre></details>')
            out=out.replace("<main>","<main>"+_rblk,1)
        _pairs=[x for x in ((lab.get("supervised") or {}).get("pairs") or []) if x]
        if _pairs:
            _td="<td dir=auto style='padding:6px 8px;border-bottom:1px solid #eee'>"
            _rows="".join("<tr>"+_td+html.escape(str(x.get("line") or ""))+"</td>"+_td+html.escape(str(x.get("reread") or "—"))+"</td>"
                          +_td+html.escape(("نعم "+str(x.get("box")) if x.get("box") else "لا"))+"</td>"
                          +_td+html.escape(str(x.get("result") or "—"))+"</td></tr>" for x in _pairs)
            _dhead="تشخيص: كل سطر معلَّم وإعادة قراءة جزئه (%d)"%len(_pairs)
            _sv2=(lab.get("supervised") or {})
            _dnote=("السطر = اللي القراءة الأولى رجّعته. إعادة القراءة = اللي رجع من قراءة الجزء ده لوحده مكبَّر. صندوق = هل اتلقى للسطر مكان على الصورة (%s صندوق من %s). النتيجة: same = رجع زي ما هو فالسطر زي ما قراه القارئ، repaired = اتصلح، unresolved:<سبب> = السطر ما اتثبتش فالتطبيق بيقف ويطلب صورة أفضل."%(int(_sv2.get("geometry") or 0),_sv2.get("geometry_source") or "-"))
            _dblk=('<details class="card" style="margin-top:16px"><summary style="cursor:pointer;font-weight:700">'+_dhead+'</summary>'
                   '<p class=note style="margin:8px 0 0">'+html.escape(_dnote)+'</p>'
                   '<table style="width:100%;border-collapse:collapse;margin-top:8px;font-size:14px"><thead><tr>'
                   '<th style="text-align:start;padding:6px 8px">السطر المعلَّم</th><th style="text-align:start;padding:6px 8px">إعادة قراءة الجزء</th>'
                   '<th style="text-align:start;padding:6px 8px">صندوق</th><th style="text-align:start;padding:6px 8px">النتيجة</th>'
                   '</tr></thead><tbody>'+_rows+'</tbody></table></details>')
            out=out.replace("<main>","<main>"+_dblk,1)
    except Exception: pass

    if pp or cu:
        hd="<h3>"+T("all",L0)+"</h3>"
        out=out.replace(hd,pp+cu+hd,1)
    if stk:
        try:
            _ck=sticker.checks_card(stk,L0)
            if _ck: out=out.replace("<main>","<main>"+_ck,1)
        except Exception: pass
    return out
def _err_page(h,p,bullets=(),extra=""):
    return render_template_string("""<!doctype html><html lang="{{L}}" dir="{{D}}"><meta charset=utf-8><meta name=viewport content="width=device-width"><style>{{css|safe}}</style>
<main><div class=card><h3>{{h}}</h3><p>{{p}}</p>{% if extra %}<p style="font-weight:700">{{extra}}</p>{% endif %}
<ul style="line-height:2;padding-inline-start:20px;margin:10px 0">{% for b in bullets %}<li>{{b}}</li>{% endfor %}</ul>
<div style="display:flex;gap:10px;margin-top:16px;flex-wrap:wrap"><a class=btn href="/">{{again}}</a><button style="background:#555" onclick="history.back()">{{back}}</button></div></div></main></html>""",
h=h,p=p,extra=extra,bullets=list(bullets),again=T("again"),back=T("back"),**ctx())
def _gate_page(codes,reader=""):
    """The retake page: what is wrong with the photo and exactly what to do, in his own words. The reader line
    goes under it, so a stop still says which passes ran and what was sent - a stop that hides its own evidence
    cannot be diagnosed from the outside."""
    L0=lang()
    got=supervisor.gate_page_text(codes,L0)
    if not got: return _err_page(T("err"),T("badtype_lab"))
    head,lines=got
    _b=list(lines[1:] or [T("sm_b3")])
    if reader: _b=_b+[("تقني: " if L0=="ar" else "technical: ")+reader]
    return _err_page(head,lines[0] if lines else "",_b)

def _no_text_page(slot,name=""):
    sl=T("slot_spec") if slot=="spec" else T("slot_label")
    return _err_page(T("ex_h"),T("ex_p").replace("{slot}",sl).replace("{f}",html.escape(name or sl)))
def _spec_empty_page():
    return _err_page(T("sp_none_h"),T("sp_none_p"),[T("sp_none_b1"),T("sp_none_b2"),T("sp_none_b3")])
def _reader_busy_page(secs=0):
    """When the daily budget is what ran out, a per-minute retry hint from the provider is not the reset:
    say the budget is spent and, when the provider did not give a day-scale time, say the time is unknown."""
    try: secs=float(secs or 0)
    except Exception: secs=0.0
    day=(getattr(hosted,"LAST_LIMIT","")=="day")
    if secs>0:
        # The provider said when its budget comes back. Say it, whatever its size: a daily limit that frees
        # in eight minutes is still the time he can check again.
        try: m=max(1,int(round(secs/60.0)))
        except Exception: m=1
        extra=T("rb_back").replace("{m}",str(m))
    elif day:
        extra=T("rb_day_unknown")
    else:
        extra=""
    two=len(hosted.providers())>1
    h=T("rb_h2") if two else T("rb_h"); p=T("rb_p2") if two else T("rb_p")
    return _err_page(h,p,[T("rb_b1"),T("rb_b2")],extra=extra)
def _cu_page(st,note="",ok=False):
    """Show the result he already had, unchanged, with one line about the close-up. Never an error page."""
    try:
        pre=_cu_pre(st)
        h=run_report(None,pre["spec"],None,None,names=pre.get("nm") or {},pre=pre)
        if note:
            cls="card" if ok else "warn"
            box='<div class=%s style="margin-top:12px">%s</div>'%(cls,html.escape(note))
            h=h.replace("<main>","<main>"+box,1)
        return h
    except Exception:
        return _err_page(T("err"),html.escape(note or ""),())

def _closeup_check():
    """One extra photo of just the tail, read on its own and folded into the reading already shown.
    Any problem here leaves the previous result standing: this step can never fail a check."""
    ar=(lang()!="en")
    try:
        st=ser.loads(request.form.get("cu_state",""),salt=CU_SALT,max_age=7*24*3600)
    except Exception:
        st=None
    if not st:
        return _err_page(("\u0627\u0646\u062a\u0647\u062a \u0635\u0644\u0627\u062d\u064a\u0629 \u0627\u0644\u0635\u0641\u062d\u0629" if ar else "This page has expired"),
                         ("\u0627\u0639\u0645\u0644 \u0627\u0644\u0641\u062d\u0635 \u0645\u0646 \u062c\u062f\u064a\u062f \u0645\u0646 \u0627\u0644\u0635\u0641\u062d\u0629 \u0627\u0644\u0631\u0626\u064a\u0633\u064a\u0629." if ar else "Run the check again from the home page"),()),400
    d=tempfile.mkdtemp()
    try:
        pre=_cu_pre(st); spec=pre["spec"]
        f=request.files.get("closeup") or request.files.get("closeup_cam")
        if not (f and f.filename):
            return _cu_page(st,("\u0645\u0641\u064a\u0634 \u0635\u0648\u0631\u0629 \u0648\u0635\u0644\u062a\u060c \u0627\u0644\u0646\u062a\u064a\u062c\u0629 \u0632\u064a \u0645\u0627 \u0647\u064a." if ar else "No photo arrived, the result is unchanged."))
        ext=os.path.splitext(f.filename)[1].lower() or ".jpg"
        if ext not in LABEL_ANY:
            return _cu_page(st,("\u0627\u0644\u0645\u0644\u0641 \u0645\u0634 \u0635\u0648\u0631\u0629\u060c \u0627\u0644\u0646\u062a\u064a\u062c\u0629 \u0632\u064a \u0645\u0627 \u0647\u064a." if ar else "That file is not a photo, the result is unchanged."))
        p=os.path.join(d,"closeup"+ext); f.save(p)
        bad=("\u0645\u0634 \u0642\u0627\u062f\u0631 \u0623\u0642\u0631\u0623 \u0635\u0648\u0631\u0629 \u0627\u0644\u0642\u0631\u064a\u0628 \u062f\u0644\u0648\u0642\u062a\u064a\u060c \u0627\u0644\u0646\u062a\u064a\u062c\u0629 \u0632\u064a \u0645\u0627 \u0647\u064a." if ar else "I could not read the close-up just now, the result is unchanged.")
        try:
            lab2=_cached_read(p,spec)
            if _read_score(lab2)<=0: raise RuntimeError("empty")
            lab3=_merge_lab(pre["lab"],lab2,spec)
        except Exception:
            return _cu_page(st,bad)
        try: lab3["spec_missing"]=_missing_from_spec(lab3,spec)
        except Exception: pass
        try: lab3["reads"]=int((pre["lab"] or {}).get("reads") or 1)+1
        except Exception: pass
        lab3["reader"]=((pre["lab"] or {}).get("reader") or "")+(" \u00b7 +1 \u0642\u0631\u0627\u0621\u0629 \u0642\u0631\u064a\u0628\u0629" if ar else " \u00b7 +1 close-up read")
        try:
            shown=_upright(p); data=base64.b64encode(open(shown,"rb").read()).decode()
            mime="image/png" if shown.endswith(".png") else "image/jpeg"
            limg='<img src="data:%s;base64,%s">'%(mime,data)
        except Exception:
            limg=pre.get("img") or ""
        st2={"s":_cu_spec(spec),"l":lab3,"n":pre.get("nm") or {},"img":limg}
        return _cu_page(st2,("\u0642\u0631\u0623\u062a \u0635\u0648\u0631\u0629 \u0627\u0644\u0642\u0631\u064a\u0628 \u0648\u0636\u0645\u0651\u062a\u0647\u0627 \u0644\u0644\u0646\u062a\u064a\u062c\u0629." if ar else "I read the close-up and folded it into the result."),ok=True)
    finally:
        import shutil; shutil.rmtree(d,ignore_errors=True)

@app.route("/check",methods=["POST"])
def check():
    try: _PROBE["calls"]=0            # the count is per check, not per warm instance
    except Exception: pass
    try:
        _rq=(request.args.get("reader") or request.form.get("reader") or "").strip().lower()
        # the reader choice belongs to this request only: a warm instance must never keep serving the last
        # caller's reader, so it is set to that reader or cleared on every check
        hosted.FORCE_READER=_rq if _rq in getattr(hosted,"PROVIDERS",{}) else ""
    except Exception: pass
    if request.form.get("cu_state"):
        return _closeup_check()
    if request.form.get("product_id"):
        return check_product_fn(request.form["product_id"])
    d=tempfile.mkdtemp(); paths={}; nm={}
    try:
        up={}
        for k in ("spec","label"):
            f=request.files.get(k)
            if not (f and f.filename): f=request.files.get(k+"_cam")
            up[k]=f
        if not (up["spec"] and up["spec"].filename): raise ValueError(T("qp_none"))
        if not (up["label"] and up["label"].filename): raise ValueError(T("qp_none"))
        for k in ("spec","label"):
            f=up[k]; ext=os.path.splitext(f.filename)[1].lower() or ".bin"; paths[k]=f"{d}/{k}{ext}"; f.save(paths[k]); nm[k]=f.filename
        for k in ("spec_orig","label_orig"):
            f=request.files.get(k)
            if f and f.filename:
                ext=os.path.splitext(f.filename)[1].lower() or ".bin"; paths[k]=f"{d}/{k}{ext}"; f.save(paths[k])
        _sa=paths.get("spec_orig") or paths["spec"]; _la=paths.get("label_orig") or paths["label"]
        if _same_file(_sa,_la) or _same_picture(_sa,_la):
            _ck=""
            try:
                if _sa.lower().endswith(_IMG_EXT):
                    _sd=sticker.side_cached(_sa)
                    if _sd: _ck=sticker.checks_card({"label":_sd},ctx().get("L") or "ar")
            except Exception: _ck=""
            return _same_page(_sa,_la,(ctx().get("L") or "ar"),checks=_ck),200      # one document in both slots: nothing to compare
        srows=None
        if not paths["spec"].lower().endswith((".jpg",".jpeg",".png",".webp",".bmp",".gif",".tif",".tiff",".xlsx",".xlsm",".csv",".txt",".docx",".pdf")): raise ValueError(T("badtype_spec"))
        if not paths["label"].lower().endswith(LABEL_ANY): raise ValueError(T("badtype_lab"))
        extra_paths=[]
        for _i,_f in enumerate([x for x in (request.files.getlist("label_extra") or []) if x and x.filename][:4]):
            _e=os.path.splitext(_f.filename)[1].lower() or ".jpg"
            if _e not in LABEL_ANY: continue
            _p="%s/label_extra%d%s"%(d,_i,_e); _f.save(_p); extra_paths.append(_p)
        _lw=0
        if paths["label"].lower().endswith(_IMG_EXT):
            try:
                from PIL import Image as _Im
                _lw=_Im.open(paths["label"]).size[0]
            except Exception: _lw=0
        _small=bool(_lw and _lw<SMALL_PX and not extra_paths)   # read it anyway: only a photo that gives nothing back is sent to the retake page
        # A picture in either slot is first asked what it is. A shop price/weight sticker is read as data
        # on the side it was given, exactly like a label or a spec sheet: it needs no section of its own.
        stk={}
        _both=all(paths[_k].lower().endswith(_IMG_EXT) for _k in ("spec","label"))
        _g=None
        if _both:
            try: _g=(anyfields.g_side_cached(paths["spec"]),anyfields.g_side_cached(paths["label"],extra_paths[0] if extra_paths else None))
            except (hosted.RateWait,hosted.Busy): raise
            except Exception: _g=None
        if _g and anyfields.g_ok_count(_g[0])>=2 and anyfields.g_ok_count(_g[1])>=2:
            stk={"spec":_g[0],"label":_g[1]}
        for _k in ("spec","label"):
            if paths[_k].lower().endswith(_IMG_EXT) and not stk.get(_k):
                if _k=="label" and paths.get("spec","").lower().endswith(".txt"):
                    from checker import plain_reference_rows
                    if plain_reference_rows(open(paths["spec"],encoding="utf-8-sig").read()): continue
                try: stk[_k]=sticker.side_cached(paths[_k], extra_paths[0] if (_k=="label" and extra_paths) else None)
                except (hosted.RateWait,hosted.Busy): raise
                except Exception: stk[_k]=None
        if paths["spec"].lower().endswith(_IMG_EXT) and stk.get("spec"):
            _sr,_su=(anyfields.g_spec_of if stk["spec"].get("kind")=="generic" else sticker.spec_of)(stk["spec"])
            spec,_so=_spec_from_rows(_sr); spec["unclear_fields"]=_su; srows=None
        elif paths["spec"].lower().endswith(_IMG_EXT):
            _why,_w,_h=_clarity(paths["spec"])
            if _why: return _err_page(*_rej(_why,"spec",_w)),400
            # A spec sheet photographed on paper is read as a table first: Azure returns every printed line and
            # each one is placed by the header it prints, so his own field names survive (Storage, Address,
            # Registration No). The generic written-reference read is the fallback, for a sheet that is not a table.
            try:
                spec,srows=read_spec_image(paths["spec"])
                if len(spec.get("fields") or [])<2 and not (spec.get("ingredients") or []): raise SpecEmpty("thin")
            except SpecEmpty:
                spec=read_spec_any(paths["spec"]); srows=None
        elif paths["spec"].lower().endswith(".pdf"):
            try: spec=parse_spec(paths["spec"])
            except ValueError as pe:
                if "No table found" not in str(pe): raise
                paths["spec"]=_pdf_to_img(paths["spec"])
                _sread=paths.get("spec_orig") or paths["spec"]
                try:
                    if not str(_sread).lower().endswith(_IMG_EXT): _sread=paths["spec"]
                    elif os.path.getsize(_sread)>LABEL_READ_CAP: _sread=paths["spec"]
                except Exception: _sread=paths["spec"]
                try: spec,srows=read_spec_image(_sread)
                except SpecEmpty: spec,srows=read_spec_any(_sread),None
        else: spec=parse_spec(paths["spec"])
        if paths["spec"].lower().endswith(_IMG_EXT):
            spec=_retry_unclear_spec(paths["spec"],spec)      # a photographed table gets the same second look
        if srows and paths["spec"].lower().endswith((".jpg",".jpeg",".png",".webp",".bmp",".gif",".tif",".tiff")): spec_store(paths["spec"],srows)
        sa=paths.get("spec_orig") or paths["spec"]; la=paths.get("label_orig") or paths["label"]
        # The page sends the file he picked as label_orig, and a shrunken copy as the preview. The reader reads
        # the file he picked: the shrunken copy loses small print, and a line that was never in the pixels cannot
        # be recovered afterwards. The preview stays the small copy so the page does not carry a phone photo twice.
        _lread=paths.get("label_orig") or paths["label"]
        try:
            if not str(_lread).lower().endswith(_IMG_EXT): _lread=paths["label"]
            elif os.path.getsize(_lread)>LABEL_READ_CAP: _lread=paths["label"]
        except Exception:
            _lread=paths["label"]
        if str(_lread).lower().endswith(_IMG_EXT) and not (stk.get("label")):
            # The photo itself is judged before anything is read from it: a tilted, blurred, glared, shadowed,
            # too-far or cut-off photo is sent back for a retake instead of being read and judged.
            try: _pg=supervisor.photo_gate(_lread)
            except Exception: _pg=[]
            if _pg: raise PhotoGate(_pg)
        same=_same_file(sa,la) or _same_picture(sa,la)
        pre=None
        if extra_paths and not stk.get("label") and not spec.get("plain_reference"):
            lab0=_cached_read(paths["label"],spec)
            if _empty_reading(lab0): raise RuntimeError(T("lab_empty"))
            _got=1
            for _p in extra_paths:
                try:
                    _lx=_cached_read(_p,spec)
                    if _read_score(_lx)>0:
                        lab0=_merge_lab(lab0,_lx,spec); _got+=1
                except Exception: pass
            try: lab0["spec_missing"]=_missing_from_spec(lab0,spec)
            except Exception: pass
            lab0["reads"]=_got
            try:
                if "reads:" not in (lab0.get("reader") or ""): lab0["reader"]=(lab0.get("reader") or "")+" · reads: %d"%_got
            except Exception: pass
            try:
                _shown=_upright(paths["label"]); _data=base64.b64encode(open(_shown,"rb").read()).decode()
                _mime="image/png" if _shown.endswith(".png") else "image/jpeg"
                _limg='<img src="data:%s;base64,%s">'%(_mime,_data)
            except Exception: _limg=""
            pre={"lab":lab0,"img":_limg}
        elif stk.get("label"):
            lab0=(anyfields.g_lab_of if stk["label"].get("kind")=="generic" else sticker.lab_of)(stk["label"])
            if _empty_reading(lab0): raise RuntimeError(T("lab_empty"))
            try:
                _shown=_upright(paths["label"]); _data=base64.b64encode(open(_shown,"rb").read()).decode()
                _mime="image/png" if _shown.endswith(".png") else "image/jpeg"
                _limg='<img src="data:%s;base64,%s">'%(_mime,_data)
            except Exception: _limg=""
            pre={"lab":lab0,"img":_limg}
        try:
            out=run_report(_lread,spec,srows,sdata_for(paths,srows),extra={"photo_closeups":extra_paths},same_file=same,spec_path=paths["spec"],names=nm,pre=pre,small_w=_lw or 0,stk=stk,preview_path=paths["label"])
        except RuntimeError as _empty:
            if _small and str(_empty)==T("lab_empty"):
                return _err_page(T("sm_h"),T("sm_p").replace("{w}",str(_lw)),[T("sm_b1"),T("sm_b2"),T("sm_b3")]),200
            raise
        if same: out=out.replace("<main>","<main>"+_same_card((ctx().get("L") or "ar")),1)
        if request.form.get("save_product") and (request.form.get("save_name") or "").strip():
            try:
                pid,probs=sidebar_save(request.form["save_name"],request.form.get("save_code",""),up["spec"],up["label"])
                nm=html.escape(request.form["save_name"].strip()[:120])
                b=f'<div class="saved noprint"><b>{T("qs_ok")}: {nm}</b> <a class=btn href="/p/{pid}">{T("qs_open")}</a>'+("".join(f"<br><small>{html.escape(x)}</small>" for x in probs))+'</div>'
            except Exception as e:
                b=f'<div class=warn>{T("qs_bad")} {html.escape(str(e)[:200])}</div>'
            out=out.replace("<main>","<main>"+b,1)
        return out
    except Exception as e:
        _m=str(e)
        if any(c in _m for c in ("returned 4","returned 5","UNAVAILABLE","high demand","API key","quota","exceeded","No reader key","No reader available","timed out","Timeout","timed-out","Connection","generativelanguage","HTTPSConnectionPool","ConnectionError","ReadTimeout")):
            return _reader_busy_page(0),400
        if isinstance(e,PhotoGate): return _gate_page(e.codes,getattr(e,"reader","")),200
        if isinstance(e,SpecEmpty): return _spec_empty_page(),400
        if isinstance(e,EmptyExtract): return _no_text_page(e.slot,(nm or {}).get(e.slot) or ""),400
        if isinstance(e,hosted.RateWait): return _reader_busy_page(getattr(e,"secs",0)),400
        if isinstance(e,hosted.Busy): return _reader_busy_page(0),400
        return render_template_string("<!doctype html><html lang='{{L}}' dir='{{D}}'><meta charset=utf-8><meta name=viewport content='width=device-width'><style>{{css|safe}}</style><main><div class=card><h3>{{T('err')}}</h3><p dir=ltr>{{e}}</p><a class=btn href=/>{{T('back')}}</a></div></main>",e=str(e)[:300],**ctx()),400
    finally:
        import shutil; shutil.rmtree(d,ignore_errors=True)
@app.route("/export",methods=["POST"])
def export():
    import openpyxl; from openpyxl.styles import PatternFill,Font
    rows=json.loads(request.form["rows"]); wb=openpyxl.Workbook(); ws=wb.active; L=request.form.get("ui","ar"); L=L if L in ("ar","en") else "ar"; ws.title=T("sheet",L)
    if L=="ar": ws.sheet_view.rightToLeft=True
    ws.append(list(TX["xh"][1 if L=="ar" else 0])+[T("evd",L)])
    for r in rows:
        ws.append([tfield(r["field"],L),_lg(r["lang"],L),r["spec"],T("unclear",L) if r["status"]=="Unreadable" else r["label"],st_disp(r["status"],L),tn(r["note"],L),tn(r["fix"],L),((T("ev2" if r.get("ev")=="double" else "ev1",L) if r.get("ev") else ""))])
        ws.cell(ws.max_row,5).fill=PatternFill("solid",fgColor=COL[r["status"]].lstrip("#")); ws.cell(ws.max_row,5).font=Font(color="FFFFFF",bold=True)
    b=io.BytesIO(); wb.save(b); b.seek(0); return send_file(b,as_attachment=True,download_name="label_check.xlsx")
@app.route("/sticker")
def sticker_form():
    return sticker.form_page(CSS, ctx().get("L") or "ar", BUILD)

@app.route("/sticker/check",methods=["POST"])
def sticker_check():
    L=ctx().get("L") or "ar"; d=tempfile.mkdtemp()
    try:
        f=request.files.get("sticker") or request.files.get("sticker_cam")
        if not (f and f.filename): raise ValueError("upload a photo / ارفع صورة الملصق")
        ext=os.path.splitext(f.filename)[1].lower() or ".jpg"
        p=d+"/sticker"+ext; f.save(p)
        cup=None
        cu=request.files.get("closeup")
        if cu and cu.filename:
            cup=d+"/closeup"+(os.path.splitext(cu.filename)[1].lower() or ".jpg"); cu.save(cup)
        r=sticker.read(p,cup)
        data=sticker.judge(r)
        ref=request.form.get("ref","") or ""
        refrows=sticker.compare_ref(data["rows"],ref,data["ing_agreed"]) if ref.strip() else None
        return sticker.page(CSS,L,BUILD,data,sticker._uri(r["im"]),sticker._uri(r["crop"],1100),refrows)
    except (hosted.RateWait,hosted.Busy):
        return render_template_string("<!doctype html><html lang='{{L}}' dir='{{D}}'><meta charset=utf-8><meta name=viewport content='width=device-width'><style>{{css|safe}}</style><main><div class=card><h3>{{T('err')}}</h3><p>{{m}}</p><a class=btn href=/sticker>{{b}}</a></div></main>",m=sticker._t("noread",L),b=sticker._t("again",L),**ctx()),400
    except Exception as e:
        return render_template_string("<!doctype html><html lang='{{L}}' dir='{{D}}'><meta charset=utf-8><meta name=viewport content='width=device-width'><style>{{css|safe}}</style><main><div class=card><h3>{{T('err')}}</h3><p dir=auto>{{e}}</p><a class=btn href=/sticker>{{b}}</a></div></main>",e=str(e)[:300],b=sticker._t("again",L),**ctx()),400
    finally:
        import shutil; shutil.rmtree(d,ignore_errors=True)

import library
library.register(app,globals())
sidebar_save=globals()["save_quick"]; check_product_fn=globals()["check_product"]; depts_of=globals()["depts_of"]
