"""Local wrapper for changedetection.io. Only bind to loopback."""
import json, os, re, sqlite3, threading, time, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from pathlib import Path

BASE=Path(__file__).resolve().parent
DB=BASE/'data'/'state.sqlite3'
DB.parent.mkdir(exist_ok=True)
ENGINE=os.environ.get('CHANGEDETECTION_URL','http://127.0.0.1:5000').rstrip('/')
PORT=int(os.environ.get('PORT','8765'))
HOSTS={'JP':'www.amazon.co.jp','US':'www.amazon.com','UK':'www.amazon.co.uk','DE':'www.amazon.de','FR':'www.amazon.fr'}
WEBHOOKS={'飞书':('open.feishu.cn','/open-apis/bot/v2/hook/'),'钉钉':('oapi.dingtalk.com','/robot/send'),'企业微信':('qyapi.weixin.qq.com','/cgi-bin/webhook/send')}

def db():
 c=sqlite3.connect(DB,timeout=10);c.row_factory=sqlite3.Row;return c
with db() as c:
 c.executescript('CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT); CREATE TABLE IF NOT EXISTS watches(uuid TEXT PRIMARY KEY,asin TEXT,market TEXT,seen INTEGER DEFAULT 0,initialized INTEGER DEFAULT 0,last_error TEXT DEFAULT "",last_notice TEXT DEFAULT "");')
try: os.chmod(DB,0o600)
except OSError: pass

def settings():
 with db() as c:return dict(c.execute('SELECT key,value FROM settings').fetchall())
def save_settings(key,channel,webhook):
 if not key.strip():raise ValueError('请填写监控引擎 API 密钥')
 u=urlparse(webhook); expected=WEBHOOKS.get(channel)
 if not expected or u.scheme!='https' or u.hostname!=expected[0] or not u.path.startswith(expected[1]) or u.username or u.password or u.port not in (None,443):raise ValueError('机器人地址与所选渠道不匹配')
 with db() as c:c.executemany('INSERT OR REPLACE INTO settings VALUES (?,?)',[('api_key',key),('channel',channel),('webhook',webhook)])
def call_engine(path,method='GET',payload=None):
 key=settings().get('api_key','')
 if not key:raise ValueError('请先填写监控引擎 API 密钥')
 data=json.dumps(payload).encode() if payload is not None else None
 req=urllib.request.Request(ENGINE+'/api/v1/'+path,data=data,method=method,headers={'x-api-key':key,'Content-Type':'application/json'})
 try:
  with urllib.request.urlopen(req,timeout=12) as resp:return json.loads(resp.read())
 except urllib.error.HTTPError as e:raise ValueError('监控引擎返回错误 '+str(e.code)+'；请检查 API 密钥与引擎设置') from None
 except (OSError,ValueError) as e:raise ValueError('无法连接监控引擎，请确认 Docker 已启动、API 密钥正确') from None

def send_message(message):
 s=settings();channel=s.get('channel');url=s.get('webhook','');u=urlparse(url);expected=WEBHOOKS.get(channel)
 if not expected or u.scheme!='https' or u.hostname!=expected[0] or not u.path.startswith(expected[1]):raise ValueError('请先绑定机器人')
 body={'msgtype':'text','text':{'content':message}}
 req=urllib.request.Request(url,data=json.dumps(body,ensure_ascii=False).encode(),headers={'Content-Type':'application/json'},method='POST')
 with urllib.request.urlopen(req,timeout=12) as resp:result=json.loads(resp.read())
 code=result.get('code',result.get('StatusCode',result.get('errcode')))
 if code not in (0,'0'):raise ValueError('机器人拒绝消息，请检查关键词、签名或群设置')
 return True

def add_watches(market,raw):
 if market not in HOSTS:raise ValueError('请选择站点')
 ids=list(dict.fromkeys(re.split(r'[\s,，;；]+',raw.strip().upper())))
 if not ids or len(ids)>100 or any(not re.fullmatch(r'[A-Z0-9]{10}',a) for a in ids):raise ValueError('请填写 1–100 个有效 ASIN，每个为 10 位字母或数字')
 results=[]
 for asin in ids:
  with db() as c: old=c.execute('SELECT uuid FROM watches WHERE asin=? AND market=?',(asin,market)).fetchone()
  if old:results.append({'asin':asin,'status':'已存在'});continue
  url=f'https://{HOSTS[market]}/dp/{asin}'
  try:
   result=call_engine('watch','POST',{'url':url,'title':market+' '+asin,'time_between_check':{'hours':12},'time_between_check_use_default':False,'include_filters':['#productTitle, #corePrice_feature_div, #availability']})
   uid=result.get('uuid');
   if not uid:raise ValueError('引擎未返回监控编号')
   with db() as c:c.execute('INSERT INTO watches(uuid,asin,market) VALUES (?,?,?)',(uid,asin,market))
   results.append({'asin':asin,'status':'已提交，等待首次检查'})
  except Exception as e:results.append({'asin':asin,'status':'添加失败：'+str(e)})
 return results

