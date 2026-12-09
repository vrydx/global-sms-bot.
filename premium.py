"""Telegram Stars Premium orders. Live sales require a persistent disk and owner configuration."""
import os
import re
import sqlite3
import json
import urllib.request
import secrets
import time
from contextlib import contextmanager

COSTS={3:1000,6:1500,12:2500}
TERMS=('Premium va sovg‘alar faqat to‘lov qilgan Telegram akkauntiga yuboriladi. '
       'Narx Telegram Starsda ko‘rsatiladi. To‘lovdan oldin muddat va narxni tekshiring. '
       'Yetkazilmagan yoki muammoli buyurtma bo‘yicha /paysupport orqali sotuvchiga murojaat qiling. '
       'Nizolar va qaytarish so‘rovlari sotuvchi tomonidan ko‘rib chiqiladi. Avval to‘lov rejimida Telegram balansini tekshiramiz; yetkazish imkonsiz bo‘lsa qaytarish yoki tekshiruv amalga oshiriladi.')

def support():
    name=os.getenv('PREMIUM_SUPPORT_USERNAME','').strip().lstrip('@')
    return '@'+name if re.fullmatch(r'[A-Za-z0-9_]{5,32}',name) else ''

def db_path():
    directory=os.getenv('PREMIUM_DATA_DIR','').strip()
    # Refuse ephemeral filesystem, including a directory merely created on a free service.
    if not directory or directory=='/' or not os.path.isabs(directory) or not os.path.ismount(directory):
        return None
    return os.path.join(directory,'premium.sqlite3')

def markup_percent():
    try:
        value=int(os.getenv('SHOP_MARKUP_PERCENT','10'))
        return value if 0<=value<=200 else None
    except ValueError:
        return None

def sale_price(cost):
    pct=markup_percent()
    if pct is None or not isinstance(cost,int) or cost<=0:
        raise ValueError('Invalid price configuration')
    return (cost*(100+pct)+99)//100

def prices():
    try:
        result={m:int(os.getenv('PREMIUM_PRICE_'+str(m)) or sale_price(cost)) for m,cost in COSTS.items()}
        return result if all(COSTS[m]<=p<=100000 for m,p in result.items()) else {}
    except ValueError:
        return {}

def database_url():
    return os.getenv('PREMIUM_DATABASE_URL','').strip()

def bridge_configured():
    return bool(re.fullmatch(r'[a-f0-9]{64}',os.getenv('SHOP_BRIDGE_KEY','')) and os.getenv('SHOP_BRIDGE_URL','').startswith('https://'))

def bridge(op,**fields):
    if not bridge_configured(): raise RuntimeError('Shop bridge is not configured')
    request=urllib.request.Request(os.environ['SHOP_BRIDGE_URL'],data=json.dumps({'op':op,**fields}).encode(),headers={'Content-Type':'application/json','X-Shop-Key':os.environ['SHOP_BRIDGE_KEY']},method='POST')
    with urllib.request.urlopen(request,timeout=5) as response:
        result=json.load(response)
    if not isinstance(result,dict) or 'error' in result: raise RuntimeError('Shop bridge unavailable')
    return result

def store_configured():
    return bool(bridge_configured() or database_url() or db_path())

def enabled():
    # A temporary or unverified database may be used only for connection testing.
    durable=bool(db_path() or ((database_url() or bridge_configured()) and os.getenv('PREMIUM_DB_MODE')=='durable'))
    return bool(os.getenv('PREMIUM_SALES_ENABLED')=='1' and durable and support() and prices() and markup_percent() is not None)

class PgLedger:
    def __init__(self, connection):
        self.connection=connection
    def execute(self, sql, args=()):
        return self.connection.execute(sql.replace('?', '%s'),args)

@contextmanager
def postgres_ledger():
    import psycopg
    from psycopg.rows import dict_row
    with psycopg.connect(database_url(),connect_timeout=3,prepare_threshold=None,row_factory=dict_row) as connection:
        connection.execute("SET LOCAL lock_timeout = '2000ms'")
        connection.execute("SET LOCAL statement_timeout = '4000ms'")
        connection.execute('SET LOCAL search_path TO shop_private, pg_catalog')
        connection.execute('SELECT pg_advisory_xact_lock(176491572)')
        # Schema is provisioned separately; the runtime role never needs DDL access.
        yield PgLedger(connection)

