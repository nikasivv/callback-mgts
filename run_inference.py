"""Optional command line run; do not run concurrently with the web server."""
import argparse,asyncio,time
from app import batch,get_rows,metrics,settings
p=argparse.ArgumentParser(description='Callback batch inference');p.add_argument('--parallel',type=int,default=3);p.add_argument('--all',action='store_true');args=p.parse_args()
if not 1<=args.parallel<=10: p.error('--parallel: 1–10')
if not settings()[2]:p.error('VLM_API_KEY отсутствует; заполните .env')
if settings()[0] not in ('openai','gemini'):p.error('VLM_PROVIDER: openai или gemini')
ids=[r['id'] for r in get_rows() if args.all or r['state'] in ('pending','error')]
async def main():
 task=asyncio.create_task(batch(ids,args.parallel))
 while not task.done():
  m=metrics(get_rows()); print(f"Обработано: {m['processed']}/{m['total']}; ошибки: {m['failed']}; в работе: {m['processing']}",flush=True);await asyncio.sleep(2)
 await task;print(metrics(get_rows()))
asyncio.run(main())
