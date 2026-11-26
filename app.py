"""Callback: local web prototype. Reference labels never enter the inference request."""
import os, json, sqlite3, asyncio, base64, time, csv, io, uuid, re, tempfile, zipfile
from pathlib import Path
from contextlib import closing
from collections import Counter
import httpx
from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from import_data import ROOT, CLASSES, import_zips
from PIL import Image, ImageOps
from dotenv import load_dotenv
load_dotenv(ROOT / '.env')
DATA = ROOT / 'data'
IMAGES = DATA / 'images'
DB = DATA / 'callback.sqlite3'

DATA.mkdir(parents=True, exist_ok=True)
IMAGES.mkdir(parents=True, exist_ok=True)

manifest = DATA / 'manifest.json'

if not manifest.exists():
    manifest.write_text('[]', encoding='utf-8')
app = FastAPI(title='Callback • МГТС', version='1.0')
app.mount('/static', StaticFiles(directory=ROOT / 'static'), name='static')
app.mount('/images', StaticFiles(directory=IMAGES), name='images')
JOB = None
CONFIG = {'running': False, 'message': '', 'started': None, 'finished': None, 'model': None, 'parallel': 1, 'total': 0, 'completed': 0}
PROMPT = 'Ты эксперт по визуальному осмотру наружного телекоммуникационного оборудования. Анализируй ТОЛЬКО изображение. ТКШ — телекоммуникационный климатический шкаф, РЩ — распределительный щит, ЛКП — лакокрасочное покрытие, МП — механическое повреждение. Найди каждый видимый ТКШ/РЩ. Не путай нормальные конструктивные элементы с повреждениями. Коррозия, отслоение краски, граффити на покрытии относятся к coating, если нет более значимого механического дефекта. Вмятины, деформация, отсутствие двери или нарушение корпуса — deformation, deformation_no_coating (явно нет повреждения покрытия) или deformation_with_coating (явно есть повреждение покрытия). Если состояние ЛКП при деформации неясно, используй deformation. Отрыв креплений, упавший или висящий на кабеле шкаф — mount, если это видно. normal — нет видимых дефектов при достаточной видимости. unknown — объект или состояние неразличимы. Не делай выводов о внутренней исправности. Верни только JSON без markdown: {"objects":[{"object_type":"TKSH|RSH|unknown","defect_class":"normal|coating|deformation|deformation_no_coating|deformation_with_coating|mount|unknown","evidence":"краткие конкретные видимые признаки на русском","affected_parts":["часть объекта"],"location":"где объект находится на фото"}],"image_quality":"good|limited|poor"}. Если объектов несколько, перечисли все. Если ничего не различимо, верни объект unknown. Не выдумывай координаты и не указывай числовую уверенность.'

def conn():
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    return c

def init():
    with closing(conn()) as c:
        c.executescript("CREATE TABLE IF NOT EXISTS images(id TEXT PRIMARY KEY, meta TEXT NOT NULL, prediction TEXT, state TEXT DEFAULT 'pending', error TEXT, latency REAL, model TEXT, review TEXT, note TEXT);")
        for r in json.loads((DATA / 'manifest.json').read_text(encoding='utf8')):
            c.execute('INSERT OR IGNORE INTO images(id,meta) VALUES (?,?)', (r['id'], json.dumps(r, ensure_ascii=False)))
        c.execute("UPDATE images SET state='pending' WHERE state='processing'")
        c.commit()
init()

def get_rows():
    with closing(conn()) as c:
        out = []
        for r in c.execute('SELECT * FROM images ORDER BY rowid'):
            d = dict(r)
            d.update(json.loads(d.pop('meta')))
            d['prediction'] = json.loads(d['prediction']) if d['prediction'] else None
            out.append(d)
        return out

def update(id, **kw):
    with closing(conn()) as c:
        c.execute('UPDATE images SET ' + ','.join((k + '=?' for k in kw)) + ' WHERE id=?', (*kw.values(), id))
        c.commit()

def action(cls):
    if cls == 'normal':
        return 'В норме по видимым признакам'
    if cls == 'unknown':
        return 'Дополнительная проверка'
    if cls == 'mount':
        return 'Рекомендуется ремонт креплений после подтверждения специалистом'
    return 'Проверка специалистом / оценка необходимости ремонта'