def store_health():
    if not store_configured():
        return 'Buyurtmalar bazasi ulanmagan.'
    try:
        if bridge_configured():
            if bridge('probe').get('ok') is not True: raise RuntimeError('Probe failed')
        else:
            with ledger() as db:
                db.execute('SELECT id FROM orders LIMIT 1').fetchone()
                db.execute('SELECT charge FROM receipts LIMIT 1').fetchone()
        if (database_url() or bridge_configured()) and os.getenv('PREMIUM_DB_MODE')!='durable':
            return 'Sinov bazasi ulangan. Haqiqiy to‘lovlar o‘chirilgan.'
        return 'Buyurtmalar bazasi ulangan.'
    except Exception:
        return 'Buyurtmalar bazasiga ulanib bo‘lmadi. Administratorga murojaat qiling.'


@contextmanager
def ledger():
    if database_url():
        with postgres_ledger() as db:
            yield db
        return
    path=db_path()
    if not path: raise RuntimeError('Persistent order store not configured')
    db=sqlite3.connect(path,timeout=2,isolation_level=None)
    db.row_factory=sqlite3.Row
    try:
        db.execute('PRAGMA busy_timeout=2000')
        db.execute('PRAGMA synchronous=FULL')
        db.execute('CREATE TABLE IF NOT EXISTS orders (id TEXT PRIMARY KEY, uid INTEGER NOT NULL, months INTEGER NOT NULL, price INTEGER NOT NULL, cost INTEGER NOT NULL, created INTEGER NOT NULL, state TEXT NOT NULL, query_id TEXT, charge TEXT UNIQUE)')
        db.execute('CREATE TABLE IF NOT EXISTS receipts (charge TEXT PRIMARY KEY, uid INTEGER NOT NULL, payload TEXT NOT NULL, amount INTEGER NOT NULL, state TEXT NOT NULL)')
        db.execute('BEGIN IMMEDIATE')
        try:
            columns={r['name'] for r in db.execute('PRAGMA table_info(orders)')}
            if 'kind' not in columns:
                db.execute("ALTER TABLE orders ADD COLUMN kind TEXT NOT NULL DEFAULT 'premium'")
            if 'gift_id' not in columns:
                db.execute('ALTER TABLE orders ADD COLUMN gift_id TEXT')
            if 'upgrade' not in columns:
                db.execute('ALTER TABLE orders ADD COLUMN upgrade INTEGER NOT NULL DEFAULT 0')
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
    finally:
        db.close()

def back():
    return [{'text':'⬅️ Asosiy menyu','callback_data':'services'}]

def page():
    price=prices()
    rows=[[{'text':'1 oy — rasmiy xarid','callback_data':'premium_plan:1'}]]
    rows += [[{'text':f'{m} oy — {p} ⭐','callback_data':f'premium_plan:{m}'}] for m,p in price.items()]
    rows.append(back())
    text='⭐ Telegram Premium\n\nObuna muddatini tanlang:'
    if not enabled():
        text+='\n\nBuyurtma so‘rovi bepul. To‘lov hozircha faol emas.'
    elif os.getenv('SHOP_PILOT_ONLY','1')=='1':
        text+='\n\nSinov savdosi faqat tasdiqlangan sinovchi uchun. /paymentstatus orqali holatni tekshiring.'
    return text,{'inline_keyboard':rows}

def plan(months):
    rows=[[{'text':'⬅️ Premium','callback_data':'premium'}],back()]
    if months==1:
        return ('⭐ 1 oylik Premium\n\nBot orqali avtomatik yuborish mavjud emas. Telegram sozlamalaridagi Telegram Premium bo‘limidan o‘zingiz uchun obuna xarid qilishingiz mumkin. Bu bot 1 oy uchun pul olmaydi.',{'inline_keyboard':[[{'text':'Rasmiy PremiumBot','url':'https://t.me/PremiumBot'}]]+rows})
    price=prices()
    if months not in price:
        return page()
    p=price[months]
    text=f'⭐ Premium — {months} oy\nNarx: {p} ⭐'
    if not enabled():
        return (text+'\n\nTo‘lov hali faol emas. Pul yubormang. Bepul so‘rov qoldirishingiz mumkin.',{'inline_keyboard':[[{'text':'📋 Bepul buyurtma so‘rovi','callback_data':f'prequest:{months}'}]]+rows})
    return (text+'\n\n'+TERMS+'\n\nDavom etish orqali shartlarga rozilik bildirasiz.',
        {'inline_keyboard':[[{'text':'✅ Roziman, to‘lovga o‘tish','callback_data':f'premium_invoice:{months}:{p}'}]]+rows})

