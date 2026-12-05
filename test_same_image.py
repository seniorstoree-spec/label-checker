"""Same picture uploaded twice must compare as 100% match, even when the two uploads are different bytes."""
import sys
sys.path.insert(0, '/tmp/lcsrc2')
from PIL import Image
import index as IX
from checker import compare

fails=[]
def check(name, got, want):
    ok = got==want
    print(("PASS " if ok else "FAIL ")+name+"  -> "+str(got)+("" if ok else "   (want "+str(want)+")"))
    if not ok: fails.append(name)

src="/tmp/lcsrc2/spec_sheet.png"
jpg="/tmp/lcsrc2/same_pic.jpg"; png="/tmp/lcsrc2/same_pic.png"
im=Image.open(src).convert("RGB")
im.save(jpg, quality=72)
im.save(png)

check("same bytes -> same file", IX._same_file(src, src), True)
check("re-encoded jpeg vs png -> not the same bytes", IX._same_file(jpg, png), False)
check("re-encoded jpeg vs png -> same picture", IX._same_picture(jpg, png), True)
check("original vs jpeg re-encode -> same picture", IX._same_picture(src, jpg), True)
check("original vs heavy jpeg (q30) -> same picture", IX._same_picture(src, "/tmp/lcsrc2/x_q30.jpg"), True)
check("his screenshot jpeg vs its png re-encode -> same picture", IX._same_picture("/downloads/image-076c0821.jpg", "/tmp/lcsrc2/his_re.png"), True)
check("ONE cell changed -> NOT the same picture", IX._same_picture(src, "/tmp/lcsrc2/spec_sheet4.png"), False)
check("one digit changed -> NOT the same picture", IX._same_picture(src, "/tmp/lcsrc2/spec_sheet5.png"), False)
check("resized copy -> NOT the same picture", IX._same_picture(src, "/tmp/lcsrc2/x_small.jpg"), False)
check("different table -> NOT the same picture", IX._same_picture("/tmp/lcsrc2/spec_sheet2.png", "/tmp/lcsrc2/spec_sheet4.png"), False)

rows=[{"field":"Product Name","en":"Mixed Pack 1 Kg","ar":"علبة مشكل ١ كجم","conf":0.55},
      {"field":"Allergens","en":"Wheat, Milk","ar":"القمح، الحليب","conf":0.4},
      {"field":"Ingredient 1","en":"Wheat flour","ar":"دقيق القمح","conf":0.5},
      {"field":"Ingredient 2","en":"Ghee","ar":"سمن","conf":0.45}]
spec,srows=IX._spec_from_rows(rows)
lab=IX.lab_from_rows(srows)
r=compare(spec,lab)
check("one reading on both sides -> every line matches, even low confidence", [x["status"] for x in r], ["Match"]*len(r))
check("nothing is unreadable on an identical upload", any(x["status"]=="Unreadable" for x in r), False)
check("empty reading is a failure, not a page of differences", IX._empty_reading({"fields":{},"ingredients":{"en":[],"ar":[]}}), True)
check("a real reading is not empty", IX._empty_reading({"fields":{"A":{"en":("x",1.0)}},"ingredients":{"en":[],"ar":[]}}), False)

print("")
print("%d failed"%len(fails) if fails else "all same-picture rules pass")
sys.exit(1 if fails else 0)
