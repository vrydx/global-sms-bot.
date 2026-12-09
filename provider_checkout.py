"""Funded StarsAPI and Portals customer checkout. No provider write occurs without a durable paid order."""
import datetime
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal, ROUND_CEILING
import premium

OID=re.compile(r'(sapi|papi):[A-Za-z0-9_-]{20,50}')
UUID=re.compile(r'[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}')
PROVIDER_ID=re.compile(r'[A-Za-z0-9_-]{1,128}')
USERNAME=re.compile(r'[A-Za-z][A-Za-z0-9_]{2,31}')
wake=threading.Event()
portal_lock=threading.Lock()
portal_last=0.0
SAFE_NO_SPEND={'INSUFFICIENT_BALANCE','INVALID_API_KEY','IP_NOT_ALLOWED','CASHIER_INACTIVE','MISSING_SEED','MISSING_USERNAME','INVALID_MONTHS','AMOUNT_TOO_LOW','AMOUNT_TOO_HIGH','INVALID_CURRENCY','ALREADY_PREMIUM','USER_NOT_FOUND','SEQNO_UNAVAILABLE','WALLET_FROZEN'}
PORTAL_DENIAL={'PARTNER_INVALID_KEY','PARTNER_KEY_DISABLED','PARTNER_USER_BANNED','PARTNER_SUBSCRIPTION_REQUIRED','PARTNER_SUBSCRIPTION_EXPIRED','PARTNER_READ_ONLY','PARTNER_FREE_PLAN_CONDITIONS'}
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def decimal(value):
    if not isinstance(value,str) or not re.fullmatch(r'\d{1,12}(?:\.\d{1,8})?',value):
        raise ValueError('Invalid provider amount')
    return Decimal(value)

def fmt(value):
    return format(value,'f')

def provider_id(value):
    if type(value) is int and value>0:
        value=str(value)
    if not isinstance(value,str) or not PROVIDER_ID.fullmatch(value):
        raise ValueError('Missing provider order ID')
    return value

def prefix(oid):
    m=OID.fullmatch(oid or '')
    if not m:
        raise ValueError('Invalid order ID')
    return m[1]

def enabled(p,uid):
    if type(uid) is not int or uid<=0 or not premium.bridge_configured() or os.getenv('PREMIUM_DB_MODE')!='durable' or not premium.support() or premium.markup_percent()!=10:
        return False
    if p=='sapi':
        return os.getenv('STARSAPI_SALES_ENABLED')=='1' and bool(os.getenv('FRAGMENT_PROVIDER_API_KEY','').strip())
    return p=='papi' and os.getenv('PORTALS_SALES_ENABLED')=='1' and os.getenv('PORTALS_WRITE_CONFIRMED')=='1' and bool(os.getenv('NFT_PROVIDER_API_KEY','').strip())

def request(root,path,headers,body=None,timeout=3,post=False):
    req=urllib.request.Request(root+path,data=(json.dumps(body).encode() if body is not None else b'') if post else None,headers={**headers,'Accept':'application/json','Content-Type':'application/json','User-Agent':'DigitalMarket/1.0'},method='POST' if post else 'GET')
    try:
        response=urllib.request.build_opener(NoRedirect()).open(req,timeout=timeout)
    except urllib.error.HTTPError as error:
        response=error
    with response:
        status=response.code
        data=response.read(1000001)
    if len(data)>1000000:
        raise ValueError('Provider response too large')
    data=json.loads(data)
    if not isinstance(data,dict):
        raise ValueError('Provider response invalid')
    return status,data

def sapi(path,body=None,oid=None):
    key=os.getenv('FRAGMENT_PROVIDER_API_KEY','').strip()
    if not key:
        raise ValueError('Missing StarsAPI key')
    read=path in ('/wallet/calculate','/wallet/balance','/stars/pricing','/premium/pricing') or path.startswith('/searchUser?username=')
    status_route=path.startswith('/order/') and PROVIDER_ID.fullmatch(path[7:])
    write=path in ('/stars/buy','/premium/buy')
    if not (read or status_route or write) or write and (not oid or prefix(oid)!='sapi'):
        raise ValueError('Invalid StarsAPI route')
    headers={'X-API-Key':key}
    if write:
        headers['Idempotency-Key']=oid
    return request('https://starsapi.uz',path,headers,body,timeout=30 if write else 2.5,post=not status_route)

