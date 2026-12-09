"""YuPay funded game checkout with a separate, explicitly simulated demo."""
import os,re,json,time,secrets,threading
import urllib.request,urllib.error,urllib.parse
from decimal import Decimal,ROUND_CEILING,ROUND_FLOOR
import premium

ROOT='https://api.yupay.uz/merchant/v1'
UUID=re.compile(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}')
OID=re.compile(r'game:[A-Za-z0-9_-]{20,60}')
BASE=('pubg-mobile','mobile-legends','mlbb','free-fire','garena-free-fire')
pending={}
lock=threading.Lock()
wake=threading.Event()

def enabled(uid):
    return type(uid) is int and uid>0 and os.getenv('GAME_SALES_ENABLED')=='1' and premium.bridge_configured() and os.getenv('PREMIUM_DB_MODE')=='durable' and premium.markup_percent()==10 and bool(premium.support()) and (os.getenv('GAME_SALES_PUBLIC')=='1' or premium.pilot_allowed(uid))

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

def api(path,body=None,timeout=4):
    if not ((path=='/me' and body is None) or (path=='/orders' and isinstance(body,dict)) or (path.startswith('/orders/') and OID.fullmatch(urllib.parse.unquote(path[8:])) and body is None)):
        raise ValueError('Invalid provider route')
    key=os.getenv('YUPAY_API_KEY','').strip()
    if not key.startswith('ypk_'): raise ValueError('Missing provider key')
    headers={'Authorization':'Bearer '+key,'Accept':'application/json','User-Agent':'DigitalMarket/1.0' if body is not None else 'DigitalMarketReadOnly/1.0'}
    if body is not None: headers['Content-Type']='application/json'
    req=urllib.request.Request(ROOT+path,data=None if body is None else json.dumps(body).encode(),headers=headers,method='GET' if body is None else 'POST')
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=timeout) as r: raw=r.read(262145)
    if len(raw)>262144: raise ValueError('Response too large')
    data=json.loads(raw)
    if not isinstance(data,dict): raise ValueError('Invalid provider response')
    return data

def provider_error_code(error):
    if not isinstance(error,urllib.error.HTTPError): return None
    try:
        raw=error.read(8193)
        problem=json.loads(raw) if len(raw)<=8192 else None
        code=problem.get('code') if isinstance(problem,dict) else None
        return code if isinstance(code,str) and re.fullmatch(r'[a-z_]{1,64}',code) else None
    except (ValueError,TypeError,OSError): return None
    finally: error.close()

def is_order_not_found(error):
    return isinstance(error,urllib.error.HTTPError) and error.code==404 and provider_error_code(error)=='order_not_found'

def confirmed_order_refusal(error):
    status=error.code
    code=provider_error_code(error)
    return (status,code) in {(404,'item_unavailable'),(409,'insufficient_deposit'),(422,'price_changed'),(422,'margin_floor'),(422,'quantity_not_accepted'),(422,'amount_not_accepted'),(403,'merchant_frozen'),(403,'ip_not_allowed')}

def provider_order_absent(oid,timeout=2.5):
    try: api('/orders/'+urllib.parse.quote(oid,safe=''),timeout=timeout)
    except urllib.error.HTTPError as error: return is_order_not_found(error)
    except Exception: return False
    return False

def money(v):
    if not isinstance(v,str) or not re.fullmatch(r'\d{1,12}(?:\.\d{1,6})?',v): raise ValueError('Invalid amount')
    return Decimal(v)

def reserve_cost(cost):
    return (cost*Decimal('1.02')).quantize(Decimal('.01'),rounding=ROUND_CEILING)

def price(cost):
    net=money(os.getenv('FRAGMENT_NET_USD_PER_STAR','0.013'))
    if not Decimal('.001')<=net<=Decimal('.1'): raise ValueError('Invalid Stars estimate')
    return int((reserve_cost(cost)*Decimal('1.10')/net).to_integral_value(rounding=ROUND_CEILING))

