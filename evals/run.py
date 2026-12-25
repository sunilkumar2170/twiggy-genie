"""Standalone competition harness. Evaluation expectations stay in this process."""
import argparse,json,time
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError

def post(url,payload,token=None):
 headers={'Content-Type':'application/json'}
 if token:headers['Authorization']='Bearer '+token
 with urlopen(Request(url,json.dumps(payload).encode(),headers),timeout=40) as response:
  return json.load(response)

def main():
 parser=argparse.ArgumentParser()
 parser.add_argument('--base',default='http://127.0.0.1:8000/api')
 parser.add_argument('--mode',choices=['check','commerce','agent'],default='check')
 parser.add_argument('--ids',nargs='+',type=int,help='Retry specific official case IDs')
 args=parser.parse_args()
 rows=json.loads((Path(__file__).resolve().parents[1]/'dataset/intents.json').read_bytes())
 if len(rows)!=40 or len({i['id'] for i in rows})!=40:raise SystemExit('Expected 40 unique cases')
 if args.ids:
  rows=[row for row in rows if row['id'] in args.ids]
  if len(rows)!=len(set(args.ids)):raise SystemExit('Unknown case ID')
 failed=0
 for row in rows:
  if not row['text'] or not row['profile'] or not row['expect']:raise ValueError('Invalid case')
  if args.mode=='check':continue
  try:
   for attempt in range(2):
    try:
     token=post(args.base+'/eval/token',row['profile'])['token']
     break
    except HTTPError as e:
     if e.code!=429 or attempt:raise
     time.sleep(61)
   if args.mode=='commerce':
    with urlopen(Request(args.base+'/cart',headers={'Authorization':'Bearer '+token}),timeout=10) as r:
     if json.load(r)['items']:raise ValueError('Shared cart')
    print(row['id'],'isolated')
   else:
    result=post(args.base+'/agent',{'text':row['text']},token)
    if not isinstance(result.get('items'),list):raise ValueError('Missing catalogue results')
    print(row['id'],'manual review',sorted(row['expect']), 'matches',result['total'])
  except HTTPError as exc:
   failed+=1
   print(row['id'],'request failed',exc.code)
  except Exception:
   failed+=1
   print(row['id'],'request failed')
 print('Cases',len(rows),'mode',args.mode,'failed requests',failed)
 if failed:raise SystemExit(1)
if __name__=='__main__':main()