def sapi_read(path,body=None):
    status,data=sapi(path,body)
    if status!=200 or data.get('ok') is not True or not isinstance(data.get('result'),dict):
        raise ValueError('StarsAPI read unavailable')
    return data['result']

def papi(path,body=None):
    global portal_last
    key=os.getenv('NFT_PROVIDER_API_KEY','').strip()
    if not key:
        raise ValueError('Missing Portals key')
    allowed=path in ('/market/config','/users/wallets/') or path.startswith('/nfts/search?') or path.startswith('/nfts/owned?') or path.startswith('/nfts/withdrawals/statuses?')
    write=path in ('/nfts','/nfts/withdraw') and isinstance(body,dict)
    if not (allowed or write):
        raise ValueError('Invalid Portals route')
    # Share the storefront's free-plan throttle to avoid competing for its request quota.
    import bot
    with bot._portals_lock:
        delay=1.1-(time.monotonic()-bot._portals_last_request)
        if delay>0:
            time.sleep(delay)
        bot._portals_last_request=time.monotonic()
        return request('https://portal-market.com/partners',path,{'Authorization':'partners '+key},body,timeout=15 if write else 2.5,post=write)

def papi_read(path):
    status,data=papi(path)
    if status!=200:
        raise ValueError('Portals read unavailable')
    return data

def amount_field(kind):
    if kind=='stars':
        return 'amount'
    if kind=='premium':
        return 'months'
    raise ValueError('Invalid product')

def stars_snapshot(kind,amount,username,quote=None,check_recipient=True):
    field=amount_field(kind)
    if type(amount) is not int or (kind=='stars' and not 50<=amount<=1000) or (kind=='premium' and amount not in (3,6,12)) or not USERNAME.fullmatch(username):
        raise ValueError('Outside launch limits')
    if check_recipient:
        person=sapi_read('/searchUser?username='+urllib.parse.quote(username,safe=''))
        if str(person.get('username','')).lstrip('@').lower()!=username.lower() or (kind=='premium' and person.get('is_premium') is not False):
            raise ValueError('Recipient unavailable')
    q=quote if quote is not None else sapi_read('/'+kind+'/pricing',{field:amount})
    c=sapi_read('/wallet/calculate')
    asset=q.get('currency')
    if q.get(field)!=amount or asset not in ('ton','usdt') or c.get('currency')!=asset or c.get('gas_ok') is not True:
        raise ValueError('Cashier not funded')
    usd=decimal(q['total']['usd']).quantize(Decimal('.000001'),rounding=ROUND_CEILING)
    cost=decimal(q['total']['selected'])
    gas=decimal(c.get('gas_reserve_ton','0.05'))
    if not 0<usd<=25 or not 0<cost or not Decimal('.05')<=gas<=1:
        raise ValueError('Invalid quote')
    balance=decimal(c['balance_'+asset])
    if asset=='ton':
        cost+=gas
    elif decimal(c['balance_ton'])<gas:
        raise ValueError('No gas reserve')
    if balance<cost:
        raise ValueError('Insufficient reserve')
    if kind=='stars':
        maximum=c.get('stars',{}).get('max_amount')
        if type(maximum) is not int or maximum<amount:
            raise ValueError('Package not funded')
    else:
        packages=c.get('premium',{}).get('packages',[])
        if not isinstance(packages,list) or not any(isinstance(x,dict) and x.get('months')==amount for x in packages):
            raise ValueError('Premium not funded')
    import bot
    price=bot.fragment_price(usd)
    if not 1<=price<=10000:
        raise ValueError('Price outside launch limits')
    return {'kind':kind,'username':username,'amount':amount,'price':price,'cost_usd':fmt(usd),'asset':asset,'asset_cost':fmt(cost)},balance

