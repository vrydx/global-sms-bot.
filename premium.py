"""Telegram Stars Premium orders. Live sales require a persistent disk and owner configuration."""
import os
import re
import sqlite3
import secrets
import time
from contextlib import contextmanager

COSTS={3:1000,6:1500,12:2500}
TERMS=('Premium faqat to‘lov qilgan Telegram akkauntiga yuboriladi. '
       'Narx Telegram Starsda ko‘rsatiladi. To‘lovdan oldin muddat va narxni tekshiring. '
       'Yetkazilmagan yoki muammoli buyurtma bo‘yicha /paysupport orqali sotuvchiga murojaat qiling. '
       'Nizolar va qaytarish so‘rovlari sotuvchi tomonidan ko‘rib chiqiladi.')

def support():
    name=os.getenv('PREMIUM_SUPPORT_USERNAME','').strip().lstrip('@')
    return '@'+name if re.fullmatch(r'[A-Za-z0-9_]{5,32}',name) else ''

def db_path():
    directory=os.getenv('PREMIUM_DATA_DIR','').strip()
    # Refuse ephemeral filesystem, including a directory merely created on a free service.
    if not directory or directory=='/' or not os.path.isabs(directory) or not os.path.ismount(directory):
        return None
    return os.path.join(directory,'premium.sqlite3')

def prices():
    try:
        result={m:int(os.getenv('PREMIUM_PRICE_'+str(m),'')) for m in COSTS}
        return result if all(COSTS[m]<=p<=100000 for m,p in result.items()) else {}
    except ValueError:
        return {}

def enabled():
    return bool(os.getenv('PREMIUM_SALES_ENABLED')=='1' and db_path() and support() and prices())

@contextmanager
def ledger():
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
    if not enabled():
        return ('⭐ Telegram Premium\n\n3 oy — 1000 ⭐\n6 oy — 1500 ⭐\n12 oy — 2500 ⭐\n\nYuqoridagilar Telegramning bot uchun xarajatlari, sotuv narxi emas. Avtomatik xarid hali faol emas.',
                {'inline_keyboard':[[{'text':'Rasmiy Premium','url':'https://telegram.org/faq_premium'}],back()]})
    return ('⭐ Telegram Premium\n\nO‘zingiz uchun obuna muddatini tanlang. To‘lov Telegram Stars orqali.',
            {'inline_keyboard':[[{'text':f'{m} oy — {p} ⭐','callback_data':f'premium_plan:{m}'}] for m,p in price.items()]+[back()]})

def plan(months):
    if not enabled() or months not in COSTS:
        return page()
    p=prices()[months]
    return (f'⭐ Premium — {months} oy\nNarx: {p} ⭐\n\n'+TERMS+'\n\nDavom etish orqali shartlarga rozilik bildirasiz.',
        {'inline_keyboard':[[{'text':'✅ Roziman, to‘lovga o‘tish','callback_data':f'premium_invoice:{months}:{p}'}],[{'text':'⬅️ Premium','callback_data':'premium'}]]})

def invoice(chat_id,uid,months,price,send):
    if chat_id!=uid or not enabled() or prices().get(months)!=price:
        send('sendMessage',{'chat_id':chat_id,'text':'Premium savdosi faol emas yoki narx o‘zgargan. Menyudan qayta tanlang.'})
        return
    token='premium:'+secrets.token_urlsafe(24)
    with ledger() as db:
        db.execute('INSERT INTO orders (id,uid,months,price,cost,created,state) VALUES (?,?,?,?,?,?,?)',
                   (token,uid,months,price,COSTS[months],int(time.time()),'new'))
    send('sendInvoice',{'chat_id':chat_id,'title':f'Telegram Premium — {months} oy',
         'description':'To‘lov tasdiqlangach, Premium shu akkauntga yuboriladi.',
         'payload':token,'provider_token':'','currency':'XTR',
         'prices':[{'label':f'Premium {months} oy','amount':price}],'start_parameter':secrets.token_hex(12)})

def precheckout(q,send):
    ok=False
    try:
        if enabled() and q.get('currency')=='XTR':
            uid=q.get('from',{}).get('id')
            with ledger() as db:
                row=db.execute('SELECT * FROM orders WHERE id=?',(q.get('invoice_payload'),)).fetchone()
                if row and row['uid']==uid and row['price']==q.get('total_amount'):
                    if row['state']=='approved' and row['query_id']==q['id']:
                        ok=True
                    elif row['state']=='new' and int(time.time())-row['created']<=1800:
                        reserved=db.execute("SELECT COALESCE(SUM(cost),0) FROM orders WHERE state IN ('approved','delivering','review')").fetchone()[0]
                        balance=send('getMyStarBalance',{}).get('amount',0)
                        if balance>=reserved+row['cost']:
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
    if not db_path():
        # Never attempt a gift when the durable receipt store is unavailable.
        # Fail the webhook so Telegram may retry the update.
        raise RuntimeError('Paid update requires persistent order store')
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
    try:
        delivered=send('giftPremiumSubscription',{'user_id':uid,'month_count':row['months'],'star_count':row['cost']})
        state='fulfilled' if delivered is True else 'review'
    except Exception:
        # A timeout may mean the gift was actually delivered. Never retry automatically
        # or refund before the operator reconciles the Telegram transaction.
        state='review'
    with ledger() as db:
        db.execute('UPDATE receipts SET state=? WHERE charge=?',(state,charge))
        db.execute('UPDATE orders SET state=? WHERE id=?',(state,payload))
    send('sendMessage',{'chat_id':uid,'text':('✅ Premium yuborildi! Muddat: '+str(row['months'])+' oy.' if state=='fulfilled' else 'To‘lov qayd etildi. Yetkazilish tekshiruvda. /paysupport orqali murojaat qiling.')})

def orders(uid):
    if not db_path():
        return '📋 Premium buyurtmalari\n\nDoimiy buyurtma bazasi hali ulanmagan.'
    with ledger() as db:
        records=db.execute('SELECT months,price,state FROM orders WHERE uid=? ORDER BY created DESC LIMIT 10',(uid,)).fetchall()
    labels={'new':'To‘lov kutilmoqda','approved':'To‘lov tasdig‘i kutilmoqda','delivering':'Tekshiruvda','fulfilled':'Bajarildi','review':'Tekshiruvda'}
    return '📋 Premium buyurtmalari\n\n'+('\n'.join(f"{r['months']} oy — {r['price']} ⭐ — {labels.get(r['state'],r['state'])}" for r in records) or 'Buyurtma yo‘q.')

def support_text():
    contact=support()
    return ('To‘lov muammosi bo‘lsa, buyurtma chekini saqlang. Xarid bo‘yicha Telegram emas, sotuvchi javobgar.\nSotuvchi: '+contact if contact else 'To‘lov yordami kontakti hali sozlanmagan. Premium savdosi faol emas.')
