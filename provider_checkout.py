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
import tgtools

OID=re.compile(r'(sapi|tapi):[A-Za-z0-9_-]{20,50}')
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
    elif isinstance(value,Decimal):
        value=format(value,'f')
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
    if p=='tapi':
        return os.getenv('TGTOOLS_SALES_ENABLED')=='1' and tgtools.configured() and str(uid)==os.getenv('TGTOOLS_PILOT_USER_ID','')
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
        data=json.loads(data,parse_float=Decimal)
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

def tgapi(path,body=None,oid=None):
    # Only documented routes on the merchant-confirmed host.
    get_ok=(path in ('/api/wallet','/api/purchase/prices') or re.fullmatch(r'/api/purchase/user/[A-Za-z][A-Za-z0-9_]{2,31}',path) or re.fullmatch(r'/api/transaction/[1-9][0-9]{0,18}',path))
    post_ok=(path=='/api/purchase/stars' and isinstance(body,dict) and prefix(oid)=='tapi' and body.get('trackingCode')==oid)
    if not tgtools.configured() or not ((get_ok and body is None) or post_ok):
        raise ValueError('Invalid TGTools route')
    key=os.environ['TGTOOLS_API_KEY'].strip()
    req=urllib.request.Request(tgtools.ROOT+path, data=json.dumps(body).encode() if post_ok else None,headers={'X-Api-Key':key,'Accept':'application/json','Content-Type':'application/json','User-Agent':'DigitalMarket/1.0'},method='POST' if post_ok else 'GET')
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=30 if post_ok else 2.5) as response:
        raw=response.read(500001)
        status=response.status
    if len(raw)>500000 or not 200<=status<300:
        raise ValueError('TGTools response unavailable')
    data=json.loads(raw,parse_float=Decimal)
    if not isinstance(data,dict) or any(data.get(k) is False for k in ('success','ok','isSuccess')):
        raise ValueError('TGTools response rejected')
    return data

def tg_recipient_result(raw,username):
    if any(raw.get(k) is False for k in ('success','ok','isSuccess')):
        return False
    for obj in tgtools.response_objects(raw):
        actual=obj.get('username')
        # TGTools documents this lookup's eligibility as Premium eligibility.
        # An explicit Stars denial, or a generic denial without matching Premium
        # ineligibility, remains a hard stop. A found username is not a delivery test.
        premium_only_denial=(obj.get('eligible') is False and obj.get('premiumEligible') is False)
        if (obj.get('found') is True and isinstance(actual,str) and actual.strip().lstrip('@').casefold()==username.casefold()
            and (obj.get('eligible') is not False or premium_only_denial)
            and obj.get('starsEligible') is not False and obj.get('isSuccess') is not False):
            return True
    return False

def tg_recipient(username):
    raw=tgapi('/api/purchase/user/'+urllib.parse.quote(username,safe=''))
    if tg_recipient_result(raw,username):
        return True
    raise ValueError('TGTools recipient unavailable')

def tg_recipient_probe():
    # Explicit merchant-selected recipient, otherwise configured support.
    target=os.getenv('TGTOOLS_PROBE_USERNAME','').strip().lstrip('@')
    if not target:
        support=premium.support()
        target=support.strip().removeprefix('https://t.me/').lstrip('@') if isinstance(support,str) else ''
    choices=[target] if USERNAME.fullmatch(target) else []
    results=[]
    for user in choices:
        try:
            raw=tgapi('/api/purchase/user/'+urllib.parse.quote(user,safe=''))
            if tg_recipient_result(raw,user):
                return True,'recipient username verified for Stars lookup (@'+user+')'
            # Record booleans only; never record personal profile or response values.
            flags=[]
            for obj in tgtools.response_objects(raw):
                for key in ('found','eligible','premiumEligible'):
                    if key in obj:
                        value=obj[key]
                        flags.append(key+'='+str(value) if type(value) is bool else key+'='+type(value).__name__)
                if 'username' in obj:
                    actual=obj['username']
                    flags.append('username_match='+str(isinstance(actual,str) and actual.strip().lstrip('@').casefold()==user.casefold()))
            results.append(','.join(flags) or 'unavailable')
        except Exception as error:
            results.append(type(error).__name__)
    return False,'recipient unavailable: '+'; '.join(results)

