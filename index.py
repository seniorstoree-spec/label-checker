import os, io, json, uuid, base64, hmac, html, time, tempfile
from flask import Flask, request, render_template_string, redirect, make_response, send_file, abort
from itsdangerous import URLSafeTimedSerializer, BadSignature
from checker import parse_spec, compare, ref_warning, to_image, label_input, LABEL_ANY, parse_label_file, has_field, EmptyExtract
import hosted
app=Flask(__name__)
BUILD=os.environ.get("APP_BUILD","2026-12-10h")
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
COL={"Match":"#2e7d32","Different":"#c62828","Missing":"#ef6c00","Unreadable":"#6a1b9a","Spelling":"#0e7490","Reference":"#546e7a"}
CSS="""body{font-family:'Noto Sans','Noto Sans Arabic',Arial,sans-serif;margin:0;background:#f4f5f7;color:#222}header{background:#1a3a5c;color:#fff;padding:16px 28px}
main{padding:22px 28px;max-width:1250px;margin:auto}.card{background:#fff;border-radius:10px;padding:18px;box-shadow:0 1px 4px #0002;margin-bottom:16px}
label{display:block;font-weight:600;margin:12px 0 4px}input[type=file],input[type=password]{width:100%;padding:8px;border:1px solid #bbb;border-radius:6px;background:#fafafa;box-sizing:border-box}
button,.btn{background:#1a3a5c;color:#fff;border:0;padding:10px 22px;border-radius:6px;font-size:15px;cursor:pointer;text-decoration:none;display:inline-block}
.pill{color:#fff;padding:2px 10px;border-radius:12px;font-size:12px;font-weight:700;white-space:nowrap}.sum span{display:inline-block;margin-inline-end:8px;margin-bottom:8px;padding:6px 14px;border-radius:20px;color:#fff;font-weight:600}
table{border-collapse:collapse;width:100%;background:#fff;font-size:14px}th,td{padding:7px 9px;border-bottom:1px solid #e3e3e3;text-align:start;vertical-align:top}th{background:#eef1f5}
.rtl{direction:rtl;text-align:right}.ltr{direction:ltr;text-align:left}.sw{float:inline-end;color:#fff;text-decoration:underline;font-size:14px}.lang{color:#777;font-size:12px}.warn{background:#fff8e1;border-inline-start:4px solid #f9a825;padding:8px 12px;font-size:13px;margin:12px 0}
.note{font-size:13px}.dref{background:#ffcdd2;color:#b71c1c;font-weight:700;border-radius:3px;padding:0 2px}.dlab{background:#bbdefb;color:#0d47a1;font-weight:700;border-radius:3px;padding:0 2px}.hleg{font-size:12px;color:#555;margin:8px 0 0}img{max-width:430px;border-radius:6px}.top{display:flex;gap:24px;align-items:flex-start;flex-wrap:wrap}small{color:#666}.gtag{font-size:11px;color:#6a1b9a;font-weight:700}.qc-cam{background:#2e7d32;margin-top:8px;font-size:14px;padding:8px 16px}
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
"hosted":("Hosted vision model","نموذج رؤية مستضاف"),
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
ST_AR={"Match":"مطابق","Different":"مختلف","Missing":"غير موجود","Unreadable":"غير واضح","Reference":"مرجع فقط","Spelling":"فروق إملائية"}
ST_EN={"Match":"Match","Different":"Different","Missing":"Missing","Unreadable":"Unclear","Spelling":"Spelling difference","Reference":"Reference only"}
def st_disp(k,L=None):
    L=L or lang()
    return ST_AR.get(k,k) if L=="ar" else ST_EN.get(k,k)
LG_AR={"en":"EN","ar":"ع"}
def lang():
    l=request.cookies.get("ui","ar"); return l if l in ("ar","en") else "ar"
def T(k,L=None):
    L=L or lang(); v=TX[k]; return v[1] if L=="ar" else v[0]
# field names he types in his own sheet, shown in Arabic on the Arabic page. A name with no entry stays exactly as he
# typed it. Only the label changes: the value, the matching and the comparison all keep his own name.
_FN_AR={"productname":"الاسم","product":"الاسم","ingredients":"المكونات","ingredient":"المكونات",
"allergens":"مسببات الحساسية","allergen":"مسببات الحساسية","standard":"المواصفة","standardno":"المواصفة","specification":"المواصفة",
"origin":"بلد المنشأ","countryoforigin":"بلد المنشأ","madein":"بلد المنشأ",
"shelflife":"مدة الصلاحية","piecesperbox":"عدد القطع","pieces":"عدد القطع","barcode":"الباركود","netweight":"الوزن الصافي","netcontent":"الوزن الصافي",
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
(r"^spelling only \(reference/label\): (.*)$",lambda m,L=None:"فروق إملائية فقط (المواصفة/الملصق): "+m.group(1)),
(r"^spelling differences: (.*)$",lambda m,L=None:"فروق إملائية: "+m.group(1)),
(r"^the label line could not be read, so it was not compared$",lambda m,L=None:"سطر الملصق لم يُقرأ، فلم تتم مقارنته"),
(r"^the spec line could not be read clearly, so it was not compared$",lambda m,L=None:"سطر المواصفات لم يُقرأ بوضوح، فلم تتم مقارنته"),
(r"^Upload the label again, or a sharper photo of this line$",lambda m,L=None:"ارفع الملصق مرة أخرى، أو صورة أوضح لهذا السطر"),
(r"^Upload the spec again, or the original Excel/CSV/PDF$",lambda m,L=None:"ارفع المواصفات مرة أخرى، أو الملف الأصلي Excel/CSV/PDF"),
(r"^Not found on label$",lambda m,L=None:"غير موجود على الملصق"),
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
Return ONLY JSON: {"rows": [{"field": str, "en": str, "ar": str, "conf": 0-1}]}"""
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
        out.append({"field":f,"en":en,"ar":ar,"conf":c})
    return _dedupe_rows(out)
def _fkey(f):
    """Field-name key for spotting the same cell emitted twice in one read."""
    t=(f or "").strip().lower().rstrip(":").strip()
    return "".join(t.split())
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
class SpecEmpty(ValueError):
    """The spec read produced no rows at all: that needs its own page, not a one-line error."""
def _spec_from_rows(out):
    if not out: raise SpecEmpty("no spec rows")
    scal,ing=[],[]
    for x in out:
        if x["field"].lower().startswith("ingredient"): ing.append({"en":x["en"],"ar":x["ar"]})
        else: scal.append((x["field"],x["en"],x["ar"]))
    return {"fields":scal,"ingredients":ing},out