def validate(raw):
    if isinstance(raw, str):
        raw = raw.strip()
        raw = re.sub('^```(?:json)?\\s*|\\s*```$', '', raw, flags=re.I)
        raw = json.loads(raw)
    if not isinstance(raw, dict) or not isinstance(raw.get('objects'), list) or (not raw['objects']):
        raise ValueError('Нет объектов в JSON')
    objs = []
    for o in raw['objects']:
        if not isinstance(o, dict) or o.get('object_type') not in ('TKSH', 'RSH', 'unknown') or o.get('defect_class') not in CLASSES:
            raise ValueError('Неизвестный тип или класс')
        if not isinstance(o.get('evidence'), str):
            raise ValueError('Нет описания признаков')
        cls = o['defect_class']
        objs.append({'object_type': o['object_type'], 'defect_class': cls, 'evidence': o['evidence'][:1500], 'affected_parts': [str(x)[:100] for x in o.get('affected_parts', [])][:12] if isinstance(o.get('affected_parts'), list) else [], 'location': str(o.get('location', ''))[:200], 'recommendation': action(cls)})
    rank = {'mount': 5, 'deformation_with_coating': 4, 'deformation_no_coating': 3, 'deformation': 3, 'coating': 2, 'unknown': 1, 'normal': 0}
    primary = max(objs, key=lambda o: rank[o['defect_class']])
    return {'objects': objs, 'primary_class': primary['defect_class'], 'primary_type': primary['object_type'], 'condition': 'normal' if primary['defect_class'] == 'normal' else 'unknown' if primary['defect_class'] == 'unknown' else 'damaged', 'image_quality': raw.get('image_quality', 'limited') if raw.get('image_quality') in ('good', 'limited', 'poor') else 'limited'}

def settings():
    provider = os.getenv('VLM_PROVIDER', 'openai').lower()
    default = 'gemini-2.5-flash' if provider == 'gemini' else 'gpt-4o-mini'
    return (provider, os.getenv('VLM_MODEL', default), os.getenv('VLM_API_KEY') or (os.getenv('GEMINI_API_KEY') if provider == 'gemini' else os.getenv('OPENAI_API_KEY')), os.getenv('VLM_BASE_URL', 'https://api.openai.com/v1'))