def ton_reference():
    # Use the existing provider's actual USD and TON quote for the same lot.
    # No guessed FX rate, or treating USDT as TON.
    status,data=sapi('/stars/pricing',{'amount':100})
    if status!=200 or data.get('ok') is not True or not isinstance(data.get('result'),dict):
        raise ValueError('TON reference unavailable')
    q=data['result']
    if q.get('amount')!=100 or not isinstance(q.get('total'),dict):
        raise ValueError('TON reference invalid')
    total=q['total']
    usd=decimal(total['usd'])
    ton=decimal(total['ton'] if 'ton' in total else total['selected'] if q.get('currency')=='ton' else None)
    if not 0<usd<=25 or not 0<ton<=30:
        raise ValueError('TON reference invalid')
    rate=usd/ton
    if not Decimal('.05')<=rate<=Decimal('100'):
        raise ValueError('TON reference outside bounds')
    return rate

_tg_catalog_cache=None
_tg_catalog_lock=threading.Lock()

def tg_calculate(kind,amount,prices,rate):
    if kind=='stars' and type(amount) is int and 50<=amount<=100000:
        unit=prices.get('stars_price_ton')
        ton=unit*amount if unit is not None else None
    elif kind=='premium' and type(amount) is int and amount in (3,6,12):
        ton=prices.get('premium_'+str(amount)+'m_ton')
    else:
        raise ValueError('Unsupported product')
    if ton is None or not 0<ton<=100000:
        raise ValueError('Positive TON price unavailable')
    reserve=(ton*Decimal('1.05')+Decimal('.10')).quantize(Decimal('.00000001'),rounding=ROUND_CEILING)
    usd=(reserve*rate*Decimal('1.05')).quantize(Decimal('.000001'),rounding=ROUND_CEILING)
    import bot
    return {'ton':ton,'reserve':reserve,'usd':usd,'price':bot.fragment_price(usd)}

def tg_catalog():
    # Short-lived display cache only; checkout always rechecks live provider data.
    global _tg_catalog_cache
    with _tg_catalog_lock:
        now=time.monotonic()
        if _tg_catalog_cache and now-_tg_catalog_cache[0]<45:
            return _tg_catalog_cache[1]
        if not tgtools.configured():
            return {}
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                price=pool.submit(tgapi,'/api/purchase/prices')
                fx=pool.submit(ton_reference)
                p=tgtools.parse_prices(price.result())
                rate=fx.result()
            rows={}
            for kind,amount in [('stars',n) for n in (50,100,250,500,1000,2500)]+[('premium',n) for n in (3,6,12)]:
                try:
                    rows[(kind,amount)]=tg_calculate(kind,amount,p,rate)
                except (ValueError,TypeError,ArithmeticError):
                    continue
            if rows:
                _tg_catalog_cache=(time.monotonic(),rows)
            return rows
        except Exception:
            return {}

def tg_quote(kind,amount,username):
    if kind!='stars' or type(amount) is not int or not 50<=amount<=100 or not USERNAME.fullmatch(username):
        raise ValueError('TGTools pilot limits')
    with ThreadPoolExecutor(max_workers=4) as pool:
        balance=pool.submit(tgapi,'/api/wallet')
        price=pool.submit(tgapi,'/api/purchase/prices')
        fx=pool.submit(ton_reference)
        recipient=pool.submit(tg_recipient,username)
        b=tgtools.parse_wallet(balance.result())
        p=tgtools.parse_prices(price.result())
        rate=fx.result()
        recipient.result()
    calculated=tg_calculate(kind,amount,p,rate)
    cost=calculated['reserve']
    usd=calculated['usd']
    if not 0<cost<=30 or not 0<usd<=25:
        raise ValueError('TGTools quote outside limits')
    price=calculated['price']
    if not 1<=price<=10000:
        raise ValueError('Price outside pilot limit')
    return {'kind':kind,'username':username,'amount':amount,'price':price,'cost_usd':fmt(usd),'asset':'ton','asset_cost':fmt(cost)},b

