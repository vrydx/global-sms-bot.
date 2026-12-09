"""Funded StarsAPI customer checkout. No provider write occurs without a durable paid order."""
import datetime
from concurrent.futures import ThreadPoolExecutor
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

OID=re.compile(r'(sapi):[A-Za-z0-9_-]{20,50}')
PROVIDER_ID=re.compile(r'[A-Za-z0-9_-]{1,128}')
USERNAME=re.compile(r'[A-Za-z][A-Za-z0-9_]{2,31}')
wake=threading.Event()
SAFE_NO_SPEND={'INSUFFICIENT_BALANCE','INVALID_API_KEY','IP_NOT_ALLOWED','CASHIER_INACTIVE','MISSING_SEED','MISSING_USERNAME','INVALID_MONTHS','AMOUNT_TOO_LOW','AMOUNT_TOO_HIGH','INVALID_CURRENCY','ALREADY_PREMIUM','USER_NOT_FOUND','SEQNO_UNAVAILABLE','WALLET_FROZEN'}
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def decimal(value):
    if type(value) is int:
        value=str(value)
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
        return os.getenv('STARSAPI_SALES_ENABLED')=='1' and bool(os.getenv('FRAGMENT_PROVIDER_API_KEY','').strip()) and (os.getenv('STARSAPI_SALES_PUBLIC')=='1' or str(uid)==os.getenv('STARSAPI_PILOT_USER_ID','') or premium.pilot_allowed(uid))
    return False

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
    try:
        data=json.loads(data)
    except (ValueError,UnicodeError):
        if status in (502,503,504) and (not post or path in ('/wallet/calculate','/wallet/balance','/stars/pricing','/premium/pricing') or path.startswith('/searchUser?username=')):
            return status,{}
        raise ValueError('Provider response invalid') from None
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
    if status in (502,503,504):
        # Only read endpoints can be retried without risking a second purchase.
        time.sleep(.35)
        status,data=sapi(path,body)
    if status!=200 or data.get('ok') is not True or not isinstance(data.get('result'),dict):
        raise ValueError('StarsAPI read unavailable')
    return data['result']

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
    # Bound the network portion of pre-checkout; do not retry reads on that path.
    def read_once(path,body=None):
        status,data=sapi(path,body)
        if status!=200 or data.get('ok') is not True or not isinstance(data.get('result'),dict):
            raise ValueError('Provider read unavailable')
        return data['result']
    with ThreadPoolExecutor(max_workers=3) as pool:
        capacity=pool.submit(read_once,'/wallet/calculate')
        pricing=pool.submit(read_once,'/'+kind+'/pricing',{field:amount}) if quote is None else None
        person_result=pool.submit(read_once,'/searchUser?username='+urllib.parse.quote(username,safe='')) if check_recipient else None
        q=pricing.result() if pricing is not None else quote
        c=capacity.result()
        if person_result is not None:
            person=person_result.result()
            if str(person.get('username','')).lstrip('@').lower()!=username.lower() or (kind=='premium' and person.get('is_premium') is not False):
                raise ValueError('Recipient unavailable')
    asset=q.get('currency')
    if q.get(field)!=amount or asset not in ('ton','usdt') or c.get('currency')!=asset or c.get('gas_ok') is not True:
        raise ValueError('Cashier not funded')
    usd=decimal(q['total']['usd']).quantize(Decimal('.000001'),rounding=ROUND_CEILING)
    cost=decimal(q['total']['selected'])
    gas=Decimal('0.05')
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
    # The quoted USD/asset ratio also values the documented gas reserve when paying in TON.
    if asset=='ton':
        gas_usd=(gas*usd/decimal(q['total']['selected'])).quantize(Decimal('.000001'),rounding=ROUND_CEILING)
    else:
        # A USDT quote cannot value TON gas. Require a conservative configured allowance.
        gas_usd=decimal(os.getenv('STARSAPI_USDT_GAS_USD','1.00'))
        if gas_usd<Decimal('1.00'):
            raise ValueError('Gas allowance too small')
    price=bot.fragment_price(usd+gas_usd)
    if not 1<=price<=10000:
        raise ValueError('Price outside launch limits')
    return {'kind':kind,'username':username,'amount':amount,'price':price,'cost_usd':fmt(usd),'asset':asset,'asset_cost':fmt(cost)},balance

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

def label(row):
    return str(row['amount'])+' Stars' if row['kind']=='stars' else 'Premium '+str(row['amount'])+' oy'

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
        recipient='@'+row['username']
        send('sendInvoice',{'chat_id':uid,'title':title,'description':('Qabul qiluvchi: '+recipient+'. To‘lovdan keyin avtomatik yetkazish. /terms /paysupport')[:255],'payload':oid,'provider_token':'','currency':'XTR','prices':[{'label':title,'amount':row['price']}],'start_parameter':secrets.token_hex(12)})
    except Exception:
        message(send,uid,'Buyurtma tasdiqlanmadi. Pul olinmadi. Qayta tanlang.')