def poll_once():
 s=settings()
 if not s.get('api_key') or not s.get('webhook'):return
 with db() as c: rows=c.execute('SELECT * FROM watches').fetchall()
 if not rows:return
 try:watches=call_engine('watch')
 except Exception:return
 for row in rows:
  item=watches.get(row['uuid']);
  if not item:continue
  checked=int(item.get('last_checked') or 0);changed=int(item.get('last_changed') or 0);error=item.get('last_error') or ''
  if error:
   with db() as c:c.execute('UPDATE watches SET last_error=? WHERE uuid=?',('采集失败，请打开引擎查看详情',row['uuid']))
   continue
  if not checked:continue
  if not row['initialized']:
   with db() as c:c.execute('UPDATE watches SET initialized=1,seen=?,last_error=? WHERE uuid=?',(changed,'',row['uuid']))
   continue
  if changed and changed>row['seen']:
   message=f"【Listing 巡检提醒】\n站点：{row['market']}\nASIN：{row['asin']}\n监控页面内容发生变化，请前往商品页面核实。\nhttps://{HOSTS[row['market']]}/dp/{row['asin']}"
   try:
    send_message(message)
    with db() as c:c.execute('UPDATE watches SET seen=?,last_error=?,last_notice=? WHERE uuid=?',(changed,'','已发送',row['uuid']))
   except Exception:
    with db() as c:c.execute('UPDATE watches SET last_error=?,last_notice=? WHERE uuid=?',('通知发送失败，请检查机器人设置','失败，等待下次重试',row['uuid']))
  else:
   with db() as c:c.execute('UPDATE watches SET last_error=? WHERE uuid=?',('',row['uuid']))

def worker():
 while True:
  try:poll_once()
  except Exception:pass
  time.sleep(60)

class Handler(BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def response(self,data,status=200,ctype='application/json'):
  b=json.dumps(data,ensure_ascii=False).encode() if ctype=='application/json' else data
  self.send_response(status);self.send_header('Content-Type',ctype+'; charset=utf-8');self.send_header('Content-Length',str(len(b)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(b)
 def do_GET(self):
  if self.path=='/':return self.response((BASE/'index.html').read_bytes(),ctype='text/html')
  if self.path=='/api/status':
   with db() as c: rows=[dict(x) for x in c.execute('SELECT asin,market,initialized,last_error,last_notice FROM watches')]
   s=settings();return self.response({'configured':bool(s.get('api_key') and s.get('webhook')),'channel':s.get('channel',''),'watches':rows})
  self.response({'error':'not found'},404)
 def do_POST(self):
  origin=self.headers.get('Origin','')
  if origin not in ('http://localhost:'+str(PORT),'http://127.0.0.1:'+str(PORT)):return self.response({'error':'禁止跨站请求'},403)
  try:
   n=int(self.headers.get('Content-Length','0'))
   if n<1 or n>100000:raise ValueError('请求大小不正确')
   data=json.loads(self.rfile.read(n))
   if self.path=='/api/settings':
    save_settings(data.get('key',''),data.get('channel',''),data.get('webhook',''));call_engine('watch');return self.response({'ok':True})
   if self.path=='/api/test':send_message('【Listing 巡检助手】机器人连接测试成功。');return self.response({'ok':True})
   if self.path=='/api/add':return self.response({'results':add_watches(data.get('market',''),data.get('asins',''))})
   raise ValueError('未知操作')
  except Exception as e:return self.response({'error':str(e)},400)
if __name__=='__main__':
 threading.Thread(target=worker,daemon=True).start();print(f'打开 http://127.0.0.1:{PORT}',flush=True);ThreadingHTTPServer(('127.0.0.1',PORT),Handler).serve_forever()