def tg_snapshot(kind,amount,username,quote=None,check_recipient=True):
    record,b=tg_quote(kind,amount,username)
    if b<decimal(record['asset_cost']):
        raise ValueError('Insufficient TGTools reserve')
    return record,b

def tg_readiness():
    # A read-only diagnostic: independent checks, no order or debit.
    balance=None
    unit=None
    rate=None
    recipient=False
    lines=[]
    with ThreadPoolExecutor(max_workers=4) as pool:
        tasks={
            'wallet':pool.submit(tgapi,'/api/wallet'),
            'pricing':pool.submit(tgapi,'/api/purchase/prices'),
            'TON/USD reference':pool.submit(ton_reference),
            'recipient':pool.submit(tg_recipient_probe)
        }
        for name,task in tasks.items():
            try:
                data=task.result()
                if name=='wallet':
                    balance=tgtools.parse_wallet(data)
                    lines.append('wallet verified')
                elif name=='pricing':
                    unit=tgtools.parse_prices(data).get('stars_price_ton')
                    if unit is None or unit<=0:
                        raise ValueError('Missing positive Stars TON price')
                    lines.append('authenticated Stars price verified')
                elif name=='TON/USD reference':
                    rate=data
                    lines.append('TON/USD reference verified')
                else:
                    recipient,diagnosis=data
                    lines.append(diagnosis)
            except Exception as error:
                lines.append(name+' unavailable: '+type(error).__name__+(' HTTP '+str(error.code) if isinstance(error,urllib.error.HTTPError) else ''))
    if balance is not None and unit is not None and rate is not None and recipient:
        try:
            import bot
            cost=(unit*50*Decimal('1.05')+Decimal('.10')).quantize(Decimal('.00000001'),rounding=ROUND_CEILING)
            usd=(cost*rate*Decimal('1.05')).quantize(Decimal('.000001'),rounding=ROUND_CEILING)
            if not 0<cost<=30 or not 0<usd<=25:
                raise ValueError('Outside pilot limits')
            price=bot.fragment_price(usd)
            if not 1<=price<=10000:
                raise ValueError('Invalid invoice price')
            lines.append('50 Stars reserve '+fmt(cost)+' TON; funded='+str(balance>=cost)+'; invoice '+str(price)+' XTR')
        except Exception as error:
            lines.append('invoice calculation unavailable: '+type(error).__name__)
    return 'TGTools checkout readiness: '+'; '.join(lines)

def tg_offer(uid,kind,amount,username):
    if not enabled('tapi',uid) or kind!='stars' or type(amount) is not int or not 50<=amount<=100:
        return None
    record,_=tg_snapshot(kind,amount,username)
    oid=create('tapi',uid,record)
    return {'text':'🛒 Xarid • '+str(record['price'])+' ⭐','callback_data':'providerpay:'+oid}

def tg_transaction_id(value):
    if type(value) is int:
        value=str(value)
    if not isinstance(value,str) or not re.fullmatch(r'[1-9][0-9]{0,18}',value):
        raise ValueError('Invalid TGTools transaction ID')
    return value

def tg_submit(row,send):
    # The docs only guarantee tracking-code duplicate protection for completed
    # transactions. A timeout is ambiguous: never resubmit automatically.
    detail=tgapi('/api/purchase/stars',{'recipientUsername':row['username'],'amount':row['amount'],'paymentMethod':'ton','payFromBalance':True,'trackingCode':row['id']},row['id'])
    for obj in tgtools.response_objects(detail):
        if 'transactionId' in obj:
            tid=tg_transaction_id(obj['transactionId'])
            if ('costTon' in obj and tgtools.amount(obj['costTon'])>decimal(row['asset_cost'])):
                return review(row,send)
            transition(row,'pending',provider_id=tid)
            return
    review(row,send)