def pilot_allowed(uid):
    if os.getenv('SHOP_PILOT_ONLY','1')!='1':
        return True
    configured=os.getenv('SHOP_PILOT_USER_ID','').strip()
    return configured.isdecimal() and str(uid)==configured

def pay_first_allowed():
    return bridge_configured() and os.getenv('SHOP_PAY_FIRST','0')=='1'

def funded(cost,send):
    try:
        amount=send('getMyStarBalance',{}).get('amount',0)
        return isinstance(amount,int) and amount>=cost
    except Exception:
        return False

def payment_status(uid,send):
    health=store_health()
    try:
        balance=send('getMyStarBalance',{}).get('amount')
        balance_text=str(balance)+' ⭐' if isinstance(balance,int) else 'tekshirilmadi'
    except Exception:
        balance_text='tekshirilmadi'
    active=enabled() and pilot_allowed(uid)
    if active:
        status=('Sinov savdosi' if os.getenv('SHOP_PILOT_ONLY','1')=='1' else 'Stars to‘lovi yoqilgan')+('; mijoz to‘lovi bilan moliyalash sinovi faol.' if pay_first_allowed() else '; faqat yetarli haqiqiy zaxira bilan to‘lov mumkin.')
    elif enabled():
        status='Sinov savdosi faqat tasdiqlangan sinovchi uchun.'
    else:
        status='Haqiqiy to‘lovlar yopiq.'
    if balance_text=='0 ⭐':
        status+='\nAvval to‘lov rejimi: kichik Gift sinovidan keyin boshqa mos mahsulotlar ochiladi.' if active and pay_first_allowed() else '\nZaxira 0: buyurtma uchun to‘lov olinmaydi.'
    return ('💳 To‘lov holati\n\n'+health+'\nBot zaxirasi: '+balance_text+'\n'+status+
            '\n\nHaqiqiy xarid va yetkazish hali sinovdan o‘tmagan. Shaxsiy Stars balansingiz bot balansidan farq qiladi. Starsni Telegram orqali xarid qilish mumkin: https://t.me/PremiumBot')

def request_order(chat_id,uid,send,months=0,gid=None,upgrade=False):
    if chat_id!=uid or not bridge_configured():
        return send('sendMessage',{'chat_id':chat_id,'text':'Buyurtmani saqlash hozircha mavjud emas. /paysupport.'})
    try:
        if months in COSTS and gid is None:
            kind='premium'
            cost=COSTS[months]
            price=prices()[months]
        elif months==0 and gid:
            kind='gift'
            item=gift_catalog(send,upgrade).get(gid)
            if not item:
                return send('sendMessage',{'chat_id':chat_id,'text':'Sovg‘a hozir mavjud emas. Katalogni yangilang.'})
            cost=item[0]
            price=sale_price(cost)
        else:
            return
        oid=kind+':'+secrets.token_urlsafe(24)
        result=bridge('request',id=oid,uid=uid,kind=kind,months=months,price=price,cost=cost,gift_id=gid,upgrade=int(upgrade))
        if result.get('ok') is not True:
            return send('sendMessage',{'chat_id':chat_id,'text':'Buyurtma saqlanmadi yoki kunlik limit tugadi. Pul olinmadi.'})
        text=('Sizning avvalgi so‘rovingiz saqlangan.' if result.get('existing') else '✅ Buyurtma so‘rovi saqlandi.')
        return send('sendMessage',{'chat_id':chat_id,'text':text+'\nTaxminiy narx: '+str(price)+' ⭐\nPul olinmadi. Bu to‘lov emas va narx yoki yetkazish kafolati emas.\n/orders — so‘rovlarim.'})
    except Exception:
        return send('sendMessage',{'chat_id':chat_id,'text':'Buyurtma bazasida vaqtinchalik xato. Pul olinmadi. /paysupport.'})