def portal_listing(item):
    if not isinstance(item,dict) or not UUID.fullmatch(str(item.get('id',''))) or item.get('status')!='listed' or item.get('is_owned') is not False or 'ton_address' not in item or item.get('ton_address'):
        raise ValueError('Unavailable gift')
    if item.get('unlocks_at'):
        t=datetime.datetime.fromisoformat(item['unlocks_at'].replace('Z','+00:00'))
        if t.tzinfo is None or t.timestamp()>time.time():
            raise ValueError('Locked gift')
    name=item.get('name')
    n=item.get('external_collection_number')
    if not isinstance(name,str) or not name.strip() or type(n) is not int or n<=0:
        raise ValueError('Invalid gift label')
    p=decimal(item['price'])
    if not 0<p<=15:
        raise ValueError('Outside launch limits')
    return {'nft_id':item['id'],'label':(' '.join(name.split())+' #'+str(n))[:150],'listing_price':fmt(p)}

def portal_search(nft_id=None):
    query={'status':'listed','is_owned':'false','mint_status':'not_minted','limit':20,'sort_by':'price asc'}
    if nft_id:
        if not UUID.fullmatch(nft_id):
            raise ValueError('Invalid NFT ID')
        query['ids']=nft_id
    result=papi_read('/nfts/search?'+urllib.parse.urlencode(query))
    items=result.get('results')
    if not isinstance(items,list):
        raise ValueError('Invalid listing response')
    out=[]
    for item in items[:20]:
        try:
            p=portal_listing(item)
            if not nft_id or p['nft_id'].lower()==nft_id.lower():
                out.append(p)
        except (ValueError,KeyError,TypeError,ArithmeticError):
            continue
    return out

def portal_snapshot(nft_id):
    items=portal_search(nft_id)
    if len(items)!=1:
        raise ValueError('Gift sold or unavailable')
    p=items[0]
    balance=decimal(papi_read('/users/wallets/')['balance'])
    rate=decimal(papi_read('/market/config')['usd_course'])
    cost=decimal(p['listing_price'])+Decimal('.35')
    # Retain the free-plan minimum even after purchasing and withdrawing.
    if balance<cost+Decimal(10):
        raise ValueError('Portals reserve below minimum')
    import bot
    markup,reserve,reward=bot.nft_pricing_config()
    price=bot.nft_quote_stars(decimal(p['listing_price']),rate,markup,reserve,reward)
    if not 1<=price<=10000 or rate<=0 or cost*rate>25:
        raise ValueError('Outside launch limits')
    return {**p,'price':price,'asset_cost':fmt(cost)},balance-Decimal(10)

def create(p,uid,quote):
    oid=p+':'+secrets.token_urlsafe(24)
    if premium.bridge(p+'_create',uid=uid,id=oid,**quote).get('ok') is not True:
        raise ValueError('Order could not be recorded')
    return oid

def stars_offer(uid,kind,amount,username,quote):
    if not enabled('sapi',uid):
        return None
    record,_=stars_snapshot(kind,amount,username,quote,check_recipient=False)
    oid=create('sapi',uid,record)
    return {'text':'🛒 Xarid • '+str(record['price'])+' ⭐','callback_data':'providerpay:'+oid}

def catalog(uid):
    import bot
    rows=[]
    title='💎 Portals NFT • jonli katalog'
    try:
        for item in portal_search()[:8]:
            rows.append([{'text':item['label']+' • '+item['listing_price']+' GRAM','callback_data':'papick:'+item['nft_id']}])
        if not rows:
            title+='\nMos NFT topilmadi.'
        if not enabled('papi',uid):
            title+='\nAvtomatik xarid provayder ruxsati va zaxirasi tasdiqlanganda ochiladi.'
    except Exception:
        title+='\nProvayderga kirish tasdiqlanmadi. Pul olinmaydi.'
    rows.append([{'text':'Portals rasmiy bozor','url':'https://t.me/portals'}])
    rows.append([{'text':'⬅️ NFT','callback_data':'nft'}])
    return bot.screen(title,rows)