async def infer(client, path):
    provider, model, key, base = settings()
    b64 = base64.b64encode(path.read_bytes()).decode()
    if provider == 'gemini':
        url = f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
        payload = {'contents': [{'parts': [{'text': PROMPT}, {'inline_data': {'mime_type': 'image/jpeg', 'data': b64}}]}], 'generationConfig': {'responseMimeType': 'application/json', 'temperature': 0.1}}
        r = await client.post(url, headers={'x-goog-api-key': key}, json=payload)
        r.raise_for_status()
        text = ''.join((p.get('text', '') for p in r.json()['candidates'][0]['content']['parts'] if not p.get('thought')))
    else:
        payload = {'model': model, 'messages': [{'role': 'user', 'content': [{'type': 'text', 'text': PROMPT}, {'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + b64}}]}], 'temperature': 0.1, 'max_tokens': 1200}
        r = await client.post(base.rstrip('/') + '/chat/completions', headers={'Authorization': 'Bearer ' + key}, json=payload)
        r.raise_for_status()
        text = r.json()['choices'][0]['message']['content']
    return validate(text)

async def batch(ids, parallel):
    CONFIG.update(running=True, started=time.time(), finished=None, message='Обработка', model=settings()[1])
    sem = asyncio.Semaphore(parallel)
    try:
        async with httpx.AsyncClient(timeout=90) as client:

            async def one(id):
                async with sem:
                    update(id, state='processing', error=None, prediction=None, latency=None, model=settings()[1], review=None, note=None)
                    start = time.perf_counter()
                    for attempt in range(3):
                        try:
                            result = await infer(client, IMAGES / (id + '.jpg'))
                            update(id, state='done', prediction=json.dumps(result, ensure_ascii=False), latency=round(time.perf_counter() - start, 2))
                            CONFIG['completed'] += 1
                            return
                        except Exception as e:
                            if isinstance(e, httpx.HTTPStatusError):
                                status = e.response.status_code
                                msg = f'HTTP {status} от модели'
                                retry = status in (408, 429, 500, 502, 503, 504)
                            else:
                                msg = type(e).__name__ + ': ' + str(e)[:160] if isinstance(e, (ValueError, KeyError)) else type(e).__name__
                                retry = True
                            if attempt < 2 and retry:
                                await asyncio.sleep(2 ** (attempt + 1))
                                continue
                            update(id, state='error', error=msg, latency=round(time.perf_counter() - start, 2))
                            CONFIG['completed'] += 1
                            return
            await asyncio.gather(*(one(id) for id in ids))
    finally:
        CONFIG.update(running=False, finished=time.time(), message='Обработка завершена')

def metrics(rows):
    labeled = [r for r in rows if r['reference_class'] and r['reference_class'] != 'unknown']
    done = [r for r in labeled if r['prediction'] and r['state'] == 'done']
    known = [r for r in done if r['prediction']['primary_class'] != 'unknown']
    n = len(labeled)
    matrix = {k: {j: 0 for j in CLASSES} for k in CLASSES if k != 'unknown'}
    correct = bc = tp = fp = fn = tn = 0
    for r in done:
        a = r['reference_class']
        p = r['prediction']['primary_class']
        matrix[a][p] += 1
        correct += a == p
        if p == 'unknown':
            if a != 'normal':
                fn += 1
            continue
        aa = a != 'normal'
        pp = p != 'normal'
        bc += aa == pp
        tp += aa and pp
        fp += not aa and pp
        fn += aa and (not pp)
        tn += not aa and (not pp)

    def div(a, b):
        return round(a / b, 4) if b else None
    by = []
    for k in matrix:
        t = matrix[k][k]
        support = sum(matrix[k].values())
        pred = sum((v[k] for v in matrix.values()))
        f = div(2 * t, support + pred)
        by.append({'class': k, 'support': support, 'correct': t, 'f1': f})
    fs = [x['f1'] for x in by if x['support'] and x['f1'] is not None]
    return dict(total=len(rows), labeled=n, processed=sum((r['state'] == 'done' for r in rows)), failed=sum((r['state'] == 'error' for r in rows)), pending=sum((r['state'] == 'pending' for r in rows)), processing=sum((r['state'] == 'processing' for r in rows)), evaluated=len(done), known=len(known), correct=correct, binary_correct=bc, accuracy=div(correct, len(done)), binary_accuracy=div(bc, len(done)), coverage=div(len(done), n), end_to_end_accuracy=div(correct, n) if done else None, precision=div(tp, tp + fp), recall=div(tp, tp + fn), macro_f1=round(sum(fs) / len(fs), 4) if fs else None, matrix=matrix, by_class=by, tp=tp, fp=fp, fn=fn, tn=tn, unknown=sum((r['prediction']['primary_class'] == 'unknown' for r in done)), avg_latency=div(sum((r['latency'] or 0 for r in rows if r['state'] == 'done')), sum((r['state'] == 'done' for r in rows))), predicted_damaged=sum((r['prediction']['condition'] == 'damaged' for r in rows if r['prediction'] and r['state'] == 'done')), predicted_normal=sum((r['prediction']['condition'] == 'normal' for r in rows if r['prediction'] and r['state'] == 'done')))

@app.get('/')
def home():
    return FileResponse(ROOT / 'static' / 'index.html')

@app.get('/api/status')
def status():
    provider, model, key, _ = settings()
    return {'job': CONFIG, 'configured': bool(key), 'provider': provider, 'model': model, 'metrics': metrics(get_rows()), 'classes': CLASSES}

@app.get('/api/results')
def results():
    return get_rows()

class Start(BaseModel):
    parallel: int = Field(default=1, ge=1, le=10)
    mode: str = 'pending'

@app.post('/api/process')
async def process(req: Start):
    global JOB
    if CONFIG['running']:
        raise HTTPException(409, 'Обработка уже идёт')
    if settings()[0] not in ('openai', 'gemini'):
        raise HTTPException(400, 'VLM_PROVIDER должен быть openai или gemini')
    if not settings()[2]:
        raise HTTPException(400, 'Добавьте VLM_API_KEY в .env и перезапустите сервер')
    if req.mode not in ('pending', 'all'):
        raise HTTPException(400, 'Неизвестный режим')
    ids = [r['id'] for r in get_rows() if req.mode == 'all' or r['state'] in ('pending', 'error')]
    if not ids:
        return {'started': 0}
    with closing(conn()) as c:
        c.executemany("UPDATE images SET state='pending', prediction=NULL, error=NULL, latency=NULL, model=NULL, review=NULL, note=NULL WHERE id=?", [(id,) for id in ids])
        c.commit()
    CONFIG.update(running=True, started=time.time(), finished=None, message='Обработка', model=settings()[1], parallel=req.parallel, total=len(ids), completed=0)
    JOB = asyncio.create_task(batch(ids, req.parallel))
    return {'started': len(ids), 'parallel': req.parallel}

class Review(BaseModel):
    status: str
    note: str = Field(default='', max_length=2000)

@app.patch('/api/results/{id}/review')
def review(id: str, req: Review):
    if req.status not in ('confirmed', 'rejected', 'needs_review'):
        raise HTTPException(400, 'Неизвестный статус')
    r = next((r for r in get_rows() if r['id'] == id), None)
    if not r or r['state'] != 'done':
        raise HTTPException(409, 'Нет результата для проверки')
    update(id, review=req.status, note=req.note)
    return {'ok': True}

@app.post('/api/upload')
async def upload(files: list[UploadFile]=File(...)):
    if CONFIG['running']:
        raise HTTPException(409, 'Дождитесь завершения обработки')
    added = 0
    errors = []
    for f in files:
        try:
            if Path(f.filename or '').suffix.lower() == '.zip':
                limit = 120 * 1024 * 1024
                b = await f.read(limit + 1)
                if len(b) > limit:
                    raise ValueError('Архив больше 120 МБ')
                with zipfile.ZipFile(io.BytesIO(b)) as z:
                    if len(z.infolist()) > 2000 or sum((i.file_size for i in z.infolist())) > 500 * 1024 * 1024:
                        raise ValueError('Слишком большой архив')
                with tempfile.TemporaryDirectory() as td:
                    p = Path(td) / Path(f.filename.replace('\\', '/')).name
                    p.write_bytes(b)
                    imported = import_zips([p], IMAGES)
                with closing(conn()) as c:
                    for meta in imported:
                        cur = c.execute('INSERT OR IGNORE INTO images(id,meta) VALUES (?,?)', (meta['id'], json.dumps(meta, ensure_ascii=False)))
                        added += cur.rowcount
                    c.commit()
                continue
            b = await f.read(25 * 1024 * 1024 + 1)
            if len(b) > 25 * 1024 * 1024:
                raise ValueError('Файл больше 25 МБ')
            uid = uuid.uuid4().hex
            with Image.open(io.BytesIO(b)) as im:
                im = ImageOps.exif_transpose(im).convert('RGB')
                im.thumbnail((2000, 2000))
                im.save(IMAGES / (uid + '.jpg'), quality=92)
            meta = dict(id=uid, name=Path(f.filename or 'photo').name, source='Загрузка пользователя', reference_type=None, reference_status=None, reference_description=None, reference_class=None)
            with closing(conn()) as c:
                c.execute('INSERT INTO images(id,meta) VALUES (?,?)', (uid, json.dumps(meta, ensure_ascii=False)))
                c.commit()
            added += 1
        except Exception:
            errors.append(f.filename)
    return {'added': added, 'errors': errors}

@app.get('/api/export')
def export():
    s = io.StringIO()
    w = csv.writer(s, delimiter=';')
    w.writerow(['ID', 'Файл', 'Источник', 'Состояние обработки', 'Тип ИИ', 'Класс ИИ', 'Признаки ИИ', 'Рекомендация', 'Эталон', 'Описание эталона', 'Проверка', 'Комментарий', 'Модель', 'Секунды', 'Ошибка'])

    def safe(v):
        v = '' if v is None else str(v)
        return "'" + v if v.startswith(('=', '+', '-', '@', '\t', '\r')) else v
    for r in get_rows():
        p = r['prediction'] or {}
        w.writerow(map(safe, [r['id'], r['name'], r['source'], r['state'], p.get('primary_type'), CLASSES.get(p.get('primary_class'), ''), ' | '.join((o['evidence'] for o in p.get('objects', []))), ' | '.join((o['recommendation'] for o in p.get('objects', []))), r['reference_status'], r['reference_description'], r['review'], r['note'], r['model'], r['latency'], r['error']]))
    return StreamingResponse(iter([s.getvalue().encode('utf-8-sig')]), media_type='text/csv', headers={'Content-Disposition': 'attachment; filename=callback-results.csv'})

@app.get('/api/export.xlsx')
def export_xlsx():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    ws = wb.active
    ws.title = 'Результаты'
    ws.append(['ID', 'Файл', 'Обработка', 'Состояние ИИ', 'Класс ИИ', 'Тип ИИ', 'Описание ИИ', 'Рекомендация', 'Эталон', 'Эталонное описание', 'Проверка', 'Комментарий', 'Модель', 'Секунды', 'Ошибка'])
    rows = get_rows()

    def safe(v):
        if isinstance(v, str) and v.startswith(('=', '+', '-', '@', '\t', '\r')):
            return "'" + v
        return v
    for r in rows:
        p = r['prediction'] or {}
        ws.append([safe(v) for v in [r['id'], r['name'], r['state'], p.get('condition'), CLASSES.get(p.get('primary_class')), p.get('primary_type'), ' | '.join((o['evidence'] for o in p.get('objects', []))), ' | '.join((o['recommendation'] for o in p.get('objects', []))), r['reference_status'], r['reference_description'], r['review'], r['note'], r['model'], r['latency'], r['error']]])
    obj = wb.create_sheet('Объекты ИИ')
    obj.append(['ID фотографии', 'Файл', 'Тип объекта', 'Класс', 'Видимые признаки', 'Части', 'Положение на фото', 'Рекомендация'])
    for r in rows:
        for o in (r['prediction'] or {}).get('objects', []):
            obj.append([safe(v) for v in [r['id'], r['name'], o['object_type'], CLASSES[o['defect_class']], o['evidence'], ', '.join(o['affected_parts']), o['location'], o['recommendation']]])
    m = metrics(rows)
    met = wb.create_sheet('Метрики')
    met.append(['Показатель', 'Значение'])
    for label, k in [('Всего фото', 'total'), ('С эталоном', 'labeled'), ('Успешно', 'processed'), ('Ошибки', 'failed'), ('Оценено', 'evaluated'), ('Точность состояния', 'binary_accuracy'), ('Точность класса', 'accuracy'), ('Recall повреждений', 'recall'), ('Precision повреждений', 'precision'), ('Macro F1', 'macro_f1'), ('Охват эталонов', 'coverage'), ('Точность по всему набору', 'end_to_end_accuracy'), ('Среднее время, сек', 'avg_latency')]:
        met.append([label, m[k]])
    mat = wb.create_sheet('Матрица ошибок')
    mat.append(['Эталон / прогноз'] + list(CLASSES.values()))
    for k, v in m['matrix'].items():
        mat.append([CLASSES[k]] + list(v.values()))
    for sheet in wb:
        sheet.freeze_panes = 'A2'
        sheet.auto_filter.ref = sheet.dimensions
        for cell in sheet[1]:
            cell.fill = PatternFill('solid', fgColor='134074')
            cell.font = Font(color='FFFFFF', bold=True)
            cell.alignment = Alignment(wrap_text=True, vertical='center')
        sheet.row_dimensions[1].height = 32
        for i, col in enumerate(sheet.columns, 1):
            width = min(64, max(13, max((len(str(c.value or '')) for c in col)) + 2))
            sheet.column_dimensions[get_column_letter(i)].width = width
            for cell in list(col)[1:]:
                cell.alignment = Alignment(vertical='top', wrap_text=True)
    b = io.BytesIO()
    wb.save(b)
    b.seek(0)
    return StreamingResponse(b, media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', headers={'Content-Disposition': 'attachment; filename=callback-results.xlsx'})