def invoice(chat_id,uid,months,price,send):
    if chat_id!=uid or not enabled() or not pilot_allowed(uid) or prices().get(months)!=price:
        send('sendMessage',{'chat_id':chat_id,'text':'Premium savdosi faol emas yoki narx o‘zgargan. Menyudan qayta tanlang.'})
        return
    if not funded(COSTS[months],send) and not pay_first_allowed():
        return send('sendMessage',{'chat_id':chat_id,'text':'Xizmat uchun botning Stars zaxirasi yetarli emas. Hisob-faktura chiqarilmadi, pul olinmadi.','reply_markup':{'inline_keyboard':[[{'text':'📋 Bepul so‘rov qoldirish','callback_data':f'prequest:{months}'}],back()]}})
    token='premium:'+secrets.token_urlsafe(24)
    if bridge_configured():
        if bridge('create',id=token,uid=uid,months=months,price=price,cost=COSTS[months],kind='premium',gift_id=None,upgrade=0).get('ok') is not True:
            raise RuntimeError('Order not recorded')
    else:
        with ledger() as db:
            db.execute('INSERT INTO orders (id,uid,months,price,cost,created,state) VALUES (?,?,?,?,?,?,?)',
                       (token,uid,months,price,COSTS[months],int(time.time()),'new'))
    send('sendInvoice',{'chat_id':chat_id,'title':f'Telegram Premium — {months} oy',
         'description':'To‘lov tasdiqlangach, Premium shu akkauntga yuboriladi.',
         'payload':token,'provider_token':'','currency':'XTR',
         'prices':[{'label':f'Premium {months} oy','amount':price}],'start_parameter':secrets.token_hex(12)})

def gift_catalog(send,upgrade=False):
    gifts=send('getAvailableGifts',{}).get('gifts',[])
    result={}
    for item in gifts:
        gid=item.get('id','')
        base=item.get('star_count',0)
        extra=item.get('upgrade_star_count',0) if upgrade else 0
        if not isinstance(gid,str) or not re.fullmatch(r'\d{1,24}',gid):
            continue
        if item.get('is_premium') or item.get('remaining_count',1)<=0 or item.get('personal_remaining_count',1)<=0:
            continue
        if not isinstance(base,int) or base<=0 or not isinstance(extra,int) or extra<0 or (upgrade and not extra):
            continue
        cost=base+extra
        label=item.get('sticker',{}).get('emoji') or '🎁'
        result[gid]=(cost,label,item)
    return result