def portal_offer(uid,nft_id):
    import bot
    rows=[[{'text':'⬅️ NFT katalogi','callback_data':'papi_catalog'}]]
    if not enabled('papi',uid):
        return bot.screen('Portals avtomatik xarid ruxsati hali tasdiqlanmagan. Pul olinmaydi.',rows)
    try:
        q,_=portal_snapshot(nft_id)
        oid=create('papi',uid,q)
        rows.insert(0,[{'text':'🛒 Roziman • '+str(q['price'])+' ⭐','callback_data':'providerpay:'+oid}])
        return bot.screen(q['label']+'\nNarx: '+str(q['price'])+' ⭐\nNFT to‘lovchi Telegram hisobiga yuboriladi. Yangi oluvchiga transfer vaqtincha ushlanishi mumkin. /terms /paysupport',rows)
    except Exception:
        return bot.screen('NFT, narx yoki zaxira tasdiqlanmadi. Pul olinmaydi.',rows)

def label(row):
    return row['label'] if prefix(row['id'])=='papi' else (str(row['amount'])+' Stars' if row['kind']=='stars' else 'Premium '+str(row['amount'])+' oy')

def message(send,uid,text):
    return send('sendMessage',{'chat_id':uid,'text':text})

def invoice(uid,oid,send):
    try:
        p=prefix(oid)
        if not enabled(p,uid):
            raise ValueError('Disabled')
        row=premium.bridge(p+'_lookup',uid=uid,id=oid).get('row')
        if not row or row['state']!='new':
            raise ValueError('Invalid order')
        title=label(row)[:32]
        recipient='@'+row['username'] if p=='sapi' else 'shu Telegram hisobiga'
        send('sendInvoice',{'chat_id':uid,'title':title,'description':('Qabul qiluvchi: '+recipient+'. To‘lovdan keyin avtomatik yetkazish. /terms /paysupport')[:255],'payload':oid,'provider_token':'','currency':'XTR','prices':[{'label':title,'amount':row['price']}],'start_parameter':secrets.token_hex(12)})
    except Exception:
        message(send,uid,'Buyurtma tasdiqlanmadi. Pul olinmadi. Qayta tanlang.')

def snapshot(row):
    if prefix(row['id'])=='sapi':
        q,b=stars_snapshot(row['kind'],row['amount'],row['username'])
        if q['asset']!=row['asset'] or decimal(q['cost_usd'])>decimal(row['cost_usd']):
            raise ValueError('Price changed')
    else:
        q,b=portal_snapshot(row['nft_id'])
        if decimal(q['listing_price'])!=decimal(row['listing_price']):
            raise ValueError('Listing price changed')
    if decimal(q['asset_cost'])>decimal(row['asset_cost']) or b<decimal(row['asset_cost']) or q['price']>row['price']:
        raise ValueError('Price or reserve changed')
    return q,b

def precheckout(q,send):
    ok=False
    try:
        oid=q['invoice_payload']; p=prefix(oid); uid=q['from']['id']
        if enabled(p,uid) and q['currency']=='XTR':
            row=premium.bridge(p+'_lookup',uid=uid,id=oid).get('row')
            if row and row['price']==q['total_amount']:
                live,b=snapshot(row)
                fields={'asset':live['asset'],'live_usd':live['cost_usd']} if p=='sapi' else {}
                ok=premium.bridge(p+'_reserve',uid=uid,id=oid,amount=q['total_amount'],currency='XTR',query_id=q['id'],balance=fmt(b),live_cost=live['asset_cost'],**fields).get('ok') is True
    except Exception:
        pass
    answer={'pre_checkout_query_id':q['id'],'ok':ok}
    if not ok:
        answer['error_message']='Narx, ruxsat yoki zaxira tasdiqlanmadi. Pul olinmadi.'
    send('answerPreCheckoutQuery',answer)