def tg_poll(row,send):
    tid=tg_transaction_id(row['provider_id'])
    raw=tgapi('/api/transaction/'+tid)
    for obj in tgtools.response_objects(raw):
        if 'id' not in obj:
            continue
        if tg_transaction_id(obj['id'])!=tid:
            return review(row,send)
        username=obj.get('recipientUsername')
        if not isinstance(username,str) or username.lstrip('@').lower()!=row['username'].lower():
            return review(row,send)
        if 'amount' in obj and obj['amount']!=row['amount']:
            return review(row,send)
        if obj.get('status')=='Completed':
            actual=tgtools.amount(obj.get('costTon'))
            if actual<=0 or actual>decimal(row['asset_cost']):
                return review(row,send)
            if transition(row,'fulfilled'):
                notify(row,send,'✅ '+label(row)+' @'+row['username']+' ga TGTools orqali yetkazildi.')
        elif obj.get('status') in ('Failed','Cancelled','Refunded'):
            # No documented guarantee of a failed order returning all funds.
            return review(row,send)
        return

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
        snapshot(row)
        title=label(row)[:32]
        recipient='@'+row['username']
        send('sendInvoice',{'chat_id':uid,'title':title,'description':('Qabul qiluvchi: '+recipient+'. To‘lovdan keyin avtomatik yetkazish. /terms /paysupport')[:255],'payload':oid,'provider_token':'','currency':'XTR','prices':[{'label':title,'amount':row['price']}],'start_parameter':secrets.token_hex(12)})
    except Exception:
        message(send,uid,'Buyurtma tasdiqlanmadi. Pul olinmadi. Qayta tanlang.')

def snapshot(row):
    q,b=(tg_snapshot if prefix(row['id'])=='tapi' else stars_snapshot)(row['kind'],row['amount'],row['username'])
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
        return (tg_poll if p=='tapi' else stars_poll)(row,send)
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
        (tg_submit if p=='tapi' else stars_submit)(r,send)
    except Exception:
        review(r,send) # Never retry an ambiguous debit or refund blindly.