def gift_page(send,upgrade=False,page=0):
    title='💎 Kolleksion sovg‘aga yangilash huquqi' if upgrade else '🎁 Telegram Gift'
    try:
        catalog=gift_catalog(send,upgrade)
        items=list(catalog.items())
        pages=max(1,(len(items)+7)//8)
        page=max(0,min(page,pages-1))
        rows=[]
        for gid,(cost,label,item) in items[page*8:(page+1)*8]:
            rows.append([{'text':f'{label} — {sale_price(cost)} ⭐','callback_data':f'gplan:{int(upgrade)}:{gid}'}])
        nav=[]
        if page: nav.append({'text':'◀️','callback_data':f'gpage:{int(upgrade)}:{page-1}'})
        if page+1<pages: nav.append({'text':'▶️','callback_data':f'gpage:{int(upgrade)}:{page+1}'})
        if nav: rows.append(nav)
        text=title+'\n\n'+('Mavjud sovg‘alar va narxlar:' if items else 'Hozir mos sovg‘alar topilmadi.')
        if upgrade:
            text+='\nYangilash xarajati oldindan to‘lanadi. Aniq NFT yoki blokcheynga chiqarish kafolatlanmaydi; yangilashni oluvchi Telegramda bajaradi.'
        if not enabled():
            text+='\n\nTo‘lov hali faol emas. Narxlar ma’lumot uchun.'
        elif os.getenv('SHOP_PILOT_ONLY','1')=='1':
            text+='\n\nSavdo sinovchi bilan cheklangan.'
        rows.append(back())
        return text,{'inline_keyboard':rows}
    except Exception:
        return title+'\n\nTelegram katalogini olish imkoni bo‘lmadi. Keyinroq qayta urinib ko‘ring.',{'inline_keyboard':[back()]}

def gift_plan(send,gid,upgrade):
    item=gift_catalog(send,upgrade).get(gid)
    if not item:
        return gift_page(send,upgrade)
    cost,label,_=item
    price=sale_price(cost)
    title='Yangilash huquqli sovg‘a' if upgrade else 'Telegram Gift'
    if not enabled():
        return (f'{label} {title}\nTaxminiy narx: {price} ⭐\n\nTo‘lov faol emas. Bepul so‘rov qoldirishingiz mumkin. Aniq NFT yoki yetkazish kafolatlanmaydi.',{'inline_keyboard':[[{'text':'📋 Bepul buyurtma so‘rovi','callback_data':f'grequest:{int(upgrade)}:{gid}'}],[{'text':'⬅️ Sovg‘alar','callback_data':'nft' if upgrade else 'gift'}]]})
    return (f'{label} {title}\nNarx: {price} ⭐\n\n'+TERMS+
        ('\nKolleksion yangilashni oluvchi bajaradi; aniq NFT kafolatlanmaydi.' if upgrade else '')+
        ('\n\nBot zaxirasi yetarli bo‘lmasa, bu mijoz to‘lovi bilan moliyalash sinovi. Avval kichik Gift amalda tekshiriladi. Xizmat yuborilmasa Stars qaytarilishi yoki tekshiruv talab qilinishi mumkin.' if pay_first_allowed() else '')+
        '\n\nDavom etish orqali shartlarga rozilik bildirasiz.',
        {'inline_keyboard':[[{'text':'✅ Roziman, to‘lovga o‘tish','callback_data':f'ginvoice:{int(upgrade)}:{gid}:{price}'}],
        [{'text':'⬅️ Sovg‘alar','callback_data':'nft' if upgrade else 'gift'}]]})

def gift_invoice(chat_id,uid,gid,upgrade,price,send):
    if chat_id!=uid or not enabled() or not pilot_allowed(uid):
        return send('sendMessage',{'chat_id':chat_id,'text':'Savdo faqat tasdiqlangan sinovchi uchun yoki hali faol emas.'})
    item=gift_catalog(send,upgrade).get(gid)
    if not item or sale_price(item[0])!=price or price>100000:
        return send('sendMessage',{'chat_id':chat_id,'text':'Sovg‘a narxi yoki mavjudligi o‘zgargan. Qayta tanlang.'})
    cost,label,_=item
    if not funded(cost,send) and not pay_first_allowed():
        return send('sendMessage',{'chat_id':chat_id,'text':'Sovg‘a uchun botning Stars zaxirasi yetarli emas. Pul olinmadi.','reply_markup':{'inline_keyboard':[[{'text':'📋 Bepul so‘rov qoldirish','callback_data':f'grequest:{int(upgrade)}:{gid}'}],back()]}})
    token='gift:'+secrets.token_urlsafe(24)
    if bridge_configured():
        if bridge('create',id=token,uid=uid,months=0,price=price,cost=cost,kind='gift',gift_id=gid,upgrade=int(upgrade)).get('ok') is not True:
            raise RuntimeError('Order not recorded')
    else:
        with ledger() as db:
            db.execute('INSERT INTO orders (id,uid,months,price,cost,created,state,kind,gift_id,upgrade) VALUES (?,?,?,?,?,?,?,?,?,?)',
                       (token,uid,0,price,cost,int(time.time()),'new','gift',gid,int(upgrade)))
    title='Yangilash huquqli sovg‘a' if upgrade else 'Telegram Gift'
    send('sendInvoice',{'chat_id':chat_id,'title':title,'description':'Sovg‘a to‘lovdan keyin shu akkauntga yuboriladi. Yangilash tanlangan bo‘lsa, uning xarajati oldindan to‘lanadi.',
         'payload':token,'provider_token':'','currency':'XTR','prices':[{'label':label+' '+title,'amount':price}],'start_parameter':secrets.token_hex(12)})

def gift_available(row,db,send):
    if row['kind']=='premium':
        return True
    if row['kind']!='gift': return False
    item=gift_catalog(send,bool(row['upgrade'])).get(row['gift_id'])
    if not item or item[0]!=row['cost']:
        return False
    reserved=db.execute("SELECT COUNT(*) AS total FROM orders WHERE kind='gift' AND gift_id=? AND state IN ('approved','delivering','review')",(row['gift_id'],)).fetchone()['total']
    raw=item[2]
    return all(raw.get(key,reserved+1)>reserved for key in ('remaining_count','personal_remaining_count'))

def bridge_precheckout(q,send):
    uid=q.get('from',{}).get('id')
    oid=q.get('invoice_payload')
    row=bridge('lookup',uid=uid,id=oid).get('row')
    if not row or row['price']!=q.get('total_amount'): return False
    cost=None
    limit=0
    if row['kind']=='gift':
        item=gift_catalog(send,bool(row['upgrade'])).get(row['gift_id'])
        if not item: return False
        cost=item[0]
        limit=min(item[2].get('remaining_count',10**9),item[2].get('personal_remaining_count',10**9))
    balance=send('getMyStarBalance',{}).get('amount',0)
    if type(balance) is not int or (balance<row['cost'] and not pay_first_allowed()): return False
    return bridge('reserve',pay_first=pay_first_allowed(),uid=uid,id=oid,amount=q['total_amount'],currency=q['currency'],query_id=q['id'],balance=balance,gift_cost=cost,gift_limit=limit).get('ok') is True

def precheckout(q,send):
    ok=False
    try:
        if enabled() and pilot_allowed(q.get('from',{}).get('id')) and q.get('currency')=='XTR':
            if bridge_configured():
                ok=bridge_precheckout(q,send)
            else:
                uid=q.get('from',{}).get('id')
                with ledger() as db:
                    row=db.execute('SELECT * FROM orders WHERE id=?',(q.get('invoice_payload'),)).fetchone()
                    if row and row['uid']==uid and row['price']==q.get('total_amount'):
                        if row['state']=='approved' and row['query_id']==q['id']:
                            ok=True
                        elif row['state']=='new' and int(time.time())-row['created']<=1800:
                            reserved=db.execute("SELECT COALESCE(SUM(cost),0) AS total FROM orders WHERE state IN ('approved','delivering','review')").fetchone()['total']
                            balance=send('getMyStarBalance',{}).get('amount',0)
                            if balance>=reserved+row['cost'] and gift_available(row,db,send):
                                db.execute("UPDATE orders SET state='approved',query_id=? WHERE id=?",(q['id'],row['id']))
                                ok=True
    except Exception:
        ok=False
    answer={'pre_checkout_query_id':q['id'],'ok':ok}
    if not ok:
        answer['error_message']='Buyurtma hozir bajarilmaydi. Pul olinmadi. Premium menyusidan qayta urinib ko‘ring yoki /paysupport.'
    send('answerPreCheckoutQuery',answer)

def payment(msg,send):
    data=msg['successful_payment']
    uid=msg.get('from',{}).get('id')
    chat=msg.get('chat',{})
    if chat.get('type')!='private' or chat.get('id')!=uid:
        return
    charge=data['telegram_payment_charge_id']
    payload=data['invoice_payload']
    amount=data['total_amount']
    if not store_configured():
        # Never attempt a gift when the durable receipt store is unavailable.
        # Fail the webhook so Telegram may retry the update.
        raise RuntimeError('Paid update requires persistent order store')
    if bridge_configured():
        claimed=bridge('claim',uid=uid,id=payload,charge=charge,amount=amount,currency=data.get('currency'))
        if claimed.get('duplicate'): return
        valid=claimed.get('valid') is True
        row=claimed.get('row')
    else:
        with ledger() as db:
            prior=db.execute('SELECT state FROM receipts WHERE charge=?',(charge,)).fetchone()
            if prior: return
            row=db.execute('SELECT * FROM orders WHERE id=?',(payload,)).fetchone()
            valid=bool(row and row['state']=='approved' and row['uid']==uid and row['price']==amount and data.get('currency')=='XTR')
            state='delivering' if valid else 'review'
            db.execute('INSERT INTO receipts VALUES (?,?,?,?,?)',(charge,uid,payload,amount,state))
            if valid:
                db.execute("UPDATE orders SET state='delivering',charge=? WHERE id=?",(charge,payload))
    if not valid:
        send('sendMessage',{'chat_id':uid,'text':'To‘lov qabul qilingan, buyurtma tekshiruvga yuborildi. /paysupport orqali murojaat qiling.'})
        return
    row=dict(row)
    state='review'
    if row.get('pay_first') or os.getenv('SHOP_FUNDED_GUARD','0')=='1':
        # Before making a delivery call, if actual Stars are insufficient, no gift
        # has been attempted; it is safe to try returning this exact payment.
        try:
            available=send('getMyStarBalance',{}).get('amount')
        except Exception:
            available=None
        if not isinstance(available,int) or available<row['cost']:
            try:
                if send('refundStarPayment',{'user_id':uid,'telegram_payment_charge_id':charge}) is True:
                    state='refunded'
            except Exception:
                pass
            if bridge_configured():
                if bridge('finish',uid=uid,id=payload,charge=charge,state=state).get('ok') is not True:
                    raise RuntimeError('Refund state requires reconciliation')
            else:
                with ledger() as db:
                    db.execute('UPDATE receipts SET state=? WHERE charge=?',(state,charge))
                    db.execute('UPDATE orders SET state=? WHERE id=?',(state,payload))
            send('sendMessage',{'chat_id':uid,'text':'✅ Stars qaytarildi. Xizmat yuborilmadi.' if state=='refunded' else 'To‘lov tekshiruvda. /paysupport orqali murojaat qiling.'})
            return
    try:
        if row['kind']=='gift':
            delivered=send('sendGift',{'user_id':uid,'gift_id':row['gift_id'],'pay_for_upgrade':bool(row['upgrade'])})
        elif row['kind']=='premium':
            delivered=send('giftPremiumSubscription',{'user_id':uid,'month_count':row['months'],'star_count':row['cost']})
        else:
            delivered=False
        state='fulfilled' if delivered is True else 'review'
        if delivered is False and row.get('pay_first'):
            if send('refundStarPayment',{'user_id':uid,'telegram_payment_charge_id':charge}) is True:
                state='refunded'
    except Exception as error:
        # Explicit Bot API bad-request rejection of the delivery is definitive.
        # Network failures and ambiguous outcomes require manual reconciliation.
        state='review'
        method='sendGift' if row['kind']=='gift' else 'giftPremiumSubscription'
        if (row.get('pay_first') or os.getenv('SHOP_FUNDED_GUARD','0')=='1') and str(error)==f'Telegram returned HTTP 400 for {method}':
            try:
                if send('refundStarPayment',{'user_id':uid,'telegram_payment_charge_id':charge}) is True:
                    state='refunded'
            except Exception:
                pass
    if bridge_configured():
        if bridge('finish',uid=uid,id=payload,charge=charge,state=state).get('ok') is not True:
            raise RuntimeError('Delivery state requires reconciliation')
    else:
        with ledger() as db:
            db.execute('UPDATE receipts SET state=? WHERE charge=?',(state,charge))
            db.execute('UPDATE orders SET state=? WHERE id=?',(state,payload))
    send('sendMessage',{'chat_id':uid,'text':(('✅ Sovg‘a yuborildi!' if row['kind']=='gift' else '✅ Premium yuborildi! Muddat: '+str(row['months'])+' oy.') if state=='fulfilled' else ('✅ Stars qaytarildi. Xizmat yuborilmadi.' if state=='refunded' else 'To‘lov qayd etildi. Yetkazilish tekshiruvda. /paysupport orqali murojaat qiling.'))})

def orders(uid):
    if not store_configured():
        return '📋 Raqamli xizmatlar buyurtmalari\n\nDoimiy buyurtma bazasi hali ulanmagan.'
    try:
        if bridge_configured():
            records=bridge('orders',uid=uid).get('rows',[])
        else:
            with ledger() as db:
                records=db.execute('SELECT months,price,state,kind,upgrade FROM orders WHERE uid=? ORDER BY created DESC LIMIT 10',(uid,)).fetchall()
    except Exception:
        return '📋 Buyurtmalar bazasi vaqtincha mavjud emas. /paysupport orqali murojaat qiling.'
    labels={'requested':'Bepul so‘rov — to‘lanmagan','new':'To‘lov kutilmoqda','approved':'To‘lov tasdig‘i kutilmoqda','delivering':'Tekshiruvda','fulfilled':'Bajarildi','review':'Tekshiruvda','refunded':'Stars qaytarildi'}
    return '📋 Raqamli xizmatlar buyurtmalari\n\n'+('\n'.join(f"{('Kolleksion yangilashli Gift' if r['upgrade'] else 'Gift') if r['kind']=='gift' else str(r['months'])+' oy Premium'} — {r['price']} ⭐ — {labels.get(r['state'],r['state'])}" for r in records) or 'Buyurtma yo‘q.')

def support_text():
    contact=support()
    return ('To‘lov muammosi bo‘lsa, buyurtma chekini saqlang. Xarid bo‘yicha Telegram emas, sotuvchi javobgar.\nSotuvchi: '+contact if contact else 'To‘lov yordami kontakti hali sozlanmagan. Premium savdosi faol emas.')