def balance():
    p=api('/me',timeout=2.5)
    if p.get('status')!='active': raise ValueError('Inactive merchant')
    return money(p.get('balance_usd')).quantize(Decimal('.01'),rounding=ROUND_FLOOR)

def eligible(catalog):
    result={}
    if not isinstance(catalog,dict): return result
    for brand in catalog.get('brands',[]):
        if not isinstance(brand,dict) or brand.get('category_slug')!='top-ups': continue
        slug=brand.get('slug','')
        if not isinstance(slug,str) or not any(slug==x or slug.startswith(x+'-') for x in BASE): continue
        for p in brand.get('products') or []:
            if not isinstance(p,dict): continue
            fs=p.get('required_fields')
            if not isinstance(fs,list) or len(fs) not in (1,2): continue
            if any(not isinstance(f,dict) or f.get('type')!='text' or f.get('required') is not True or f.get('key') not in ('player_id','server_id') for f in fs): continue
            keys={f['key'] for f in fs}
            if len(keys)!=len(fs) or 'player_id' not in keys: continue
            if any(f.get('pattern') and (not isinstance(f['pattern'],str) or not re.fullmatch(r'\^?(?:\\d|\[0-9\])(?:\{[0-9]{1,2}(?:,[0-9]{1,2})?\}|\+)?\$?',f['pattern'])) for f in fs): continue
            for s in p.get('skus') or []:
                if not isinstance(s,dict) or s.get('kind')!='fixed' or s.get('stock')==0: continue
                sid=s.get('sku_id')
                if not isinstance(sid,str) or not UUID.fullmatch(sid): continue
                try:
                    cost=money(s.get('price_usd'))
                    if not Decimal('.01')<=cost<=Decimal('5') or cost!=cost.quantize(Decimal('.01')): continue
                    label=' '.join((str(brand.get('name') or slug)+' — '+str(s.get('name') or p.get('name') or '')).split())[:150]
                    result[sid]=dict(sku_id=sid,brand=slug,label=label,expected_usd=format(cost,'.2f'),price=price(cost),fields=fs)
                except (ValueError,ArithmeticError): continue
    return result

def product(sid):
    import bot
    return eligible(bot.yupay_get('/catalog',bot.yupay_key())).get(sid)

def fulfillment(p,parts):
    keys=['player_id']+(['server_id'] if any(f['key']=='server_id' for f in p['fields']) else [])
    if len(parts)!=len(keys): raise ValueError('Wrong ID count')
    values=dict(zip(keys,parts))
    for f in p['fields']:
        v=values[f['key']]
        if not re.fullmatch(r'\d{1,64}',v) or (f.get('pattern') and not re.fullmatch(f['pattern'],v)): raise ValueError('Invalid player ID')
    return values

def message(send,uid,text,rows=None):
    data={'chat_id':uid,'text':text}
    if rows: data['reply_markup']={'inline_keyboard':rows}
    return send('sendMessage',data)

def prompt(uid,sid,send):
    try:
        if not enabled(uid): return message(send,uid,'Haqiqiy donat savdosi bu hisob uchun hali faol emas.')
        p=product(sid)
        if not p: raise ValueError('Unavailable product')
        if balance()<reserve_cost(money(p['expected_usd'])): return message(send,uid,'YuPay zaxirasi yetarli emas. Pul olinmadi.')
        fields='Player ID va Server ID' if any(f['key']=='server_id' for f in p['fields']) else 'Player ID'
        m=send('sendMessage',{'chat_id':uid,'text':p['label']+'\n'+fields+' yozing. Ikki ID kerak bo‘lsa, bo‘sh joy bilan ajrating.\nLogin yoki parol yubormang.','reply_markup':{'force_reply':True,'selective':True}})
        if isinstance(m,dict) and type(m.get('message_id')) is int:
            with lock:
                if len(pending)>=512: pending.clear()
                pending[uid]=(time.monotonic()+300,m['message_id'],sid)
    except Exception: message(send,uid,'Paket yoki zaxira tasdiqlanmadi. Pul olinmadi.')