def payment(msg,send):
    d=msg['successful_payment']; uid=msg.get('from',{}).get('id')
    if msg.get('chat',{}).get('type')!='private' or msg['chat'].get('id')!=uid or type(uid) is not int or d.get('currency')!='XTR':
        return
    oid=d['invoice_payload']; p=prefix(oid)
    r=premium.bridge(p+'_claim',uid=uid,id=oid,amount=d['total_amount'],currency='XTR',charge=d['telegram_payment_charge_id'])
    if r.get('duplicate'):
        return
    if r.get('ok') is True:
        wake.set()
    message(send,uid,'To‘lov qayd etildi. /providerorders orqali kuzating.' if r.get('ok') is True else 'To‘lov tekshiruvda. /paysupport')

def transition(row,state,**extra):
    return premium.bridge(prefix(row['id'])+'_transition',uid=row['uid'],id=row['id'],charge=row['charge'],**{'from':row['state'],'to':state},**extra).get('row')

def notify(row,send,text):
    try:
        message(send,row['uid'],text)
    except Exception:
        pass

def review(row,send):
    if transition(row,'review'):
        notify(row,send,'Buyurtma natijasi qo‘lda tekshiriladi. Takroriy xarid qilinmaydi. /paysupport')

def refund(row,send):
    r=transition(row,'refunding')
    if not r:
        return
    try:
        done=send('refundStarPayment',{'user_id':r['uid'],'telegram_payment_charge_id':r['charge']}) is True
    except Exception:
        done=False
    if transition(r,'refunded' if done else 'review'):
        notify(r,send,'✅ Stars qaytarildi.' if done else 'Qaytarish tekshiruvda. /paysupport')

def stars_submit(row,send):
    field=amount_field(row['kind'])
    status,data=sapi('/'+row['kind']+'/buy',{'username':row['username'],field:row['amount'],'currency':row['asset'],'wait':False},row['id'])
    detail=data.get('data')
    if isinstance(detail,dict) and detail.get('order_id') is not None and (data.get('success') is True or data.get('status')=='PENDING'):
        if ('username' in detail and str(detail['username']).lstrip('@').lower()!=row['username'].lower()) or (field in detail and detail[field]!=row['amount']):
            return review(row,send)
        transition(row,'pending',provider_id=provider_id(detail['order_id']))
        return
    if data.get('success') is False and data.get('error_code') in SAFE_NO_SPEND and not (isinstance(detail,dict) and detail.get('order_id')):
        return refund(row,send)
    review(row,send)

def stars_poll(row,send):
    oid=provider_id(row['provider_id'])
    status,data=sapi('/order/'+oid)
    if status!=200 or data.get('success') is not True or not isinstance(data.get('order'),dict):
        return
    order=data['order']
    if provider_id(order.get('order_id'))!=oid or str(order.get('type','')).lower()!=row['kind'] or order.get('months',order.get('amount'))!=row['amount'] or ('username' in order and str(order['username']).lstrip('@').lower()!=row['username'].lower()):
        return review(row,send)
    if order.get('status')=='SUCCESS':
        if transition(row,'fulfilled'):
            notify(row,send,'✅ '+label(row)+' @'+row['username']+' ga yetkazildi.')
    elif order.get('status')=='FAILED':
        refund(row,send)

def portal_submit(row,send):
    status,data=papi('/nfts',{'nft_details':[{'id':row['nft_id'],'price':row['listing_price']}]})
    if status in (401,403) and data.get('code') in PORTAL_DENIAL:
        return refund(row,send)
    if status!=200:
        return review(row,send)
    results=data.get('purchase_results')
    matches=[x for x in results if isinstance(x,dict) and x.get('id')==row['nft_id']] if isinstance(results,list) else []
    if data.get('total_requested')==1 and data.get('total_purchased')==1 and len(matches)==1 and matches[0].get('status')=='success' and decimal(data['total_spent'])==decimal(row['listing_price']):
        transition(row,'owned')
    elif data.get('total_requested')==1 and data.get('total_purchased')==0 and data.get('total_failed')==1 and decimal(data['total_spent'])==0:
        refund(row,send)
    else:
        review(row,send)