def snapshot(row):
    q,b=stars_snapshot(row['kind'],row['amount'],row['username'])
    if q['asset']!=row['asset'] or decimal(q['cost_usd'])>decimal(row['cost_usd']) or decimal(q['asset_cost'])>decimal(row['asset_cost']) or b<decimal(row['asset_cost']) or q['price']>row['price']:
        raise ValueError('Price or reserve changed')
    return q,b

def precheckout(q,send):
    ok=False
    started=time.monotonic()
    try:
        oid=q['invoice_payload']; p=prefix(oid); uid=q['from']['id']
        if enabled(p,uid) and q['currency']=='XTR':
            row=premium.bridge(p+'_lookup',uid=uid,id=oid).get('row')
            if row and row['price']==q['total_amount']:
                live,b=snapshot(row)
                fields={'asset':live['asset'],'live_usd':live['cost_usd']}
                if time.monotonic()-started<4:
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
        if ('username' in detail and str(detail['username']).lstrip('@').lower()!=row['username'].lower()) or (field in detail and detail[field]!=row['amount']) or (data.get('duplicate') is True and data.get('idempotent_replay') is not True):
            return review(row,send)
        transition(row,'pending',provider_id=provider_id(detail['order_id']))
        return
    if status in (400,401,403,404,409,422,429) and data.get('success') is False and data.get('error_code') in SAFE_NO_SPEND and not (isinstance(detail,dict) and detail.get('order_id')):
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

def stale(row):
    try:
        t=datetime.datetime.fromisoformat(row['updated_at'].replace('Z','+00:00'))
        return t.tzinfo is not None and time.time()-t.timestamp()>180
    except (KeyError,TypeError,ValueError):
        return False

def reconcile(row,send):
    p=prefix(row['id']); state=row['state']
    if state in ('submitted','refunding'):
        # A previous process may have made a successful non-repeatable call.
        if stale(row):
            review(row,send)
        return
    if state=='pending':
        return stars_poll(row,send)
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
        stars_submit(r,send)
    except Exception:
        review(r,send) # Never retry an ambiguous debit or refund blindly.

def worker(send):
    while True:
        for p in ('sapi',):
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
    lines=['📋 StarsAPI buyurtmalari']
    for p in ('sapi',):
        for row in premium.bridge(p+'_list',uid=uid).get('rows',[]):
            lines.append(label(row)+' • '+str(row['price'])+' ⭐ • '+states.get(row['state'],'Tekshiruvda'))
    if len(lines)==1:
        lines.append('Buyurtma yo‘q.')
    return '\n'.join(lines)

def selftest():
    from unittest.mock import patch,Mock
    s={'id':'sapi:'+'a'*32,'uid':42,'state':'submitted','charge':'test','kind':'stars','username':'example_user','amount':100,'asset':'ton','asset_cost':'1.1','cost_usd':'1.53','price':140}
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
    for row in (s,):
        with patch(__name__+'.enabled',return_value=True),patch(__name__+'.snapshot',side_effect=ValueError('zero reserve')),patch(__name__+'.refund') as r,patch(__name__+'.sapi') as a:
            reconcile({**row,'state':'paid'},Mock());r.assert_called_once();a.assert_not_called()
    with patch.object(premium,'bridge',return_value={'duplicate':True}),patch.object(wake,'set') as w:
        payment({'from':{'id':42},'chat':{'id':42,'type':'private'},'successful_payment':{'invoice_payload':s['id'],'currency':'XTR','total_amount':140,'telegram_payment_charge_id':'test'}},Mock());w.assert_not_called()
    with patch.object(premium,'bridge_configured',return_value=True),patch.object(premium,'support',return_value='@support'),patch.object(premium,'markup_percent',return_value=10),patch.dict(os.environ,{'PREMIUM_DB_MODE':'durable','STARSAPI_SALES_ENABLED':'1','STARSAPI_SALES_PUBLIC':'0','STARSAPI_PILOT_USER_ID':'42','FRAGMENT_PROVIDER_API_KEY':'test'}),patch.object(premium,'pilot_allowed',return_value=False):
        assert enabled('sapi',42) and not enabled('sapi',43)
        with patch(__name__+'.sapi',return_value=(200,{'ok':True,'result':{'currency':'ton','gas_ok':False}})):
            try:
                stars_snapshot('stars',100,'example_user',{'currency':'ton','amount':100},check_recipient=False)
            except ValueError:
                pass
            else:
                raise AssertionError('Unfunded order accepted')
    return 'PASS: StarsAPI checkout state transitions, pending delivery, zero reserve, duplicate receipt, ambiguous payment guard; no purchases made'