def reply(uid,msg,send):
    with lock:
        item=pending.get(uid)
        if not item: return False
        if item[0]<time.monotonic(): pending.pop(uid,None); return False
        if (msg.get('reply_to_message') or {}).get('message_id')!=item[1]: return False
        pending.pop(uid,None)
    try:
        if not enabled(uid): raise ValueError('Disabled')
        p=product(item[2])
        if not p: raise ValueError('Unavailable')
        data=fulfillment(p,msg['text'].strip().split())
        import bot
        verdict=bot.yupay_player_check(p['brand'],data['player_id'],data.get('server_id'))
        if verdict.get('status')!='valid' or verdict.get('reason')=='wrong_region': raise ValueError('Player not confirmed')
        if balance()<reserve_cost(money(p['expected_usd'])): raise ValueError('Insufficient reserve')
        name=verdict.get('name')
        name=' '.join(name.split())[:48] if isinstance(name,str) and name.strip() else 'ID tasdiqlandi'
        oid='game:'+secrets.token_urlsafe(24)
        if not provider_order_absent(oid): raise ValueError('Order API not ready')
        record={k:v for k,v in p.items() if k!='fields'}
        if premium.bridge('game_create',uid=uid,id=oid,fulfillment=data,**record).get('ok') is not True: raise ValueError('Ledger error')
        title=p['label'][:32]
        desc='ID: '+data['player_id']+' • '+name
        if 'server_id' in data: desc+=' • Server: '+data['server_id']
        desc+='. ID va narxni tekshiring. Yetkazish to‘lovdan keyin. /paysupport; /terms. To‘lov bilan shartlarga rozilik berasiz.'
        send('sendInvoice',{'chat_id':uid,'title':title,'description':desc[:255],'payload':oid,'provider_token':'','currency':'XTR','prices':[{'label':title,'amount':p['price']}],'start_parameter':secrets.token_hex(12)})
    except Exception: message(send,uid,'Buyurtma yoki ID tasdiqlanmadi. Pul olinmadi. Paketni qayta tanlang.')
    return True

def precheckout(q,send):
    ok=False
    try:
        uid=q['from']['id']; oid=q['invoice_payload']
        if enabled(uid) and type(uid) is int and OID.fullmatch(oid) and q['currency']=='XTR':
            row=premium.bridge('game_lookup',uid=uid,id=oid).get('row')
            if row and row.get('price')==q['total_amount']:
                available=balance()
                if available>=reserve_cost(money(row['expected_usd'])) and provider_order_absent(oid):
                    ok=premium.bridge('game_reserve',uid=uid,id=oid,amount=q['total_amount'],currency='XTR',query_id=q['id'],balance_usd=format(available,'.2f')).get('ok') is True
    except Exception: pass
    result={'pre_checkout_query_id':q['id'],'ok':ok}
    if not ok: result['error_message']='Zaxira yoki buyurtma tasdiqlanmadi. Pul olinmadi.'
    send('answerPreCheckoutQuery',result)

def payment(msg,send):
    uid=msg.get('from',{}).get('id'); d=msg['successful_payment']
    if msg.get('chat',{}).get('type')!='private' or msg['chat'].get('id')!=uid or d.get('currency')!='XTR' or not OID.fullmatch(d.get('invoice_payload','')): return
    result=premium.bridge('game_claim',uid=uid,id=d['invoice_payload'],amount=d['total_amount'],currency='XTR',charge=d['telegram_payment_charge_id'])
    if result.get('duplicate'): return
    if result.get('ok') is True:
        wake.set()
    message(send,uid,'To‘lov qayd etildi. /gameorders orqali kuzating.' if result.get('ok') is True else 'To‘lov qo‘lda tekshiriladi. /paysupport')

def transition(row,to,**extra):
    return premium.bridge('game_transition',uid=row['uid'],id=row['id'],charge=row['charge'],**{'from':row['state'],'to':to},**extra).get('row')

