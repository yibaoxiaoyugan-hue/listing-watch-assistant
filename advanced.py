from html.parser import HTMLParser
import json,re,hashlib
class Node:
    def __init__(self,tag='',attrs=()):
        self.tag=tag;self.a=dict(attrs);self.children=[];self.parts=[]
    def text(self):return ' '.join(' '.join(self.parts).split())
    def walk(self):
        yield self
        for n in self.children:yield from n.walk()
class Tree(HTMLParser):
    def __init__(self):
        super().__init__();self.root=Node();self.stack=[self.root]
    def handle_starttag(self,t,a):
        n=Node(t,a);self.stack[-1].children.append(n)
        if t not in ('img','input','br','hr','meta','link','source','wbr','area','base','embed','param','track'):self.stack.append(n)
    def handle_endtag(self,t):
        for i in range(len(self.stack)-1,0,-1):
            if self.stack[i].tag==t:self.stack=self.stack[:i];break
    def handle_data(self,s):
        if self.stack[-1].tag not in ('script','style'):
            for n in self.stack:n.parts.append(s)
def image(n):
    d=n.a
    if d.get('data-old-hires'):return d['data-old-hires']
    try:
        x=json.loads(d.get('data-a-dynamic-image','{}'))
        if x:return max(x,key=lambda k:x[k][0]*x[k][1])
    except (ValueError,TypeError,IndexError):pass
    return d.get('src','')
def advanced(html):
    p=Tree();p.feed(html)
    nodes=list(p.root.walk())
    def find(*ids):return next((n for n in nodes if n.a.get('id') in ids),None)
    out={}
    def text(field,*ids):
        n=find(*ids)
        if n and n.text():out[field]=n.text()
    text('五点描述','feature-bullets')
    text('星级','acrPopover','averageCustomerReviews')
    if '星级' in out:
        m=re.search(r'\d[\d.,]*',out['星级'])
        if m:out['星级']=m[0]
        else:out.pop('星级')
    n=find('acrCustomerReviewText')
    if n:
        m=re.search(r'[\d][\d,\.\s]*',n.text())
        if m:out['评论数量']=re.sub(r'\D','',m[0])
    text('Coupon','couponText','couponFeature','couponText_feature_div','coupons_feature_div','couponsInBuybox_feature_div')
    promotions=[]
    for ident in ('promoPriceBlockMessage_feature_div','promotions_feature_div','savingsPercentage','dealBadge_feature_div','snsPriceBlock_feature_div'):
        node=find(ident)
        if node and node.text():promotions.append(node.text())
    if promotions:out['优惠信息']=' | '.join(dict.fromkeys(promotions))
    text('Buy Box 卖家','sellerProfileTriggerId','merchant-info','tabular-buybox-truncate-1')
    text('跟卖报价入口','aod-ingress-link','olp_feature_div')
    if '跟卖报价入口' in out:
        m=re.search(r'\((\d+)\)|(?:from|从)\s*(\d+)\s*(?:other|个)',out.pop('跟卖报价入口'),re.I)
        if m:out['报价数量']=next(v for v in m.groups() if v)
    n=find('SalesRank')
    if n and n.text():out['BSR']=n.text()
    else:
        for n in nodes:
            if n.tag in ('tr','li') and re.search(r'Best Sellers Rank|売れ筋ランキング|Amazon 売れ筋|畅销商品排名|Bestseller-Rang',n.text(),re.I):
                out['BSR']=n.text();break
    n=find('landingImage','imgBlkFront')
    if n and image(n):out['主图']=image(n)
    gallery=find('altImages')
    if gallery:
        imgs=[image(i) for i in gallery.walk() if i.tag=='img' and image(i) and not any(x in image(i) for x in ('play-icon','sprite','transparent','360'))]
        if imgs:out['副图']=json.dumps(imgs[1:],ensure_ascii=False)
    a=find('aplus','aplus_feature_div','aplus3p_feature_div')
    if a:
        content=a.text()+'|'+json.dumps([image(i) for i in a.walk() if i.tag=='img'],ensure_ascii=False)
        if content.strip('| []'):out['A+']=hashlib.sha256(content.encode()).hexdigest()
    m=re.search(r'"parentAsin"\s*:\s*"([A-Z0-9]{10})"',html)
    if m:out['父ASIN']=m[1]
    for name in ('dimensionToAsinMap','asinVariationValues'):
        m=re.search(r'"'+name+r'"\s*:\s*',html)
        if m:
            try:
                d,_=json.JSONDecoder().raw_decode(html[m.end():])
                ids=sorted(set(re.findall(r'\b[A-Z0-9]{10}\b',json.dumps(d))))
                if ids:out['变体ASIN']=','.join(ids)
            except ValueError:pass
    return out