def read_spec_pass(path, done=0, last=None, limit=10, nowait=False):
    """One part of a long spec table. Returns (rows, more, total). Raises hosted.RateWait when nowait and the free tier is busy; ValueError('SHRINK') when the reply was cut off."""
    ps=hosted.providers()
    if not ps: raise RuntimeError("No reader key configured")
    mime=_mt.guess_type(path)[0] or "image/jpeg"
    b64=base64.b64encode(open(path,"rb").read()).decode()
    where=("Start from the first data row." if not done else ("You already transcribed the first %d data rows. The last row you gave was named \"%s\". Start this part by repeating that exact row, then continue with every row after it in table order, skipping none."%(done,(last or [""])[-1])))
    prompt=SPEC_PROMPT.split("Return ONLY JSON")[0]+SPEC_PASS_ADD%(limit+1,where)
    ch=None; mx=0.0
    for i,p in enumerate(ps):
        url,keyenv,modelenv,default=hosted.PROVIDERS[p]; model=os.environ.get(modelenv,default)
        body={"model":model,"temperature":0,"response_format":{"type":"json_object"},"max_tokens":max(hosted.MAX_OUT,4000),
              "messages":[{"role":"user","content":[{"type":"text","text":prompt},{"type":"image_url","image_url":{"url":f"data:{mime};base64,{b64}"}}]}]}
        if p=="groq": body["reasoning_effort"]="none"
        try:
            ch=hosted._post(url,os.environ[keyenv],body,p,nowait=nowait)["choices"][0]
            break
        except (hosted.Busy,hosted.RateWait,RuntimeError) as ex:
            if isinstance(ex,hosted.RateWait): mx=max(mx,float(getattr(ex,"secs",0) or 0))
            if i+1<len(ps): continue
            if mx: raise hosted.RateWait(mx)
            raise hosted.Busy(hosted.busy_msg())
    if ch is None: raise RuntimeError("No reader available")
    if (ch.get("finish_reason") or "")=="length": raise ValueError("SHRINK")
    m=_re.search(r"\{.*\}",ch["message"]["content"],_re.S)
    try: d=json.loads(m.group(0))
    except Exception: raise ValueError("تعذرت قراءة جدول المواصفات من الصورة. استخدم صورة أوضح أو ملف Excel أو CSV. / Could not read the spec table from the image.")
    try: total=int(d.get("total_rows") or 0)
    except Exception: total=0
    return _clean_rows(d.get("rows",[])), bool(d.get("more")), total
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
def read_spec_text(text):
    """The pasted sheet goes through the same reader a spec photo goes through, so a paste is read, not pattern-matched."""
    ps=hosted.providers()
    if not ps: raise RuntimeError("No reader key configured")
    ch=None; mx=0.0
    for i,p in enumerate(ps):
        url,keyenv,modelenv,default=hosted.PROVIDERS[p]; model=os.environ.get(modelenv,default)
        body={"model":model,"temperature":0,"response_format":{"type":"json_object"},"max_tokens":max(hosted.MAX_OUT,4000),
              "messages":[{"role":"user","content":[{"type":"text","text":SPEC_TEXT_PROMPT+"\n\nThe sheet, pasted by the user:\n\n"+text[:20000]}]}]}
        if p=="groq": body["reasoning_effort"]="none"
        try:
            ch=hosted._post(url,os.environ[keyenv],body,p)["choices"][0]; break
        except (hosted.Busy,hosted.RateWait,RuntimeError) as ex:
            if isinstance(ex,hosted.RateWait): mx=max(mx,float(getattr(ex,"secs",0) or 0))
            if i+1<len(ps): continue
            if mx: raise hosted.RateWait(mx)
            raise hosted.Busy(hosted.busy_msg())
    if ch is None: raise RuntimeError("No reader available")
    m=_re.search(r"\{.*\}",ch["message"]["content"],_re.S)
    if not m: raise ValueError("no json")
    d=json.loads(m.group(0))
    return _fill_origin(_cover_paste(_merge_read_rows(d.get("rows",[])),text),text)
REF_FIELDS=[("Product Name","",""),("Allergens","",""),("Standard","",""),("Origin","",""),
            ("Shelf Life","",""),("Pieces per box","",""),("Barcode","",""),("Net Weight","",""),
            ("Production Date","",""),("Expiry Date","","")]
