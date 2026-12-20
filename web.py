from advanced import advanced
import json,re,time,threading,queue,webbrowser
from pathlib import Path
from urllib import request,error,parse
from html.parser import HTMLParser
base=Path(__file__).resolve().parent
db=base/'state.json'
key=base/'private.txt'
sites=['com','co.uk','de','co.jp','ca','fr','it','es','com.au']
def write(p,s):
    tmp=p.with_suffix('.tmp')
    tmp.write_text(s,encoding='utf8')
    tmp.replace(p)
def url(k):
    site,a=k.split('/')
    return 'https://www.amazon.'+site+'/dp/'+a
class Guard(request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        u=parse.urlsplit(newurl)
        if u.scheme!='https' or not any((u.hostname or '').endswith('.amazon.'+s) for s in sites):
            raise ValueError()
        return super().redirect_request(req,fp,code,msg,headers,newurl)
op=request.build_opener(Guard)
class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.fields={}
        self.stack=[]
    def handle_starttag(self,t,a):
        d=dict(a)
        if t in ('span','div','h1','p'):
            f={'productTitle':'标题','availability':'库存描述','corePrice_feature_div':'price','corePriceDisplay_desktop_feature_div':'price'}.get(d.get('id'))
            if 'a-offscreen' in d.get('class','').split() and 'price' in self.stack:
                f='价格'
            self.stack.append(f)
    def handle_endtag(self,t):
        if t in ('span','div','h1','p') and self.stack:self.stack.pop()
    def handle_data(self,s):
        for f in reversed(self.stack):
            if f and f!='price':
                if f!='价格' or f not in self.fields:self.fields[f]=self.fields.get(f,'')+s
                break
def extract(html,final):
    p=Page()
    p.feed(re.sub(r'<(script|style)\b[^>]*>.*?</\1>', '', html, flags=re.S|re.I))
    m=re.search(r'/(?:dp|gp/product)/([A-Z0-9]{10})(?:/|$)',parse.urlsplit(final).path,re.I)
    data={k:' '.join(v.split())[:250] for k,v in p.fields.items() if v.strip()}
    if not m or not data.get('标题'):raise ValueError()
    data.update(advanced(html))
    return dict(状态='可访问',目标=parse.urlsplit(final).hostname+'/'+m[1].upper(),**data)

def fetch(k,context=None):
    import http.cookiejar
    context=context or {}
    postal=context.get('postal','').strip()
    currency=context.get('currency','').strip().upper()
    jar=http.cookiejar.CookieJar()
    client=request.build_opener(Guard,request.HTTPCookieProcessor(jar))
    host='https://www.amazon.'+k.split('/')[0]
    headers={'User-Agent':'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36'}
    if currency:
        jar.set_cookie(http.cookiejar.Cookie(0,'i18n-prefs',currency,None,False,'.www.amazon.'+k.split('/')[0],True,True,'/',True,False,None,True,None,None,{},False))
    note='未指定邮编，采用 Amazon 默认配送地区'
    target=url(k)+('?currency='+currency if currency else '')
    try:
        with client.open(request.Request(target,headers=headers),timeout=15) as res:
            html=res.read(6000000).decode('utf8','replace')
            final=res.url
        if postal:
            token=re.search(r'anti-csrftoken-a2z[^A-Za-z0-9]+([A-Za-z0-9+/=._-]+)',html)
            hh={**headers,'Content-Type':'application/x-www-form-urlencoded','Referer':target}
            if token:hh['anti-csrftoken-a2z']=token[1]
            body=parse.urlencode(dict(locationType='LOCATION_INPUT',zipCode=postal,storeContext='generic',deviceType='web',pageType='Detail',actionSource='glow')).encode()
            try:
                with client.open(request.Request(host+'/gp/delivery/ajax/address-change.html',body,hh),timeout=15) as res:
                    result=json.load(res)
                if not result.get('isValidAddress'):raise ValueError()
                with client.open(request.Request(target,headers=headers),timeout=15) as res:
                    html=res.read(6000000).decode('utf8','replace');final=res.url
                from advanced import Tree
                tree=Tree();tree.feed(html)
                location=' '.join(n.text() for n in tree.root.walk() if n.a.get('id') in ('glow-ingress-line1','glow-ingress-line2','contextualIngressPtLabel_deliveryShortLine'))
                context['observed_location']=location
                if re.sub(r'[^A-Za-z0-9]','',postal).lower() not in re.sub(r'[^A-Za-z0-9]','',location).lower():
                    context['context_status']='配送地区未生效：页面显示 '+location+'；本轮不更新快照'
                    raise ValueError()
                note='配送邮编已在商品页确认 '+location
            except Exception:
                if context.get('context_status','').startswith('配送地区未生效'):raise
                context['context_status']='邮编设置失败，请检查邮编、网络或站点验证。本轮不更新商品快照'
                raise ValueError()
        context['context_status']=note+('；请求币种 '+currency+'，价格以页面实际符号为准' if currency else '；采用站点默认币种')
        result=extract(html,final)
        if currency and result.get('价格'):
            expected={'JPY':['￥','¥','円','JPY'],'USD':['USD','US$','$'],'EUR':['€','EUR'],'GBP':['£','GBP'],'CAD':['CAD','C$'],'AUD':['AUD','A$'],'CNY':['CNY','CN¥']}
            if not any(v in result['价格'] for v in expected.get(currency,[currency])):
                context['context_status']+='；返回币种不符，价格未参与比较'
                result.pop('价格')
        return result
    except error.HTTPError as e:
        context['context_status']='HTTP '+str(e.code)+'，配送设置未确认'
        if not postal and e.code in (404,410):return {'状态':'失效 '+str(e.code)}
        raise
import datetime,hashlib
fields=['状态', '目标', '标题', '价格', '库存描述', '主图', '副图', '五点描述', 'A+', '星级', '评论数量', 'BSR', '优惠信息', 'Coupon', 'Buy Box 卖家', '报价数量', '父ASIN', '变体ASIN']
patterns={'飞书':r'https://open\.feishu\.cn/open-apis/bot/v2/hook/[a-zA-Z0-9-]+','钉钉':r'https://oapi\.dingtalk\.com/robot/send\?access_token=[\w-]+','企业微信':r'https://qyapi\.weixin\.qq\.com/cgi-bin/webhook/send\?key=[\w-]+'}
def send(h,msg):
    platform=next(p for p,v in patterns.items() if re.fullmatch(v,h))
    payload=dict(msg_type='text',content=dict(text=msg)) if platform=='飞书' else dict(msgtype='text',text=dict(content=msg))
    with op.open(request.Request(h,json.dumps(payload).encode(),{'Content-Type':'application/json'}),timeout=12) as r:
        d=json.load(r)
        if d.get('errcode',d.get('code',d.get('StatusCode')))!=0:raise ValueError()
def due(r):
    t=r.get('time',0)
    if not t:return 0
    if not r.get('at'):return t+60*r.get('minutes',30)
    dt=datetime.datetime.fromtimestamp(t)
    hh,mm=map(int,r['at'].split(':'))
    target=dt.replace(hour=hh,minute=mm,second=0,microsecond=0)
    return (target+datetime.timedelta(days=int(target<=dt))).timestamp()
def domain(link):
    u=parse.urlsplit(link)
    for s in sites:
        if u.scheme=='https' and u.netloc in ('amazon.'+s,'www.amazon.'+s) and u.path.startswith(('/stores/','/sp','/s/','/shop/','/storefront/','/seller/')) or (u.scheme=='https' and u.netloc=='www.amazon.'+s and u.path=='/s' and ('me=' in u.query or 'p_6' in u.query)):
            return s
    raise ValueError()
class Catalog(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids=set()
        self.next=''
    def handle_starttag(self,t,a):
        d=dict(a)
        v=d.get('data-asin','')
        if v and re.fullmatch('[A-Z0-9]{10}',v):self.ids.add(v)
        href=d.get('href') or ''
        if 's-pagination-next' in (d.get('class') or ''):self.next=href
        if not getattr(self,'search',False):
            m=re.search(r'/(?:dp|gp/product)/([A-Z0-9]{10})(?:[/?#]|$)',href)
            if m:self.ids.add(m[1])
def scan(k,r):
    link=r['store']
    site=domain(link)
    seller=parse.parse_qs(parse.urlsplit(link).query).get('seller',[''])[0]
    if seller and seller.isalnum():link='https://www.amazon.'+site+'/s?me='+seller
    found=set()
    seen=set()
    reason='仅限公开页面'
    while link and link not in seen and len(seen)<20:
        try:
            if seen:time.sleep(3)
            seen.add(link)
            with op.open(request.Request(link,headers={'User-Agent':'Mozilla/5.0'}),timeout=15) as res:
                p=Catalog()
                p.search=parse.urlsplit(link).path=='/s'
                p.feed(res.read(6000000).decode('utf8','replace'))
                if not p.ids:raise ValueError()
                found.update(p.ids)
                link=parse.urljoin(res.url,p.next) if p.next else ''
                if link and domain(link)!=site:raise ValueError()
        except Exception:
            reason='读取不完整，请核对店铺链接或批量补录'
            break
    if link and len(seen)>=20:reason='已到 20 页上限'
    count=0
    with lock:
        for a in sorted(found):
            name=site+'/'+a
            if name in rows or name in r.get('excluded',[]):continue
            rows[name]={f:r.get(f,{'group':'未分类','platform':'飞书','fields':fields,'minutes':30}.get(f,'')) for f in config}
            rows[name]['source']=k
            schedule(name)
            count+=1
    return f'发现 {len(found)} 个 ASIN，新增 {count} 个 · {reason}'
config=['postal','currency','group','hook','platform','fields','at','minutes']
def check(k,row,h):
    try:new=fetch(k,row)
    except Exception as e:
        row.pop('candidate',None)
        return '读取失败 '+str(getattr(e,'code','网络或页面验证异常'))
    row['missing']=[f for f in row.get('fields',fields) if f not in new]
    old=row.get('old',{})
    if new['状态']!='可访问':
        if row.get('candidate')!=new:
            row['candidate']=new
            return '疑似失效，等待复查'
    else:row.pop('candidate',None)
    diff=[f'{f}：{old[f]} → {v}' for f,v in new.items() if f in row.get("fields",fields) and f in old and old[f]!=v]
    if not old and (('状态' in row.get('fields',fields) and new['状态']!='可访问') or ('目标' in row.get('fields',fields) and new.get('目标','www.amazon.'+k)!='www.amazon.'+k)):
        diff=['首次检查：'+new['状态']+' '+new.get('目标','')]
    if diff:
        msg='【ASIN 变更】'+row.get('group','未分类')+' '+k+'\n商品：'+new.get('标题',old.get('标题','未读取'))+'\n检查时间：'+time.strftime('%Y-%m-%d %H:%M:%S')+'（运行电脑本地时间）\n\n'+'\n'.join(diff)+'\n\n商品链接：'+url(k)
        try:send(h,msg)
        except Exception:return '推送失败，保留原基线待复查\n'+msg
    row['old']={**old,**new}
    return ('已通知机器人\n'+'\n'.join(diff)) if diff else ('检查完成' if old else '已建立基线')

from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import sys
origin='http://127.0.0.1:18736'
db=base/'web-data.json'
rows=json.loads(db.read_text('utf8')) if db.exists() else {}
defaults={'com':('20001','USD'),'co.uk':('SW1A 1AA','GBP'),'de':('10115','EUR'),'co.jp':('1638001','JPY'),'ca':('K1A 0A9','CAD'),'fr':('75001','EUR'),'it':('00184','EUR'),'es':('28001','EUR'),'com.au':('2600','AUD')}
migrated=False
for name,row in rows.items():
    postal,currency=defaults[name.split('/')[0]]
    if not row.get('postal') or not row.get('currency'):
        row['postal']=row.get('postal') or postal
        row['currency']=row.get('currency') or currency
        row['context_status']='已补充默认配送配置，等待实际页面核验'
        if row.get('old'):row['previous_context_snapshot']=row.pop('old')
        row.pop('candidate',None)
        row.pop('missing',None)
        row['time']=0
        row['log']='配送设置已更新，正在重新建立基线'
        migrated=True
if migrated:write(db,json.dumps(rows,ensure_ascii=False))

lock=threading.RLock()
jobs=queue.Queue()
pending=set()
def save():
    write(db,json.dumps(rows,ensure_ascii=False))
def schedule(k):
    if k not in pending:
        pending.add(k)
        jobs.put(k)
active=None
def worker():
    global active
    while True:
        k=jobs.get()
        with lock:
            if k not in pending:continue
            active=k
            r=rows[k].copy()
        try:r['log']=scan(k,r) if "store" in r else check(k,r,r['hook'])
        except Exception:r['log']='检查异常，请稍后重试'
        r['time']=time.time()
        r['history']=(r.get('history',[])+[dict(time=r['time'],log=r['log'])])[-100:]
        with lock:
            active=None
            if "excluded" in rows[k]:r["excluded"]=rows[k]["excluded"]
            for f in config:
                if f in rows[k]:r[f]=rows[k][f]
            rows[k]=r
            pending.remove(k)
            save()
        time.sleep(3)
def timer():
    while True:
        with lock:
            for k,r in rows.items():
                if time.time()>=due(r):schedule(k)
        time.sleep(5)
class Handler(BaseHTTPRequestHandler):
    def reply(self,data,code=200):
        page=isinstance(data,bytes)
        if not page:data=json.dumps(data).encode()
        self.send_response(code)
        self.send_header('Content-Type',('text/html' if page else 'application/json')+'; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def allowed(self):
        return self.headers.get('Host','') in ('127.0.0.1:18736','localhost:18736') or 'http://'+self.headers.get('Host','')==origin
    def send_error(self,code,message=None,explain=None):
        if self.command=='POST':return self.reply('请求未成功，请刷新本机网页后重试。错误代码 '+str(code),code)
        page=('<!doctype html><meta charset="utf-8"><title>ASIN Watch</title><body style="font:16px sans-serif;padding:50px;background:#f3f6fb"><h2>此页面暂时无法打开</h2><p>请返回监控首页继续操作。</p><a href="/">返回 ASIN 监控首页</a><p>错误代码 '+str(code)+'</p>').encode()
        return self.reply(page,code)
    def do_GET(self):
        self.path=parse.urlsplit(self.path).path
        if self.path=='/favicon.ico':
            self.send_response(204);self.end_headers();return
        if not self.allowed():return self.send_error(403)
        if self.path=='/':return self.reply((base/'index.html').read_bytes())
        if self.path=='/logs':
            with lock:
                entries=[dict(id=k,group=r.get('group','未分类'),**entry) for k,r in rows.items() for entry in r.get('history',([dict(time=r['time'],log=r.get('log',''))] if r.get('time') else []))]
                return self.reply(sorted(entries,key=lambda x:x['time'],reverse=True))
        if self.path!='/list':return self.send_error(404)
        with lock:
            self.reply(dict(saved=key.exists(),items=[dict(id=k,url=r.get("store") or url(k),busy=k in pending,running=k==active,next=due(r),group=r.get("group","未分类"),settings=[r.get("platform","飞书"),r.get("at") or str(r.get("minutes",30))+" 分钟",r.get("fields",fields)],source=r.get("source"),**{a:v for a,v in r.items() if a in ('time','log','old','missing','context_status','postal','currency','observed_location')}) for k,r in rows.items()]))
    def do_POST(self):
        if not self.allowed() or self.headers.get('Origin') not in (origin,'http://localhost:18736') or self.headers.get('Content-Type')!='application/json':return self.send_error(403)
        try:
            n=int(self.headers['Content-Length'])
            if not 0<n<200000:raise ValueError()
            d=json.loads(self.rfile.read(n))
            if self.path in ('/remove','/check','/group'):
                ids=set(d['ids'])
                with lock:
                    if not ids or not ids<=rows.keys():return self.reply('请选择现有任务',400)
                    if self.path=='/group':
                        if d['group'] not in ['自有','竞品']:raise ValueError()
                        for k,r in rows.items():
                            if k in ids or r.get('source') in ids:r['group']=d['group']
                        save()
                        return self.reply('已更新分组')
                    if self.path=='/check':
                        for k in ids:schedule(k)
                        return self.reply('已加入检查队列')
                    if active in ids:return self.reply('选中项正在读取，请稍后删除',400)
                    for k in ids:
                        if 'store' not in rows[k]:
                            for a,r in rows.items():
                                if 'store' in r and a.split('/')[0]==k.split('/')[0]:
                                    r.setdefault('excluded',[]).append(k)
                        del rows[k]
                        pending.discard(k)
                    save()
                    return self.reply(f'已删除 {len(ids)} 项')
            h=d['hook'].strip()
            platform=d['platform']
            if not h and platform=='飞书' and key.exists():h=key.read_text('utf-8-sig').strip()
            if not re.fullmatch(patterns[platform],h):return self.reply('请填写所选平台的完整机器人 Webhook',400)
            if self.path=='/test':
                try:send(h,'【ASIN 测试】连接成功，商品变更提醒将发到此群。')
                except Exception:return self.reply('发送失败，请核对地址、网络及机器人安全设置',400)
                return self.reply('测试已发送，请在群里确认')
            if self.path!='/add':raise ValueError()
            opt={f:d.get(f,'') for f in config}
            opt['postal']=str(opt['postal']).strip()
            opt['currency']=str(opt['currency']).strip().upper()
            if not re.fullmatch(r'[A-Za-z0-9 -]{0,12}',opt['postal']) or not re.fullmatch(r'(?:[A-Z]{3})?',opt['currency']):return self.reply('请检查邮编和三位币种代码，如 JPY、USD',400)
            opt['hook']=h
            if opt['group'] not in ['自有','竞品']:raise ValueError()
            if not opt['fields'] or not set(opt['fields'])<=set(fields):return self.reply('请至少勾选一项监控内容',400)
            if not 1<=int(opt['minutes'])<=10080 or not re.fullmatch(r'(|(?:[01]\d|2[0-3]):[0-5]\d)',opt['at']):raise ValueError()
            opt['minutes']=int(opt['minutes'])
            link=d['store'].strip()
            site=d['site']
            ids={a for a in re.split(r'[\s,，;；、]+',d['asin'].strip().upper()) if a}
            if site not in sites or any(not re.fullmatch('[A-Z0-9]{10}',a) for a in ids):return self.reply('每个 ASIN 需要 10 位字母或数字',400)
            names=[site+'/'+a for a in sorted(ids)]
            if link:
                try:s=domain(link)
                except ValueError:return self.reply('请填写 Amazon 店铺完整 https 链接，如 /stores/ 或 /sp?seller=…',400)
                names.append(s+'/store-'+hashlib.sha256(link.encode()).hexdigest()[:16])
            if not names:return self.reply('请填写 ASIN 或店铺链接',400)
            with lock:
                if active in names:return self.reply('正在读取，请稍后更新',400)
                for k in names:
                    r=rows.setdefault(k,{})
                    if any(r.get(f,'')!=opt[f] for f in ('postal','currency')):
                        for f in ('old','candidate','missing'):r.pop(f,None)
                    r.update(opt)
                    if '/store-' in k:
                        r['store']=link
                        for child in rows.values():
                            if child.get('source')==k:child.update(opt)
                    else:r.pop('source',None)
                    schedule(k)
                save()
            return self.reply(f'已添加或更新 {len(names)} 项，首次检查已排队')
        except (ValueError,KeyError,TypeError,AttributeError):self.reply('请检查输入内容与时间设置',400)
if __name__=='__main__':
    try:server=ThreadingHTTPServer(('127.0.0.1',18736),Handler)
    except OSError:
        print('Port 18736 busy. Check existing window.')
        sys.exit(1)
    for f in (worker,timer):threading.Thread(target=f,daemon=True).start()
    print(origin,'Keep this window open. Ctrl+C to stop.')
    if '--silent' not in sys.argv:webbrowser.open(origin)
    server.serve_forever()