def notify(row,send,text):
    try: message(send,row['uid'],text)
    except Exception: pass

def refund(row,send):
    r=transition(row,'refunding')
    if not r: return
    try: ok=send('refundStarPayment',{'user_id':r['uid'],'telegram_payment_charge_id':r['charge']}) is True
    except Exception: ok=False
    if transition(r,'refunded' if ok else 'review'):
        notify(r,send,'✅ Stars qaytarildi.' if ok else 'Qaytarish tekshiruvda. /paysupport')

def valid_status(row,data):
    if data.get('merchant_order_id')!=row['id'] or str(data.get('sku_id','')).lower()!=str(row['sku_id']).lower() or not isinstance(data.get('order_id'),str): raise ValueError('Order mismatch')
    if money(data.get('price_usd'))>reserve_cost(money(row['expected_usd'])): raise ValueError('Unexpected charge')
    return data.get('status')

def reconcile(row,send):
    if row['state']=='refunding':
        # Interrupted refunds must not be blindly repeated.
        if transition(row,'review'): notify(row,send,'Qaytarish holati tekshiruvda. /paysupport')
        return
    if row['state']=='paid':
        if not enabled(row['uid']): refund(row,send); return
        try:
            if balance()<reserve_cost(money(row['expected_usd'])): refund(row,send); return
        except Exception: return
        row=transition(row,'submitted')
        if not row: return
    if row['state']!='submitted': return
    path='/orders/'+urllib.parse.quote(row['id'],safe='')
    try: data=api(path)
    except urllib.error.HTTPError as e:
        if not is_order_not_found(e) or not enabled(row['uid']): return
        try:
            data=api('/orders',{'merchant_order_id':row['id'],'sku_id':row['sku_id'],'expected_price':row['expected_usd'],'fulfillment_data':row['fulfillment']})
            valid_status(row,data)
        except urllib.error.HTTPError as error:
            if confirmed_order_refusal(error):
                # An order refusal followed by an explicit not-found is evidence
                # that this immutable order ID was never charged.
                try:
                    api(path)
                except urllib.error.HTTPError as check:
                    if is_order_not_found(check):
                        refund(row,send)
                        return
                except Exception:
                    pass
                if transition(row,'review'): notify(row,send,'Provayder buyurtmani rad etdi yoki narx o‘zgardi. /paysupport')
        except Exception: pass
        return
    except Exception: return
    try:
        status=valid_status(row,data)
        if status=='delivered':
            d=data.get('delivery')
            if not isinstance(d,dict) or d.get('artifact_kind')!='topup_receipt' or not isinstance(d.get('artifact'),dict) or d['artifact'].get('status')!='completed':
                if transition(row,'review'): notify(row,send,'Yetkazish hujjati tekshiruvda. /paysupport')
            elif transition(row,'fulfilled',provider_id=data['order_id']):
                notify(row,send,'✅ '+row['label']+' yetkazildi.')
        elif status=='failed':
            if data.get('failure_reason')=='fulfillment_failed_refunded' and money(data.get('refunded_usd'))==money(data.get('price_usd')): refund(row,send)
            elif transition(row,'review'): notify(row,send,'Buyurtma tekshiruvda. /paysupport')
    except Exception: pass

def worker(send):
    while True:
        try:
            for row in premium.bridge('game_pending').get('rows',[]):
                try: reconcile(row,send)
                except Exception as e: print('Game reconciliation: '+type(e).__name__,flush=True)
        except Exception: pass
        wake.wait(20)
        wake.clear()

def orders(uid):
    rows=premium.bridge('game_list',uid=uid).get('rows',[])
    names={'new':'To‘lov kutilmoqda','approved':'Tasdiqlash','paid':'To‘langan','submitted':'Yetkazilmoqda','fulfilled':'Bajarildi','review':'Tekshiruvda','refunding':'Qaytarilmoqda','refunded':'Qaytarildi'}
    return '🎮 Donat buyurtmalari\n\n'+('\n'.join(str(r['label'])+' — '+str(r['price'])+' ⭐ • '+names.get(r['state'],'Tekshiruvda') for r in rows) if rows else 'Buyurtma yo‘q.')