def read_spec_any(path):
    """Any written reference, not only a three-column table: a photo, a scan, a printed sheet, a label.
    The same reader that reads a label pulls the fields out of it, so the spec slot never fails just
    because the reference is not laid out as Field / English / Arabic."""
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
    if not rows: raise SpecEmpty("no spec rows")
    return _spec_from_rows(rows)[0]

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
    rows=_dedupe_rows(rows)
    spec_store(path,rows)
    rows,c,w,h=_cap_rows(rows,path)
    return _spec_from_rows(rows)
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
        except hosted.RateWait as w: return json.dumps({"wait":w.secs,"why":hosted.LAST_LIMIT,"reset":hosted.LAST_RESET}),200,{"Content-Type":"application/json"}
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
HOME="""<!doctype html><html lang="{{L}}" dir="{{D}}"><meta charset=utf-8><meta name=viewport content="width=device-width"><style>{{css|safe}}</style><header><a class="sw noprint" href="/lang?l={{OL}}">{{OLN}}</a><b>{{T("title")}}</b> <small style="color:#ffd54f;font-weight:700">{{B}}</small> &nbsp; <a href="/library" class=noprint style="color:#fff;font-size:14px;text-decoration:underline">{{T("lib_nav")}}</a></header><div class=layout><aside class=side>{{sb|safe}}</aside><div class=content>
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
const enc=q=>new Promise(r=>c.toBlob(r,'image/jpeg',q));let blob=await enc(0.88);if(blob&&blob.size>2200000)blob=await enc(0.72);if(blob&&blob.size>2200000)blob=await enc(0.55);
if(blob){fd.set(nm,blob,nm+'.jpg');addSent(blob);}return true;}
const keepOrig=x=>!!x&&((x.type||'').indexOf('image/')!==0||x.size<=1200000);let sent=0;const addSent=x=>{if(x&&x.size)sent+=x.size;};
try{const sp0=document.getElementById('sp').files[0],lb0=document.getElementById('lab').files[0];if(sp0&&keepOrig(sp0)){fd.set('spec_orig',sp0,sp0.name||'spec');addSent(sp0);}if(lb0&&keepOrig(lb0)){fd.set('label_orig',lb0,lb0.name||'label');addSent(lb0);}}catch(x){}
const okL=await shrink(document.getElementById('lab'),'label',2000),okS=await shrink(document.getElementById('sp'),'spec',2000);
if(!okL||!okS){document.getElementById('b').disabled=false;s.textContent='';return;}
for(const [ci,nm] of [['spc','spec'],['lbc','label']]){const c=document.getElementById(ci);if(c&&c.files&&c.files[0]){try{if(keepOrig(c.files[0])){fd.set(nm+'_orig',c.files[0],c.files[0].name||nm);addSent(c.files[0]);}}catch(x){}await shrink(c,nm,2000);}}
async function shrinkTo(file,nm){if(!file)return;try{let src=null;try{src=await createImageBitmap(file);}catch(x){}
if(!src)return;const k=Math.min(1,2000/Math.max(src.width,src.height));const c=document.createElement('canvas');c.width=Math.round(src.width*k);c.height=Math.round(src.height*k);const g=c.getContext('2d');g.fillStyle='#fff';g.fillRect(0,0,c.width,c.height);g.drawImage(src,0,0,c.width,c.height);
const enc=q=>new Promise(r=>c.toBlob(r,'image/jpeg',q));let blob=await enc(0.88);if(blob&&blob.size>2200000)blob=await enc(0.72);if(blob&&blob.size>2200000)blob=await enc(0.55);if(blob){fd.append(nm,blob,nm+'.jpg');addSent(blob);}}catch(x){}}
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
def tbl(rows,L="ar"):
    th=TX["th"][1 if L=="ar" else 0]
    o="<table><tr>"+"".join(f"<th>{h}</th>" for h in th)+"</tr>"
    for r in rows:
        ar="rtl" if r["lang"]=="ar" else "ltr"
        lab='<i style="color:#6a1b9a">'+html.escape(T("unclear",L))+"</i>" if r["status"]=="Unreadable" else html.escape(r["label"])
        spc=_hl(r["spec"],r.get("hl_ref"),"dref") if r.get("hl_ref") else html.escape(r["spec"])
        lbc=lab if (r["status"]=="Unreadable" or not r.get("hl_lab")) else _hl(r["label"],r.get("hl_lab"),"dlab")
        o+=f'<tr><td>{html.escape(tfield(r["field"],L))}</td><td class=lang>{(LG_AR[r["lang"]] if L=="ar" else r["lang"].upper())}</td><td class="{ar}">{spc}</td><td class="{ar}">{lbc}</td><td><span class=pill style="background:{COL[r["status"]]}">{st_disp(r["status"],L)}</span></td><td class=note>{html.escape(tn(r["note"],L))}{"<br><b>"+T("sugg",L)+":</b> "+html.escape(tn(r["fix"],L)) if r["fix"] else ""}</td></tr>'
    o+="</table>"
    if any(r.get("hl_ref") or r.get("hl_lab") for r in rows):
        o+='<div class="hleg">'+("الأحمر: كلمات في المواصفة وليست على الملصق &nbsp;·&nbsp; الأزرق: كلمات على الملصق وليست في المواصفة" if L=="ar" else "Red: words in the reference that are not on the label &nbsp;·&nbsp; Blue: words on the label that are not in the reference")+'</div>'
    return o
def sr_html(srows):
    L=lang(); th=TX["sr_h"][1 if L=="ar" else 0]
    o="<table><tr>"+"".join(f"<th>{h}</th>" for h in th)+"</tr>"
    for x in srows:
        c=float(x.get("rawconf",x.get("conf")) or 0)
        tag=('<span class=gtag>'+T("sr_g",L)+"</span>") if c<0.6 else ""
        o+='<tr><td>%s</td><td class=ltr>%s</td><td class=rtl>%s</td><td>%s</td></tr>'%(html.escape(tfield(x.get("field") or "",L)),html.escape(x.get("en") or ""),html.escape(x.get("ar") or ""),tag)
    return o+"</table>"
REP="""<!doctype html><html lang="{{L}}" dir="{{D}}"><meta charset=utf-8><meta name=viewport content="width=device-width"><style>{{css|safe}}</style><header class=noprint><a class="sw noprint" href="/lang?l={{OL}}">{{OLN}}</a><b>{{T("title")}}</b> <small style="color:#ffd54f;font-weight:700">{{B}}</small> &nbsp;
<form method=post action=/export style="display:inline"><input type=hidden name=rows value="{{rj}}"><input type=hidden name=ui value="{{L}}"><button style="background:#2e7d32">{{T("export")}}</button></form>
<button style="background:#555" onclick="print()">{{T("print")}}</button> <a class=btn style="background:#555" href=/>{{T("new")}}</a></header><main>
<div class=top><div class=card><small>{{T("uploaded")}}</small><br>{{img|safe}}</div><div style="flex:1;min-width:320px"><div class="card sum"><b>{{n_issue}} {{T("of")}} {{n}} {{T("need")}}</b> &nbsp;<small>{{T("reader")}}: {{reader}}</small><br><br>
{% for lab,col,c in cnt %}<span style="background:{{col}}">{{lab}}: {{c}}</span>{% endfor %}

