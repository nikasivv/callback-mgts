from pathlib import Path
from io import BytesIO
import zipfile, hashlib, json, openpyxl
from PIL import Image, ImageOps
ROOT=Path(__file__).resolve().parent
CLASSES={'normal':'Удовлетворительно','coating':'Повреждение ЛКП','deformation':'Деформация (ЛКП не уточнено)','deformation_no_coating':'Деформация без повреждения ЛКП','deformation_with_coating':'Деформация с повреждением ЛКП','mount':'Нарушение узлов крепления','unknown':'Не определено'}
def normalize(s):
 s=str(s).lower()
 if 'удовлет' in s:return 'normal'
 if 'креплен' in s:return 'mount'
 if 'деформац' in s:
  if 'без повреж' in s:return 'deformation_no_coating'
  if 'с повреж' in s:return 'deformation_with_coating'
  return 'deformation'
 if 'лкп' in s:return 'coating'
 return 'unknown'
def import_zips(paths, target):
 target=Path(target); target.mkdir(parents=True,exist_ok=True); rows=[]
 for p in paths:
  with zipfile.ZipFile(p) as z:
   names=z.namelist(); labels={}
   for n in names:
    if not n.lower().endswith('.xlsx'):continue
    w=openpyxl.load_workbook(BytesIO(z.read(n)),read_only=True,data_only=True)
    for row in list(w.active.values)[1:]:
     if len(row)>=3 and row[0] is not None:
      labels[(str(Path(n).parent),str(row[0]).split('.')[0])]=(str(row[1]),str(row[2]))
   for n in sorted(names):
    if Path(n).suffix.lower() not in {'.jpg','.jpeg','.png','.webp'}:continue
    key=(str(Path(n).parent),Path(n).stem); ref=labels.get(key); uid=hashlib.sha256((Path(p).name+'/'+n).encode()).hexdigest()[:20]
    with Image.open(BytesIO(z.read(n))) as im:
     im=ImageOps.exif_transpose(im).convert('RGB'); im.thumbnail((2000,2000)); im.save(target/(uid+'.jpg'),quality=92)
    group=key[0]; typ='TKSH' if 'ТКШ' in group else 'RSH' if 'РЩ' in group else None
    rows.append(dict(id=uid,name=Path(n).name,source=n,reference_type=typ,reference_status=ref[0] if ref else None,reference_description=ref[1] if ref else None,reference_class=normalize(ref[0]) if ref else None))
 return rows
if __name__=='__main__':
 import sys
 rows=import_zips(sys.argv[1:],ROOT/'data'/'images'); (ROOT/'data'/'manifest.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8'); print(len(rows),sum(bool(x['reference_class']) for x in rows))
