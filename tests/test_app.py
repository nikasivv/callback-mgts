import asyncio, io, json, sys
from pathlib import Path
import pytest, httpx
from fastapi.testclient import TestClient
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app as a

@pytest.fixture(autouse=True)
def isolated(tmp_path,monkeypatch):
 monkeypatch.setattr(a,'DB',tmp_path/'test.db');monkeypatch.setattr(a,'IMAGES',a.DATA/'images');a.CONFIG.update(running=False,started=None,finished=None,message='',model=None);a.init()
 yield

def fake_prediction(cls='normal'):
 return a.validate({'objects':[{'object_type':'TKSH','defect_class':cls,'evidence':'Синтетический тест; не результат визуального анализа','affected_parts':[],'location':'центр'}],'image_quality':'good'})

def test_manifest_and_public_api(monkeypatch):
 monkeypatch.setenv('VLM_API_KEY','');monkeypatch.delenv('OPENAI_API_KEY',raising=False);monkeypatch.delenv('GEMINI_API_KEY',raising=False)
 with TestClient(a.app) as c:
  assert c.get('/').status_code==200
  s=c.get('/api/status').json()['metrics'];assert (s['total'],s['labeled'],s['processed'])==(62,61,0)
  r=c.get('/api/results').json();assert len({x['id'] for x in r})==62;assert sum(x['name']=='20211214.jpg' for x in r)==2
  assert c.post('/api/process',json={}).status_code==400
  assert c.get('/api/export').status_code==200;assert c.get('/api/export.xlsx').content[:2]==b'PK'
  assert c.get('/images/'+r[0]['id']+'.jpg').status_code==200

def test_normalization():
 from import_data import normalize
 assert normalize('Удовлетврорительно.')=='normal';assert normalize('Деформация , без повреждения ЛКП.')=='deformation_no_coating';assert normalize('Деформация с повреждение ЛКП.')=='deformation_with_coating'

def test_multiobject_and_invalid():
 p=a.validate({'objects':[{'object_type':'RSH','defect_class':'normal','evidence':'test'},{'object_type':'TKSH','defect_class':'mount','evidence':'test'}]});assert p['primary_class']=='mount' and len(p['objects'])==2
 with pytest.raises(ValueError):a.validate({'objects':[{'object_type':'TKSH','defect_class':'nonsense','evidence':'test'}]})

def test_cloud_contract(monkeypatch):
 monkeypatch.setenv('VLM_PROVIDER','openai');monkeypatch.setenv('VLM_API_KEY','test-only');monkeypatch.setenv('VLM_BASE_URL','https://example.test/v1')
 def handler(req):
  body=json.loads(req.content);assert req.url.path=='/v1/chat/completions';assert body['messages'][0]['content'][1]['image_url']['url'].startswith('data:image/jpeg;base64,');assert 'reference_status' not in req.content.decode();assert '20211214.jpg' not in req.content.decode();return httpx.Response(200,json={'choices':[{'message':{'content':json.dumps({'objects':[{'object_type':'TKSH','defect_class':'normal','evidence':'test'}]})}}]})
 async def run():
  async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:return await a.infer(c,next(a.IMAGES.glob('*.jpg')))
 assert asyncio.run(run())['condition']=='normal'

def test_batch_62_mock_and_review(monkeypatch):
 async def fake(client,path):return fake_prediction('normal')
 monkeypatch.setattr(a,'infer',fake);ids=[x['id'] for x in a.get_rows()];asyncio.run(a.batch(ids,5));m=a.metrics(a.get_rows());assert m['processed']==62 and m['evaluated']==61 and m['correct']==20 and m['fn']==41 and m['recall']==0
 with TestClient(a.app) as c:
  assert c.patch('/api/results/'+ids[0]+'/review',json={'status':'confirmed','note':'test'}).status_code==200
  assert next(x for x in c.get('/api/results').json() if x['id']==ids[0])['review']=='confirmed'

def test_upload(monkeypatch,tmp_path):
 monkeypatch.setattr(a,'IMAGES',tmp_path);b=io.BytesIO();Image.new('RGB',(20,20)).save(b,format='PNG')
 with TestClient(a.app) as c:
  res=c.post('/api/upload',files=[('files',('new.png',b.getvalue(),'image/png')),('files',('invalid.png',b'not an image','image/png'))]).json();assert res['added']==1 and res['errors']==['invalid.png'];assert len(c.get('/api/results').json())==63