def worker(send):
    while True:
        for p in ('sapi','tapi'):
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
    lines=['📋 Stars/Premium buyurtmalari']
    for p in ('sapi','tapi'):
        for row in premium.bridge(p+'_list',uid=uid).get('rows',[]):
            lines.append(('TGTools' if p=='tapi' else 'StarsAPI')+' • '+label(row)+' • '+str(row['price'])+' ⭐ • '+states.get(row['state'],'Tekshiruvda'))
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
    t={**s,'id':'tapi:'+'b'*32,'asset_cost':'2.2'}
    with patch(__name__+'.tgapi',return_value={'transactionId':42,'status':'Completed','costTon':Decimal('1.9')} ) as api,patch(__name__+'.transition') as trans:
        tg_submit(t,Mock())
        assert api.call_args.args[1]=={'recipientUsername':'example_user','amount':100,'paymentMethod':'ton','payFromBalance':True,'trackingCode':t['id']}
        trans.assert_called_once_with(t,'pending',provider_id='42')
    with patch(__name__+'.tgapi',return_value={'id':42,'status':'Completed','recipientUsername':'example_user','costTon':Decimal('1.9')}),patch(__name__+'.transition',return_value=True) as trans,patch(__name__+'.notify'):
        tg_poll({**t,'state':'pending','provider_id':'42'},Mock())
        assert trans.call_args.args[1]=='fulfilled'
    with patch(__name__+'.tgapi',return_value={'id':42,'status':'Failed','recipientUsername':'example_user'}),patch(__name__+'.review') as rev,patch(__name__+'.refund') as rf:
        tg_poll({**t,'state':'pending','provider_id':'42'},Mock());rev.assert_called_once();rf.assert_not_called()
    with patch(__name__+'.enabled',return_value=True),patch(__name__+'.snapshot',side_effect=ValueError('zero reserve')),patch(__name__+'.refund') as rf,patch(__name__+'.tgapi') as api:
        reconcile({**t,'state':'paid'},Mock());rf.assert_called_once();api.assert_not_called()
    with patch.object(premium,'bridge_configured',return_value=True),patch.object(premium,'support',return_value='@support'),patch.object(premium,'markup_percent',return_value=10),patch.object(tgtools,'configured',return_value=True),patch.dict(os.environ,{'PREMIUM_DB_MODE':'durable','TGTOOLS_SALES_ENABLED':'1','TGTOOLS_PILOT_USER_ID':'42'}):
        assert enabled('tapi',42) and not enabled('tapi',43)
        def fake_tg(path,*args):
            return {'/api/wallet':{'balance':0},'/api/purchase/prices':{'stars_price_ton':'0.02'},'/api/purchase/user/example_user':{'found':True,'username':'example_user'}}[path]
        with patch(__name__+'.tgapi',side_effect=fake_tg),patch(__name__+'.ton_reference',return_value=Decimal('1.5')):
            try: tg_snapshot('stars',100,'example_user')
            except ValueError: pass
            else: raise AssertionError('Unfunded TGTools order accepted')
    with patch(__name__+'.enabled',return_value=True),patch.object(premium,'bridge',return_value={'row':{**t,'state':'new'}}),patch(__name__+'.snapshot',side_effect=ValueError('zero reserve')):
        send=Mock()
        invoice(42,t['id'],send)
        assert send.call_args.args[0]=='sendMessage'
        send.reset_mock()
        precheckout({'id':'q1','from':{'id':42},'currency':'XTR','invoice_payload':t['id'],'total_amount':t['price']},send)
        assert send.call_args.args[1]['ok'] is False
    with patch(__name__+'.enabled',return_value=True),patch.object(premium,'bridge',side_effect=[{'row':{**t,'state':'new'}},{'ok':True}]),patch(__name__+'.snapshot',return_value=({'asset':'ton','cost_usd':'1.53','asset_cost':'2.2'},Decimal('3'))):
        send=Mock()
        precheckout({'id':'q2','from':{'id':42},'currency':'XTR','invoice_payload':t['id'],'total_amount':t['price']},send)
        assert send.call_args.args[1]['ok'] is True
    assert tg_recipient_result({'isSuccess':True,'data':{'username':' @Example_User ','found':True,'eligible':True}},'example_user')
    assert not tg_recipient_result({'isSuccess':True,'data':{'username':'example_user','found':False}},'example_user')
    assert not tg_recipient_result({'isSuccess':True,'data':{'username':'example_user','found':True,'eligible':False}},'example_user')
    assert not tg_recipient_result({'isSuccess':False,'data':{'username':'example_user','found':True}},'example_user')
    assert tg_recipient_result({'isSuccess':True,'data':{'username':'example_user','found':True,'eligible':False,'premiumEligible':False}},'example_user')
    assert not tg_recipient_result({'isSuccess':True,'data':{'username':'example_user','found':True,'eligible':False,'premiumEligible':False,'starsEligible':False}},'example_user')
    with patch.dict(os.environ,{'TGTOOLS_PROBE_USERNAME':'example_user'}),patch(__name__+'.tgapi',return_value={'isSuccess':True,'data':{'username':'example_user','found':True,'eligible':True}}):
        assert tg_recipient_probe()==(True,'recipient username verified for Stars lookup (@example_user)')
    with patch(__name__+'._tg_catalog_cache',None),patch.object(tgtools,'configured',return_value=True),patch(__name__+'.tgapi',return_value={'stars_price_ton':'0.02','premium_3m_ton':'15','premium_6m_ton':'20','premium_12m_ton':'38'}) as api,patch(__name__+'.ton_reference',return_value=Decimal('.8')):
        catalog=tg_catalog()
        assert len(catalog)==9 and catalog[('stars',50)]['ton']==1 and catalog[('premium',3)]['ton']==15
        assert catalog[('stars',50)]['price']>0
        assert tg_catalog()==catalog
        assert api.call_count==1 and api.call_args.args[0]=='/api/purchase/prices'
    return 'PASS: StarsAPI and TGTools live-price catalogue, pilot checkout, recipient eligibility, funded XTR approval, zero reserve rejection, duplicate receipt guard; no purchases made'