def demo(step=0):
    titles=['1/4 • Paket tanlash','2/4 • ID tekshirish','3/4 • Stars to‘lovi','4/4 • Yetkazish']
    bodies=['PUBG Mobile / UC\nMisol: $1.00 ulgurji narx; 10% ustama, narx zaxirasi va Stars kursi hisoblanadi.','Namuna Player ID: 123456789\nDemo ID. Haqiqiy o‘yinchiga so‘rov yuborilmadi.','XTR to‘lov tasdiqlanishi simulyatsiya qilindi.\nHaqiqiy hisobdan pul olinmadi.','Namoyish buyurtmasi bajarildi.\nHaqiqiy UC yuborilmadi. Takroriy buyurtma va to‘lovni qaytarish himoyasi simulyatsiyada tekshiriladi.']
    step=max(0,min(3,int(step)))
    rows=[[{'text':'➡️ Keyingi qadam','callback_data':'shopdemo:'+str(step+1)}]] if step<3 else [[{'text':'🔄 Qayta namoyish','callback_data':'shopdemo:0'}]]
    rows.append([{'text':'🎮 Jonli katalog','callback_data':'pubg_uc'},{'text':'🏠 Menyu','callback_data':'services'}])
    return '🧪 BEPUL DEMO — HAQIQIY SAVDO EMAS\n\n'+titles[step]+'\n\n'+bodies[step],{'inline_keyboard':rows}