{% if ul %}<div class=warn>{{ul}}</div>{% endif %}{% if us %}<div class=warn>{{us}}</div>{% endif %}{% if lr %}<div class=warn style="background:#b71c1c;color:#fff;font-weight:700">{{lr}}</div>{% endif %}</div>
<h3>{{T("attn")}}</h3>{{tbl(issues,L)|safe}}</div></div>{% if refs %}<div class=card style="margin-top:16px"><h3>{{T("lib_ref")}} {{pname}}</h3><div class=top>{% for u in refs %}<img src="{{u}}">{% endfor %}</div></div>{% endif %}{% if srows %}<div class=card style="margin-top:16px"><h3>{{srt}}</h3>{% if lr %}<div class=warn style="background:#b71c1c;color:#fff;font-weight:700">{{lr}}</div>{% endif %}<div class=top>{% if sdata %}<div><small>{{T("sr_img")}}</small><br><img src="{{sdata}}"></div>{% endif %}<div style="flex:1;min-width:320px">{{sr|safe}}</div></div></div>{% endif %}{% if mtext %}<div class=card style="margin-top:16px"><h3>{{T("man_ref_t")}}</h3><pre dir=auto style="white-space:pre-wrap;font-size:14px;line-height:1.7;background:#fafbfc;border:1px solid #eee;border-radius:6px;padding:10px">{{mtext}}</pre></div>{% endif %}<h3>{{T("all")}}</h3>{{tbl(rows,L)|safe}}<script>(function(){const f=document.getElementById('cuf');if(!f)return;
f.addEventListener('submit',async e=>{e.preventDefault();const inp=document.getElementById('cuin'),btn=document.getElementById('cub');const file=inp&&inp.files&&inp.files[0];if(!file)return;btn.disabled=true;
const fd=new FormData(f);let sent=0;
try{let src=null;try{src=await createImageBitmap(file);}catch(x){}
if(!src){src=await new Promise(r=>{const u=URL.createObjectURL(file);const im=new Image();im.onload=()=>{URL.revokeObjectURL(u);r(im);};im.onerror=()=>{URL.revokeObjectURL(u);r(null);};im.src=u;});}
if(src){const w0=src.width||src.naturalWidth,h0=src.height||src.naturalHeight;const k=Math.min(1,2000/Math.max(w0,h0));const c=document.createElement('canvas');c.width=Math.round(w0*k);c.height=Math.round(h0*k);const g=c.getContext('2d');g.fillStyle='#fff';g.fillRect(0,0,c.width,c.height);g.drawImage(src,0,0,c.width,c.height);
const enc=q=>new Promise(r=>c.toBlob(r,'image/jpeg',q));let blob=await enc(0.88);if(blob&&blob.size>2200000)blob=await enc(0.72);if(blob&&blob.size>2200000)blob=await enc(0.55);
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
    return render_template_string(HOME,groups=groups,gj=gj,sb=sidebar_html("quick"),qst=TX["qc_st"][1 if lang()=="ar" else 0],reader=(T("hosted")+" ("+hosted.provider()+")") if hosted.provider() else T("notcfg"),**ctx())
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
def _prep(path):
    """The label as the reader should see it: upright first, then cleaned copies that fight what a phone does to print.
    Returns [(name, path)] in the order they are tried."""
from flask import Flask, request, render_template_string, redirect, make_response, send_file, abort
from itsdangerous import URLSafeTimedSerializer, BadSignature
from checker import parse_spec, compare, ref_warning, to_image, label_input, LABEL_ANY, parse_label_file, has_field, EmptyExtract
import hosted
app=Flask(__name__)
BUILD=os.environ.get("APP_BUILD","2026-12-10i")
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
COL={"Match":"#2e7d32","Different":"#c62828","Missing":"#ef6c00","Unreadable":"#6a1b9a","Spelling":"#0e7490","Reference":"#546e7a"}
CSS="""body{font-family:'Noto Sans','Noto Sans Arabic',Arial,sans-serif;margin:0;background:#f4f5f7;color:#222}header{background:#1a3a5c;color:#fff;padding:16px 28px}
main{padding:22px 28px;max-width:1250px;margin:auto}.card{background:#fff;border-radius:10px;padding:18px;box-shadow:0 1px 4px #0002;margin-bottom:16px}
label{display:block;font-weight:600;margin:12px 0 4px}input[type=file],input[type=password]{width:100%;padding:8px;border:1px solid #bbb;border-radius:6px;background:#fafafa;box-sizing:border-box}
button,.btn{background:#1a3a5c;color:#fff;border:0;padding:10px 22px;border-radius:6px;font-size:15px;cursor:pointer;text-decoration:none;display:inline-block}
.pill{color:#fff;padding:2px 10px;border-radius:12px;font-size:12px;font-weight:700;white-space:nowrap}.sum span{display:inline-block;margin-inline-end:8px;margin-bottom:8px;padding:6px 14px;border-radius:20px;color:#fff;font-weight:600}
table{border-collapse:collapse;width:100%;background:#fff;font-size:14px}th,td{padding:7px 9px;border-bottom:1px solid #e3e3e3;text-align:start;vertical-align:top}th{background:#eef1f5}
.rtl{direction:rtl;text-align:right}.ltr{direction:ltr;text-align:left}.sw{float:inline-end;color:#fff;text-decoration:underline;font-size:14px}.lang{color:#777;font-size:12px}.warn{background:#fff8e1;border-inline-start:4px solid #f9a825;padding:8px 12px;font-size:13px;margin:12px 0}
.note{font-size:13px}.dref{background:#ffcdd2;color:#b71c1c;font-weight:700;border-radius:3px;padding:0 2px}.dlab{background:#bbdefb;color:#0d47a1;font-weight:700;border-radius:3px;padding:0 2px}.hleg{font-size:12px;color:#555;margin:8px 0 0}img{max-width:430px;border-radius:6px}.top{display:flex;gap:24px;align-items:flex-start;flex-wrap:wrap}small{color:#666}.gtag{font-size:11px;color:#6a1b9a;font-weight:700}.qc-cam{background:#2e7d32;margin-top:8px;font-size:14px;padding:8px 16px}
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
"hosted":("Hosted vision model","نموذج رؤية مستضاف"),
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
ST_AR={"Match":"مطابق","Different":"مختلف","Missing":"غير موجود","Unreadable":"غير واضح","Reference":"مرجع فقط","Spelling":"فروق إملائية"}
ST_EN={"Match":"Match","Different":"Different","Missing":"Missing","Unreadable":"Unclear","Spelling":"Spelling difference","Reference":"Reference only"}
def st_disp(k,L=None):
    L=L or lang()
    return ST_AR.get(k,k) if L=="ar" else ST_EN.get(k,k)
LG_AR={"en":"EN","ar":"ع"}
def lang():
    l=request.cookies.get("ui","ar"); return l if l in ("ar","en") else "ar"
def T(k,L=None):
    L=L or lang(); v=TX[k]; return v[1] if L=="ar" else v[0]
# field names he types in his own sheet, shown in Arabic on the Arabic page. A name with no entry stays exactly as he
# typed it. Only the label changes: the value, the matching and the comparison all keep his own name.
_FN_AR={"productname":"الاسم","product":"الاسم","ingredients":"المكونات","ingredient":"المكونات",
"allergens":"مسببات الحساسية","allergen":"مسببات الحساسية","standard":"المواصفة","standardno":"المواصفة","specification":"المواصفة",
"origin":"بلد المنشأ","countryoforigin":"بلد المنشأ","madein":"بلد المنشأ",
"shelflife":"مدة الصلاحية","piecesperbox":"عدد القطع","pieces":"عدد القطع","barcode":"الباركود","netweight":"الوزن الصافي","netcontent":"الوزن الصافي",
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
(r"^spelling only \(reference/label\): (.*)$",lambda m,L=None:"فروق إملائية فقط (المواصفة/الملصق): "+m.group(1)),
(r"^spelling differences: (.*)$",lambda m,L=None:"فروق إملائية: "+m.group(1)),
(r"^the label line could not be read, so it was not compared$",lambda m,L=None:"سطر الملصق لم يُقرأ، فلم تتم مقارنته"),
(r"^the spec line could not be read clearly, so it was not compared$",lambda m,L=None:"سطر المواصفات لم يُقرأ بوضوح، فلم تتم مقارنته"),
(r"^Upload the label again, or a sharper photo of this line$",lambda m,L=None:"ارفع الملصق مرة أخرى، أو صورة أوضح لهذا السطر"),
(r"^Upload the spec again, or the original Excel/CSV/PDF$",lambda m,L=None:"ارفع المواصفات مرة أخرى، أو الملف الأصلي Excel/CSV/PDF"),
(r"^Not found on label$",lambda m,L=None:"غير موجود على الملصق"),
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
Return ONLY JSON: {"rows": [{"field": str, "en": str, "ar": str, "conf": 0-1}]}"""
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
        out.append({"field":f,"en":en,"ar":ar,"conf":c})
    return _dedupe_rows(out)
def _fkey(f):
    """Field-name key for spotting the same cell emitted twice in one read."""
    t=(f or "").strip().lower().rstrip(":").strip()
    return "".join(t.split())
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
class SpecEmpty(ValueError):
    """The spec read produced no rows at all: that needs its own page, not a one-line error."""
def _spec_from_rows(out):
    if not out: raise SpecEmpty("no spec rows")
    scal,ing=[],[]
    for x in out:
        if x["field"].lower().startswith("ingredient"): ing.append({"en":x["en"],"ar":x["ar"]})
        else: scal.append((x["field"],x["en"],x["ar"]))
    return {"fields":scal,"ingredients":ing},out
def read_spec_pass(path, done=0, last=None, limit=10, nowait=False):
    """One part of a long spec table. Returns (rows, more, total). Raises hosted.RateWait when nowait and the free tier is busy; ValueError('SHRINK') when the reply was cut off."""
    ps=hosted.providers()
    if not ps: raise RuntimeError("No reader key configured")
    mime=_mt.guess_type(path)[0] or "image/jpeg"
    b64=base64.b64encode(open(path,"rb").read()).decode()
    where=("Start from the first data row." if not done else ("You already transcribed the first %d data rows. The last row you gave was named \"%s\". Start this part by repeating that exact row, then continue with every row after it in table order, skipping none."%(done,(last or [""])[-1])))
    prompt=SPEC_PROMPT.split("Return ONLY JSON")[0]+SPEC_PASS_ADD%(limit+1,where)
    ch=None; mx=0.0
    for i,p in enumerate(ps):
        url,keyenv,modelenv,default=hosted.PROVIDERS[p]; model=os.environ.get(modelenv,default)
        body={"model":model,"temperature":0,"response_format":{"type":"json_object"},"max_tokens":max(hosted.MAX_OUT,4000),
              "messages":[{"role":"user","content":[{"type":"text","text":prompt},{"type":"image_url","image_url":{"url":f"data:{mime};base64,{b64}"}}]}]}
        if p=="groq": body["reasoning_effort"]="none"
        try:
            ch=hosted._post(url,os.environ[keyenv],body,p,nowait=nowait)["choices"][0]
            break
        except (hosted.Busy,hosted.RateWait,RuntimeError) as ex:
            if isinstance(ex,hosted.RateWait): mx=max(mx,float(getattr(ex,"secs",0) or 0))
            if i+1<len(ps): continue
            if mx: raise hosted.RateWait(mx)
            raise hosted.Busy(hosted.busy_msg())
    if ch is None: raise RuntimeError("No reader available")
    if (ch.get("finish_reason") or "")=="length": raise ValueError("SHRINK")
    m=_re.search(r"\{.*\}",ch["message"]["content"],_re.S)
    try: d=json.loads(m.group(0))
    except Exception: raise ValueError("تعذرت قراءة جدول المواصفات من الصورة. استخدم صورة أوضح أو ملف Excel أو CSV. / Could not read the spec table from the image.")
    try: total=int(d.get("total_rows") or 0)
    except Exception: total=0
    return _clean_rows(d.get("rows",[])), bool(d.get("more")), total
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
def read_spec_text(text):
    """The pasted sheet goes through the same reader a spec photo goes through, so a paste is read, not pattern-matched."""
    ps=hosted.providers()
    if not ps: raise RuntimeError("No reader key configured")
    ch=None; mx=0.0
    for i,p in enumerate(ps):
        url,keyenv,modelenv,default=hosted.PROVIDERS[p]; model=os.environ.get(modelenv,default)
        body={"model":model,"temperature":0,"response_format":{"type":"json_object"},"max_tokens":max(hosted.MAX_OUT,4000),
              "messages":[{"role":"user","content":[{"type":"text","text":SPEC_TEXT_PROMPT+"\n\nThe sheet, pasted by the user:\n\n"+text[:20000]}]}]}
        if p=="groq": body["reasoning_effort"]="none"
        try:
            ch=hosted._post(url,os.environ[keyenv],body,p)["choices"][0]; break
        except (hosted.Busy,hosted.RateWait,RuntimeError) as ex:
            if isinstance(ex,hosted.RateWait): mx=max(mx,float(getattr(ex,"secs",0) or 0))
            if i+1<len(ps): continue
            if mx: raise hosted.RateWait(mx)
            raise hosted.Busy(hosted.busy_msg())
    if ch is None: raise RuntimeError("No reader available")
    m=_re.search(r"\{.*\}",ch["message"]["content"],_re.S)
    if not m: raise ValueError("no json")
    d=json.loads(m.group(0))
    return _fill_origin(_cover_paste(_merge_read_rows(d.get("rows",[])),text),text)
REF_FIELDS=[("Product Name","",""),("Allergens","",""),("Standard","",""),("Origin","",""),
            ("Shelf Life","",""),("Pieces per box","",""),("Barcode","",""),("Net Weight","",""),
            ("Production Date","",""),("Expiry Date","","")]
def read_spec_any(path):
    """Any written reference, not only a three-column table: a photo, a scan, a printed sheet, a label.
    The same reader that reads a label pulls the fields out of it, so the spec slot never fails just
    because the reference is not laid out as Field / English / Arabic."""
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
    if not rows: raise SpecEmpty("no spec rows")
    return _spec_from_rows(rows)[0]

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
    rows=_dedupe_rows(rows)
    spec_store(path,rows)
    rows,c,w,h=_cap_rows(rows,path)
    return _spec_from_rows(rows)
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
        except hosted.RateWait as w: return json.dumps({"wait":w.secs,"why":hosted.LAST_LIMIT,"reset":hosted.LAST_RESET}),200,{"Content-Type":"application/json"}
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
HOME="""<!doctype html><html lang="{{L}}" dir="{{D}}"><meta charset=utf-8><meta name=viewport content="width=device-width"><style>{{css|safe}}</style><header><a class="sw noprint" href="/lang?l={{OL}}">{{OLN}}</a><b>{{T("title")}}</b> <small style="color:#ffd54f;font-weight:700">{{B}}</small> &nbsp; <a href="/library" class=noprint style="color:#fff;font-size:14px;text-decoration:underline">{{T("lib_nav")}}</a></header><div class=layout><aside class=side>{{sb|safe}}</aside><div class=content>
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
const enc=q=>new Promise(r=>c.toBlob(r,'image/jpeg',q));let blob=await enc(0.88);if(blob&&blob.size>2200000)blob=await enc(0.72);if(blob&&blob.size>2200000)blob=await enc(0.55);
if(blob){fd.set(nm,blob,nm+'.jpg');addSent(blob);}return true;}
const keepOrig=x=>!!x&&((x.type||'').indexOf('image/')!==0||x.size<=1200000);let sent=0;const addSent=x=>{if(x&&x.size)sent+=x.size;};
try{const sp0=document.getElementById('sp').files[0],lb0=document.getElementById('lab').files[0];if(sp0&&keepOrig(sp0)){fd.set('spec_orig',sp0,sp0.name||'spec');addSent(sp0);}if(lb0&&keepOrig(lb0)){fd.set('label_orig',lb0,lb0.name||'label');addSent(lb0);}}catch(x){}
const okL=await shrink(document.getElementById('lab'),'label',2000),okS=await shrink(document.getElementById('sp'),'spec',2000);
if(!okL||!okS){document.getElementById('b').disabled=false;s.textContent='';return;}
for(const [ci,nm] of [['spc','spec'],['lbc','label']]){const c=document.getElementById(ci);if(c&&c.files&&c.files[0]){try{if(keepOrig(c.files[0])){fd.set(nm+'_orig',c.files[0],c.files[0].name||nm);addSent(c.files[0]);}}catch(x){}await shrink(c,nm,2000);}}
async function shrinkTo(file,nm){if(!file)return;try{let src=null;try{src=await createImageBitmap(file);}catch(x){}
if(!src)return;const k=Math.min(1,2000/Math.max(src.width,src.height));const c=document.createElement('canvas');c.width=Math.round(src.width*k);c.height=Math.round(src.height*k);const g=c.getContext('2d');g.fillStyle='#fff';g.fillRect(0,0,c.width,c.height);g.drawImage(src,0,0,c.width,c.height);
const enc=q=>new Promise(r=>c.toBlob(r,'image/jpeg',q));let blob=await enc(0.88);if(blob&&blob.size>2200000)blob=await enc(0.72);if(blob&&blob.size>2200000)blob=await enc(0.55);if(blob){fd.append(nm,blob,nm+'.jpg');addSent(blob);}}catch(x){}}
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
def tbl(rows,L="ar"):
    th=TX["th"][1 if L=="ar" else 0]
    o="<table><tr>"+"".join(f"<th>{h}</th>" for h in th)+"</tr>"
    for r in rows:
        ar="rtl" if r["lang"]=="ar" else "ltr"
        lab='<i style="color:#6a1b9a">'+html.escape(T("unclear",L))+"</i>" if r["status"]=="Unreadable" else html.escape(r["label"])
        spc=_hl(r["spec"],r.get("hl_ref"),"dref") if r.get("hl_ref") else html.escape(r["spec"])
        lbc=lab if (r["status"]=="Unreadable" or not r.get("hl_lab")) else _hl(r["label"],r.get("hl_lab"),"dlab")
        o+=f'<tr><td>{html.escape(tfield(r["field"],L))}</td><td class=lang>{(LG_AR[r["lang"]] if L=="ar" else r["lang"].upper())}</td><td class="{ar}">{spc}</td><td class="{ar}">{lbc}</td><td><span class=pill style="background:{COL[r["status"]]}">{st_disp(r["status"],L)}</span></td><td class=note>{html.escape(tn(r["note"],L))}{"<br><b>"+T("sugg",L)+":</b> "+html.escape(tn(r["fix"],L)) if r["fix"] else ""}</td></tr>'
    o+="</table>"
    if any(r.get("hl_ref") or r.get("hl_lab") for r in rows):
        o+='<div class="hleg">'+("الأحمر: كلمات في المواصفة وليست على الملصق &nbsp;·&nbsp; الأزرق: كلمات على الملصق وليست في المواصفة" if L=="ar" else "Red: words in the reference that are not on the label &nbsp;·&nbsp; Blue: words on the label that are not in the reference")+'</div>'
    return o
def sr_html(srows):
    L=lang(); th=TX["sr_h"][1 if L=="ar" else 0]
    o="<table><tr>"+"".join(f"<th>{h}</th>" for h in th)+"</tr>"
    for x in srows:
        c=float(x.get("rawconf",x.get("conf")) or 0)
        tag=('<span class=gtag>'+T("sr_g",L)+"</span>") if c<0.6 else ""
        o+='<tr><td>%s</td><td class=ltr>%s</td><td class=rtl>%s</td><td>%s</td></tr>'%(html.escape(tfield(x.get("field") or "",L)),html.escape(x.get("en") or ""),html.escape(x.get("ar") or ""),tag)
    return o+"</table>"
REP="""<!doctype html><html lang="{{L}}" dir="{{D}}"><meta charset=utf-8><meta name=viewport content="width=device-width"><style>{{css|safe}}</style><header class=noprint><a class="sw noprint" href="/lang?l={{OL}}">{{OLN}}</a><b>{{T("title")}}</b> <small style="color:#ffd54f;font-weight:700">{{B}}</small> &nbsp;
<form method=post action=/export style="display:inline"><input type=hidden name=rows value="{{rj}}"><input type=hidden name=ui value="{{L}}"><button style="background:#2e7d32">{{T("export")}}</button></form>
<button style="background:#555" onclick="print()">{{T("print")}}</button> <a class=btn style="background:#555" href=/>{{T("new")}}</a></header><main>
<div class=top><div class=card><small>{{T("uploaded")}}</small><br>{{img|safe}}</div><div style="flex:1;min-width:320px"><div class="card sum"><b>{{n_issue}} {{T("of")}} {{n}} {{T("need")}}</b> &nbsp;<small>{{T("reader")}}: {{reader}}</small><br><br>
{% for lab,col,c in cnt %}<span style="background:{{col}}">{{lab}}: {{c}}</span>{% endfor %}

{% if ul %}<div class=warn>{{ul}}</div>{% endif %}{% if us %}<div class=warn>{{us}}</div>{% endif %}{% if lr %}<div class=warn style="background:#b71c1c;color:#fff;font-weight:700">{{lr}}</div>{% endif %}</div>
<h3>{{T("attn")}}</h3>{{tbl(issues,L)|safe}}</div></div>{% if refs %}<div class=card style="margin-top:16px"><h3>{{T("lib_ref")}} {{pname}}</h3><div class=top>{% for u in refs %}<img src="{{u}}">{% endfor %}</div></div>{% endif %}{% if srows %}<div class=card style="margin-top:16px"><h3>{{srt}}</h3>{% if lr %}<div class=warn style="background:#b71c1c;color:#fff;font-weight:700">{{lr}}</div>{% endif %}<div class=top>{% if sdata %}<div><small>{{T("sr_img")}}</small><br><img src="{{sdata}}"></div>{% endif %}<div style="flex:1;min-width:320px">{{sr|safe}}</div></div></div>{% endif %}{% if mtext %}<div class=card style="margin-top:16px"><h3>{{T("man_ref_t")}}</h3><pre dir=auto style="white-space:pre-wrap;font-size:14px;line-height:1.7;background:#fafbfc;border:1px solid #eee;border-radius:6px;padding:10px">{{mtext}}</pre></div>{% endif %}<h3>{{T("all")}}</h3>{{tbl(rows,L)|safe}}<script>(function(){const f=document.getElementById('cuf');if(!f)return;
f.addEventListener('submit',async e=>{e.preventDefault();const inp=document.getElementById('cuin'),btn=document.getElementById('cub');const file=inp&&inp.files&&inp.files[0];if(!file)return;btn.disabled=true;
const fd=new FormData(f);let sent=0;
try{let src=null;try{src=await createImageBitmap(file);}catch(x){}
if(!src){src=await new Promise(r=>{const u=URL.createObjectURL(file);const im=new Image();im.onload=()=>{URL.revokeObjectURL(u);r(im);};im.onerror=()=>{URL.revokeObjectURL(u);r(null);};im.src=u;});}
if(src){const w0=src.width||src.naturalWidth,h0=src.height||src.naturalHeight;const k=Math.min(1,2000/Math.max(w0,h0));const c=document.createElement('canvas');c.width=Math.round(w0*k);c.height=Math.round(h0*k);const g=c.getContext('2d');g.fillStyle='#fff';g.fillRect(0,0,c.width,c.height);g.drawImage(src,0,0,c.width,c.height);
const enc=q=>new Promise(r=>c.toBlob(r,'image/jpeg',q));let blob=await enc(0.88);if(blob&&blob.size>2200000)blob=await enc(0.72);if(blob&&blob.size>2200000)blob=await enc(0.55);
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
    return render_template_string(HOME,groups=groups,gj=gj,sb=sidebar_html("quick"),qst=TX["qc_st"][1 if lang()=="ar" else 0],reader=(T("hosted")+" ("+hosted.provider()+")") if hosted.provider() else T("notcfg"),**ctx())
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
def _prep(path):
    """The label as the reader should see it: upright first, then cleaned copies that fight what a phone does to print.
    Returns [(name, path)] in the order they are tried."""
    from PIL import Image, ImageOps, ImageFilter
    up=_upright(path); base=os.path.splitext(path)[0]
    out=[]
    try:
        im=Image.open(up).convert("L")
        w,h=im.size; m=max(w,h) or 1
        k=max(1.0,float(UPSCALE_TO)/m)
        if k>1: im=im.resize((int(w*k),int(h*k)),Image.LANCZOS)
        im=ImageOps.autocontrast(im,cutoff=2)
        g=im.filter(ImageFilter.MedianFilter(3)).filter(ImageFilter.UnsharpMask(radius=2,percent=170,threshold=2))
        p1=base+"_r1.jpg"; g.save(p1,quality=90); out.insert(0,("gray+upscale+denoise",p1)); out.append(("as-is",up))
        h2=im.filter(ImageFilter.MedianFilter(5)).filter(ImageFilter.UnsharpMask(radius=3,percent=200,threshold=1))
        p2=base+"_r2.jpg"; h2.save(p2,quality=90); out.append(("moire-kill",p2))
        hist=im.histogram(); tot=sum(hist) or 1
        mean=sum(i*c for i,c in enumerate(hist))/tot
        b=h2.point(lambda v: 255 if v>mean*0.92 else 0)
        p3=base+"_r3.jpg"; b.save(p3,quality=90); out.append(("ink-only",p3))
    except Exception: pass
    return out
def _read_score(lab):
    f=(lab or {}).get("fields") or {}
    nf=sum(1 for k in f if any((f[k].get(l) or (None,0))[0] for l in ("en","ar")))
    ing=((lab or {}).get("ingredients") or {}).get("ar") or []
    nw=sum(len((x or "").split()) for x in ing)
    return nf*20+nw
READ_GOOD=int(os.environ.get("READ_GOOD","110") or "110")
def _read_once(path,spec):
    """Read the label through more than one cleaned copy and keep the reading that recovers the most."""
    routes=_prep(path)
    want=request.args.get("route") or request.form.get("route")
    if want not in (None,""):
        try: routes=[routes[int(want)]]
        except Exception: pass
    if want in (None,""): routes=routes[:2]
    t0=time.time()
    best=None; best_score=-1; best_name=""; last=None
    for name,rp in routes:
        if best is not None and time.time()-t0>18: break
        try: lab=_cached_read(rp,spec)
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

def _strip_spec(spec):
    """The same fields, with the foot values blanked: the reader must read the print, not the sheet."""
    out={"fields":[(f,("" if _foot_field(f) else en),("" if _foot_field(f) else ar)) for f,en,ar in (spec.get("fields") or [])],
         "ingredients":spec.get("ingredients") or []}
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
                out["fields"][f]=got
                continue          # a close, enhanced crop of exactly this line is the better witness
        # two reads of the same line that do not agree are not a reading: show it as unclear, never pick one
        try:
            fin=out["fields"].get(f) or {}
            if any((fin.get(l) or (None,0))[0] for l in ("en","ar")) and any((got.get(l) or (None,0))[0] for l in ("en","ar")):
                _a=" ".join(str((fin.get(l) or ("",))[0] or "") for l in ("en","ar"))
                _b=" ".join(str((got.get(l) or ("",))[0] or "") for l in ("en","ar"))
                if not _same_text(_a,_b):
                    for l in ("en","ar"):
                        if (fin.get(l) or (None,0))[0]:
                            fin[l]=(fin[l][0],min(float(fin[l][1] or 0),0.35))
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

def _read_best(path,spec,small_w=0):
    """Read the label once. Only when that reading comes back short does it read the photo again, as
    enlarged horizontal bands, and fold them in: a card photo read whole loses the small print, and the
    same card read in two big overlapping bands keeps it. One read on a sharp photo, up to three on a
    phone photo. A provider hiccup never ends the check: the first read is retried inside hosted, and a
    band that fails leaves the reading already in hand standing."""
    t0=time.time(); reads=1
    lab=_read_once(path,spec)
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
    if (nw<BAND_TRIGGER_WORDS or _wnf>0 or miss>0) and time.time()-t0<BAND_CAP-20:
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
    # the foot of the card gets its own enhanced pass. Always, when the spec asks for a foot line: a whole-frame
    # read of a washed foot is not evidence, and one that answers anyway is answering from the product, not the
    # print. The enlarged strip is the only witness that actually saw that line.
    foot=[f for f,_en,_ar in (spec.get("fields") or []) if _foot_field(f)]
    if foot and time.time()-t0<BAND_CAP-18:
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
    return lab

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
def _same_picture(a,b,n=512,blk=8,limit=8.0):
    """Same picture with different bytes (re-saved, re-encoded, JPEG vs PNG): identical pixel size and no
    8x8 block of the image differs by more than `limit` on average. A changed digit or cell fails this,
    so a real edit is never treated as the same picture."""
    try:
        if not (a.lower().endswith(_IMG_EXT) and b.lower().endswith(_IMG_EXT)): return False
        from PIL import Image
        if Image.open(a).size!=Image.open(b).size: return False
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
    except Exception: return False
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
    sig=(SPEC_PROMPT[:500]+SPEC_PASS_ADD[:200]+str(hosted.MAX_OUT)+",".join(hosted.providers()))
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
def _cached_read(path,spec):
    """Read a label image once per file content, so checking the same photo twice gives the same reading."""
    import storage
    key=None
    try:
        sig=json.dumps([[f,e,a] for f,e,a in spec["fields"]],ensure_ascii=False)
        key="rc/%s-%s.json"%( _sha(path), __import__("hashlib").sha256((sig+",".join(hosted.providers())+os.environ.get("GROQ_MODEL","")+os.environ.get("OPENROUTER_MODEL","")+os.environ.get("GEMINI_MODEL","")).encode()).hexdigest()[:12])
        raw=storage.get(key)
        if raw:
            d=json.loads(raw.decode("utf-8"))
            d["reader"]=(d.get("reader") or "")+" (same reading as last time this file was checked)"
            return d
    except Exception: key=None
    lab=hosted.read_hosted(path,spec)
    if _empty_reading(lab): raise RuntimeError(T("lab_empty"))
    if key:
        try: storage.put(key,json.dumps(lab,ensure_ascii=False).encode("utf-8"),"application/json")
        except Exception: pass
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
def run_report(label_path,spec,srows,sdata,extra=None,same_file=False,spec_path=None,names=None,pre=None,small_w=0):
    if pre:
        kind,payload="image",""; lab=pre.get("lab") or {}; limg=pre.get("img") or ""
        if _empty_reading(lab): raise RuntimeError(T("lab_empty"))
    else:
        kind,payload=label_input(label_path)
    if pre:
        pass
    elif kind=="image":
        lab=(lab_from_rows(srows) if srows else lab_from_spec(spec)) if same_file else _read_best(payload,spec,small_w=small_w)
        if _empty_reading(lab): raise RuntimeError(T("lab_empty"))
        shown=_upright(payload)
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
            if not lab: lab=hosted.read_hosted_text(payload,spec)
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
    rows=compare(spec,lab)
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
    cnt={}
    for r in rows: cnt[r["status"]]=cnt.get(r["status"],0)+1
    issues=[r for r in rows if r["status"] not in ("Match","Reference","Spelling")]
    pp=_photo_panel(rows,lab,L0) if kind=="image" else ""
    try: cu=_cu_card(spec,lab,names,L0) if (kind=="image" and not pre) else ""
    except Exception: cu=""
    try:
        if not cu and kind=="image" and not pre and any(r.get("field")=="Ingredients" and r.get("status")=="Different" for r in rows):
            cu=_read_panel(lab,L0)          # the line was read to its end: show the reading, never ask for another photo
    except Exception: pass
    out=render_template_string(REP,COL=COL,ST=ST_AR,**ctx(),img=limg,n=len(rows),n_issue=len(issues),cnt=[(st_disp(k,L0),COL[k],cnt.get(k,0)) for k in COL if k!="Reference" or cnt.get(k,0)],reader=lab["reader"],issues=issues,rows=rows,tbl=tbl,rj=json.dumps(rows,ensure_ascii=False),srows=srows,sdata=sdata,sr=sr_html(srows) if srows else "",lr=lr,ul=ul,us=us,refs=(extra or {}).get("refs"),pname=(extra or {}).get("pname",""),srt=((extra or {}).get("srt") or T("sr_t")),mtext=((extra or {}).get("mtext") or ""))
    if pp or cu:
        hd="<h3>"+T("all",L0)+"</h3>"
        out=out.replace(hd,pp+cu+hd,1)
    return out
def _err_page(h,p,bullets=(),extra=""):
    return render_template_string("""<!doctype html><html lang="{{L}}" dir="{{D}}"><meta charset=utf-8><meta name=viewport content="width=device-width"><style>{{css|safe}}</style>
<main><div class=card><h3>{{h}}</h3><p>{{p}}</p>{% if extra %}<p style="font-weight:700">{{extra}}</p>{% endif %}
<ul style="line-height:2;padding-inline-start:20px;margin:10px 0">{% for b in bullets %}<li>{{b}}</li>{% endfor %}</ul>
<div style="display:flex;gap:10px;margin-top:16px;flex-wrap:wrap"><a class=btn href="/">{{again}}</a><button style="background:#555" onclick="history.back()">{{back}}</button></div></div></main></html>""",
h=h,p=p,extra=extra,bullets=list(bullets),again=T("again"),back=T("back"),**ctx())
def _no_text_page(slot,name=""):
    sl=T("slot_spec") if slot=="spec" else T("slot_label")
    return _err_page(T("ex_h"),T("ex_p").replace("{slot}",sl).replace("{f}",html.escape(name or sl)))
def _spec_empty_page():
    return _err_page(T("sp_none_h"),T("sp_none_p"),[T("sp_none_b1"),T("sp_none_b2"),T("sp_none_b3")])
def _reader_busy_page(secs=0):
    try: m=max(1,int(round(float(secs or 0)/60.0)))
    except Exception: m=0
    extra=T("rb_back").replace("{m}",str(m)) if m else ""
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
        for _k in ("spec",):
            if paths[_k].lower().endswith(_IMG_EXT):
                _why,_w,_h=_clarity(paths[_k])
                if _why: return _err_page(*_rej(_why,_k,_w)),400
        if paths["spec"].lower().endswith(_IMG_EXT):
            try:
                spec=read_spec_any(paths["spec"]); srows=None
                if len(spec.get("fields") or [])<2 and not (spec.get("ingredients") or []): raise SpecEmpty("thin")
            except SpecEmpty: spec,srows=read_spec_image(paths["spec"])
        elif paths["spec"].lower().endswith(".pdf"):
            try: spec=parse_spec(paths["spec"])
            except ValueError as pe:
                if "No table found" not in str(pe): raise
                paths["spec"]=_pdf_to_img(paths["spec"])
                try: spec,srows=read_spec_image(paths["spec"])
                except SpecEmpty: spec,srows=read_spec_any(paths["spec"]),None
        else: spec=parse_spec(paths["spec"])
        if srows and paths["spec"].lower().endswith((".jpg",".jpeg",".png",".webp",".bmp",".gif",".tif",".tiff")): spec_store(paths["spec"],srows)
        sa=paths.get("spec_orig") or paths["spec"]; la=paths.get("label_orig") or paths["label"]
        same=_same_file(sa,la) or _same_picture(sa,la)
        pre=None
        if extra_paths:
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
        try:
            out=run_report(paths["label"],spec,srows,sdata_for(paths,srows),same_file=same,spec_path=paths["spec"],names=nm,pre=pre,small_w=_lw or 0)
        except RuntimeError as _empty:
            if _small and str(_empty)==T("lab_empty"):
                return _err_page(T("sm_h"),T("sm_p").replace("{w}",str(_lw)),[T("sm_b1"),T("sm_b2"),T("sm_b3")]),200
            raise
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
    ws.append(TX["xh"][1 if L=="ar" else 0])
    for r in rows:
        ws.append([tfield(r["field"],L),(LG_AR[r["lang"]] if L=="ar" else r["lang"].upper()),r["spec"],T("unclear",L) if r["status"]=="Unreadable" else r["label"],st_disp(r["status"],L),tn(r["note"],L),tn(r["fix"],L)])
        ws.cell(ws.max_row,5).fill=PatternFill("solid",fgColor=COL[r["status"]].lstrip("#")); ws.cell(ws.max_row,5).font=Font(color="FFFFFF",bold=True)
    b=io.BytesIO(); wb.save(b); b.seek(0); return send_file(b,as_attachment=True,download_name="label_check.xlsx")
import library
library.register(app,globals())
sidebar_save=globals()["save_quick"]; check_product_fn=globals()["check_product"]; depts_of=globals()["depts_of"]