def portal_withdraw(row,send):
    data=papi_read('/nfts/owned?'+urllib.parse.urlencode({'ids':row['nft_id'],'limit':1}))
    items=data.get('nfts')
    if not isinstance(items,list) or not any(x.get('id')==row['nft_id'] and x.get('is_owned') is True and x.get('status')=='unlisted' and not x.get('ton_address') for x in items if isinstance(x,dict)):
        return review(row,send)
    if decimal(papi_read('/users/wallets/')['balance'])<Decimal('10.35'):
        return review(row,send)
    r=transition(row,'withdrawing')
    if not r:
        return
    try:
        status,data=papi('/nfts/withdraw',{'gift_ids':[r['nft_id']],'recipient_id':r['uid'],'unsafe_transfer':False})
        ids=data.get('withdrawals_ids')
        if status==200 and isinstance(ids,list) and len(ids)==1 and type(ids[0]) is int and ids[0]>0:
            transition(r,'pending',provider_id=str(ids[0]))
        else:
            review(r,send)
    except Exception:
        # Withdrawal API does not document idempotency; never blindly resubmit.
        review(r,send)

def portal_poll(row,send):
    oid=provider_id(row['provider_id'])
    if not oid.isdecimal():
        return review(row,send)
    data=papi_read('/nfts/withdrawals/statuses?'+urllib.parse.urlencode({'ids':oid}))
    matches=[x for x in data.get('statuses',[]) if isinstance(x,dict) and str(x.get('id'))==oid and x.get('nft_id')==row['nft_id']]
    if len(matches)!=1:
        return
    status=matches[0].get('status')
    if status=='completed' and matches[0].get('details')=='gift transferred successfully':
        if transition(row,'fulfilled'):
            notify(row,send,'✅ '+label(row)+' Telegram hisobingizga yuborildi.')
    elif status in ('errored','recovered','unknown') or status=='completed':
        review(row,send)

def stale(row):
    try:
        t=datetime.datetime.fromisoformat(row['updated_at'].replace('Z','+00:00'))
        return t.tzinfo is not None and time.time()-t.timestamp()>180
    except (KeyError,TypeError,ValueError):
        return False

def reconcile(row,send):
    p=prefix(row['id']); state=row['state']
    if state in ('submitted','withdrawing','refunding'):
        # A previous process may have made a successful non-repeatable call.
        if stale(row):
            review(row,send)
        return
    if state=='pending':
        return stars_poll(row,send) if p=='sapi' else portal_poll(row,send)
    if state=='owned':
        if not enabled(p,row['uid']):
            return review(row,send)
        return portal_withdraw(row,send)
    if state!='paid':
        return
    try:
        if not enabled(p,row['uid']):
            raise ValueError('Disabled')
        snapshot(row)
    except Exception:
        return refund(row,send) # No provider purchase has been attempted.
    r=transition(row,'submitted')
    if not r:
        return
    try:
        if p=='sapi':
            stars_submit(r,send)
        else:
            portal_submit(r,send)
    except Exception:
        review(r,send) # Never retry an ambiguous debit or refund blindly.

def worker(send):
    while True:
        for p in ('sapi','papi'):
            try:
                for row in premium.bridge(p+'_pending').get('rows',[]):
                    try:
                        reconcile(row,send)
                    except Exception as e:
                        print('Provider reconciliation '+p+': '+type(e).__name__,flush=True)
            except Exception:
                pass
        wake.wait(5)
        wake.clear()