def selftest():
    from unittest.mock import patch
    sku='00000000-0000-4000-8000-000000000001'
    f={'brands':[{'slug':'pubg-mobile','name':'PUBG','category_slug':'top-ups','products':[{'required_fields':[{'key':'player_id','type':'text','required':True,'pattern':'^[0-9]{6,12}$'}],'skus':[{'sku_id':sku,'kind':'fixed','price_usd':'1.00','stock':None,'name':'UC'}]}]}]}
    p=eligible(f)[sku]
    assert fulfillment(p,['123456'])=={'player_id':'123456'} and p['price']>0
    assert reserve_cost(Decimal('1'))==Decimal('1.02')
    try: fulfillment(p,['abc']); raise AssertionError('Invalid ID accepted')
    except ValueError: pass
    f['brands'][0]['category_slug']='gift-cards'
    assert not eligible(f)
    row={'id':'game:'+'x'*32,'uid':42,'charge':'test','state':'submitted','sku_id':sku,'expected_usd':'1.00','label':'UC','fulfillment':{'player_id':'123456'}}
    receipt={'merchant_order_id':row['id'],'sku_id':sku,'order_id':'provider-test','price_usd':'1.00','status':'delivered','delivery':{'artifact_kind':'topup_receipt','artifact':{'status':'completed'}}}
    with patch(__name__+'.api',return_value=receipt),patch(__name__+'.transition',return_value={**row,'state':'fulfilled'}) as s,patch(__name__+'.notify'):
        reconcile(row,lambda *args:None)
        assert s.call_args.args[1]=='fulfilled'
    with patch(__name__+'.balance',return_value=Decimal(0)),patch(__name__+'.enabled',return_value=True),patch(__name__+'.refund') as rf,patch(__name__+'.api',side_effect=AssertionError('Unexpected provider order')):
        reconcile({**row,'state':'paid'},lambda *args:None)
        assert rf.called
    with patch(__name__+'.enabled',return_value=True),patch(__name__+'.balance',return_value=Decimal(0)),patch.object(premium,'bridge',side_effect=[{'row':{'price':100}},{'ok':False}]):
        calls=[]
        precheckout({'from':{'id':42},'id':'q','invoice_payload':row['id'],'currency':'XTR','total_amount':100},lambda m,p:calls.append((m,p)))
        assert calls[0][1]['ok'] is False
    from io import BytesIO
    for status,raw,expected in ((404,b'{"code":"order_not_found"}',True),(404,b'<html>Not found</html>',False),(403,b'{"code":"ip_not_allowed"}',False)):
        err=urllib.error.HTTPError('https://api.yupay.uz/merchant/v1/orders/test',status,'test',{},BytesIO(raw))
        with patch(__name__+'.api',side_effect=err):
            assert provider_order_absent(row['id']) is expected
    # Test the real checkout code paths using synthetic responses only.
    q={'from':{'id':42},'id':'funded-test','invoice_payload':row['id'],'currency':'XTR','total_amount':100}
    for available,absent,expected in ((Decimal('1.01'),True,False),(Decimal('1.02'),False,False),(Decimal('1.02'),True,True)):
        with patch(__name__+'.enabled',return_value=True),patch(__name__+'.balance',return_value=available),patch(__name__+'.provider_order_absent',return_value=absent),patch.object(premium,'bridge',side_effect=[{'row':{**row,'price':100}},{'ok':True}]) as ledger:
            calls=[]
            precheckout(q,lambda m,p:calls.append((m,p)))
            assert calls[0][0]=='answerPreCheckoutQuery' and calls[0][1]['ok'] is expected
            assert ledger.call_count==(2 if expected else 1)
    msg={'from':{'id':42},'chat':{'id':42,'type':'private'},'successful_payment':{'invoice_payload':row['id'],'currency':'XTR','total_amount':100,'telegram_payment_charge_id':'test'}}
    with patch.object(premium,'bridge',side_effect=[{'ok':True},{'duplicate':True}]),patch.object(wake,'set') as signaled,patch(__name__+'.message') as notice:
        payment(msg,lambda *args:None)
        payment(msg,lambda *args:None)
        assert signaled.call_count==1 and notice.call_count==1
    # Independent game-sales launch flag, without changing native Premium/Gift pilot settings.
    with patch.dict(os.environ,{'GAME_SALES_ENABLED':'1','GAME_SALES_PUBLIC':'1','PREMIUM_DB_MODE':'durable'}),patch.object(premium,'bridge_configured',return_value=True),patch.object(premium,'markup_percent',return_value=10),patch.object(premium,'support',return_value='@example_support'),patch.object(premium,'pilot_allowed',return_value=False):
        assert enabled(42) and not enabled(None)
        with patch.dict(os.environ,{'GAME_SALES_PUBLIC':'0'}):
            assert not enabled(42)
        with patch.dict(os.environ,{'GAME_SALES_ENABLED':'0'}):
            assert not enabled(42)
    for status,code,expected in ((409,'insufficient_deposit',True),(404,'item_unavailable',True),(422,'price_changed',True),(409,'order_id_reused',False),(429,'rate_limited',False),(500,'internal_error',False)):
        err=urllib.error.HTTPError('https://api.yupay.uz/merchant/v1/orders',status,'test',{},BytesIO(json.dumps({'code':code}).encode()))
        assert confirmed_order_refusal(err) is expected
    for code,status in (('insufficient_deposit',409),('item_unavailable',404)):
        errors=[urllib.error.HTTPError('https://api.yupay.uz/merchant/v1/orders/test',404,'test',{},BytesIO(b'{"code":"order_not_found"}')),urllib.error.HTTPError('https://api.yupay.uz/merchant/v1/orders',status,'test',{},BytesIO(json.dumps({'code':code}).encode())),urllib.error.HTTPError('https://api.yupay.uz/merchant/v1/orders/test',404,'test',{},BytesIO(b'{"code":"order_not_found"}'))]
        with patch(__name__+'.api',side_effect=errors),patch(__name__+'.enabled',return_value=True),patch(__name__+'.refund') as rf:
            reconcile(row,lambda *args:None)
            assert rf.call_count==1
    assert 'HAQIQIY SAVDO EMAS' in demo()[0]
    return 'PASS: game schema, IDs, funded checkout approval, insufficient reserve and API denial, duplicate receipt guard, mock delivery and refund; no money spent'