def orders(uid):
    states={'new':'To‘lov kutilmoqda','approved':'Tasdiqlandi','paid':'To‘langan','submitted':'Yetkazilmoqda','owned':'Sotib olindi','withdrawing':'Yuborilmoqda','pending':'Jarayonda','fulfilled':'Bajarildi','review':'Tekshiruvda','refunding':'Qaytarilmoqda','refunded':'Qaytarildi'}
    lines=['📋 StarsAPI / Portals buyurtmalari']
    for p in ('sapi','papi'):
        for row in premium.bridge(p+'_list',uid=uid).get('rows',[]):
            lines.append(label(row)+' • '+str(row['price'])+' ⭐ • '+states.get(row['state'],'Tekshiruvda'))
    if len(lines)==1:
        lines.append('Buyurtma yo‘q.')
    return '\n'.join(lines)

def selftest():
    from unittest.mock import patch,Mock
    s={'id':'sapi:'+'a'*32,'uid':42,'state':'submitted','charge':'test','kind':'stars','username':'example_user','amount':100,'asset':'ton','asset_cost':'1.1','cost_usd':'1.53','price':140}
    n={'id':'papi:'+'b'*32,'uid':42,'state':'submitted','charge':'test','nft_id':'00000000-0000-4000-8000-000000000001','label':'Gift #1','listing_price':'1.5','asset_cost':'1.85','price':200}
    with patch(__name__+'.sapi',return_value=(202,{'success':None,'status':'PENDING','data':{'order_id':'ABC123'}})) as api,patch(__name__+'.transition') as t:
        stars_submit(s,Mock())
        assert api.call_args.args[2]==s['id']
        t.assert_called_once_with(s,'pending',provider_id='ABC123')
    with patch(__name__+'.sapi',return_value=(200,{'success':True,'order':{'order_id':'ABC123','type':'STARS','amount':100,'status':'SUCCESS'}})),patch(__name__+'.transition',return_value=True) as t,patch(__name__+'.notify'):
        stars_poll({**s,'state':'pending','provider_id':'ABC123'},Mock())
        assert t.call_args.args[1]=='fulfilled'
    with patch(__name__+'.sapi',return_value=(400,{'success':False,'error_code':'INSUFFICIENT_BALANCE'})),patch(__name__+'.refund') as r:
        stars_submit(s,Mock()); r.assert_called_once()
    with patch(__name__+'.sapi',return_value=(500,{'success':False,'error_code':'INTERNAL_ERROR'})),patch(__name__+'.review') as r,patch(__name__+'.refund') as rf:
        stars_submit(s,Mock());r.assert_called_once();rf.assert_not_called()
    with patch(__name__+'.papi',return_value=(200,{'total_requested':1,'total_purchased':1,'total_spent':'1.5','purchase_results':[{'id':n['nft_id'],'status':'success'}]})),patch(__name__+'.transition') as t:
        portal_submit(n,Mock());t.assert_called_once_with(n,'owned')
    with patch(__name__+'.papi_read',return_value={'statuses':[{'id':123,'nft_id':n['nft_id'],'status':'completed','details':'gift transferred successfully'}]}),patch(__name__+'.transition',return_value=True) as t,patch(__name__+'.notify'):
        portal_poll({**n,'state':'pending','provider_id':'123'},Mock());assert t.call_args.args[1]=='fulfilled'
    for row in (s,n):
        with patch(__name__+'.enabled',return_value=True),patch(__name__+'.snapshot',side_effect=ValueError('zero reserve')),patch(__name__+'.refund') as r,patch(__name__+'.sapi') as a,patch(__name__+'.papi') as b:
            reconcile({**row,'state':'paid'},Mock());r.assert_called_once();a.assert_not_called();b.assert_not_called()
    with patch.object(premium,'bridge',return_value={'duplicate':True}),patch.object(wake,'set') as w:
        payment({'from':{'id':42},'chat':{'id':42,'type':'private'},'successful_payment':{'invoice_payload':s['id'],'currency':'XTR','total_amount':140,'telegram_payment_charge_id':'test'}},Mock());w.assert_not_called()
    return 'PASS: StarsAPI and Portals checkout state transitions, pending delivery, zero reserve, duplicate receipt, ambiguous payment guard; no purchases made'
