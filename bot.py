"""Uzbek-language Telegram digital services shop."""
import json
import html
import os
import re
import time
import threading
from collections import OrderedDict
import urllib.request
import urllib.error
import urllib.parse
import datetime
from decimal import Decimal, ROUND_CEILING
import premium
import business_shop
import ton_market
import stars_resale
import game_checkout
import tgtools

def blue_keyboard(rows):
    return [[{**button,'style':'danger' if button.get('style')=='danger' else 'primary'} for button in row] for row in rows]

def screen(text, rows=None):
    return text, {'inline_keyboard': blue_keyboard(rows or [[{'text':'⬅️ Asosiy menyu','callback_data':'services'}]])}

MAIN_KEYS = [
    ['🛍 Fragment Market', '🏷 Username Market'],
    ['📋 Buyurtmalar', '👤 Mening profilim'],
    ['💳 Hisob to‘ldirish'],
    ['⭐ Premium'],
    ['🎁 Gift', '💎 NFT'],
    ['📈 NFT Trader', '💰 Earn GRAM'],
    ['📣 SMM xizmatlari', '📢 Kanalimiz'],
    ['📚 Qo‘llanma', '☎️ Murojaat'],
]
KEY_VIEWS = dict(zip(sum(MAIN_KEYS, []), ['fragment','fragment_names','orders','account','billing','premium','gift','nft','trader','earn','smm','channel','guide','support']))

def role_for(user_id, owner=None):
    """Explicit numeric allowlist; no username-based or self-granted roles."""
    if type(user_id) is not int or not 0 < user_id < 2**52:
        return 'user'
    if type(owner) is int and user_id == owner:
        return 'owner'
    raw = os.getenv('SHOP_ADMIN_IDS', '').strip()
    ids = [part.strip() for part in raw.split(',')] if raw else []
    if ids and all(re.fullmatch(r'[1-9][0-9]{0,15}', part) and int(part) < 2**52 for part in ids):
        if user_id in {int(part) for part in ids}:
            return 'admin'
    return 'user'


def profile_page(user_id, owner=None, admin_only=False, identity=None):
    role = role_for(user_id, owner)
    if admin_only and role == 'user':
        return screen('🔒 Admin profiliga ruxsat yo‘q.')
    labels = {'owner': '👑 Egasi', 'admin': '🛡 Administrator', 'user': '👤 Mijoz'}
    identity = identity if isinstance(identity, dict) and identity.get('id') == user_id else {}
    name = ' '.join(str(identity.get(k) or '') for k in ('first_name','last_name')).strip()
    name = ' '.join(name.split())[:128]
    username = identity.get('username')
    username = '@'+username if isinstance(username,str) and re.fullmatch(r'[A-Za-z0-9_]{1,32}',username) else '—'
    text = ('🛡 Maxsus admin profili' if admin_only else '👤 Mening profilim') + '\n━━━━━━━━━━━━━━'
    text += f'\nIsm: {name or "—"}\nUsername: {username}\n🆔 Telegram ID: {user_id}\nLavozim: {labels[role]}'
    rows = [[{'text':'📋 Mening buyurtmalarim','callback_data':'orders'}],
            [{'text':'💎 Ochiq NFTlarim','callback_data':'my_public_gifts'}]]
    if admin_only:
        text += '\n\nBusiness ulanishi shart emas. Hozirgi vakolat: holatni ko‘rish; pul yoki NFT o‘tkazilmaydi.'
        rows.insert(0,[{'text':'💰 Bot balansi va foyda','callback_data':'admin_finance'}])
        rows.insert(1,[{'text':'💳 Savdo holati','callback_data':'admin_health'}])
        rows.insert(2,[{'text':'💰 Portals balans','callback_data':'trader_wallet'},{'text':'💎 Portals NFTlar','callback_data':'trader_inventory'}])
        rows.insert(3,[{'text':'💳 StarsAPI kassa balansi','callback_data':'fragment_wallet'}])
        rows.insert(4,[{'text':'💰 Provayder depozitlari','callback_data':'provider_deposits'}])
        rows.append([{'text':'🔗 Business (ixtiyoriy)','callback_data':'business_status'}])
        rows.append([{'text':'💎 Business NFTlarim','callback_data':'admin_collectibles'}])
        rows.append([{'text':'👤 Shaxsiy profil','callback_data':'account'}])
        if role == 'owner':
            text += '\n\nAdmin huquqi serverdagi tasdiqlangan Telegram ID ro‘yxati orqali beriladi.'
    else:
        text += '\n\nShaxsiy savdo profili • Telegram Business ixtiyoriy. So‘mda narx, Stars orqali to‘lov.'
        rows.insert(0,[{'text':'💳 Hamyon va xaridlar tarixi','callback_data':'customer_wallet','style':'primary'}])
        rows.insert(1,[{'text':'🌟 Stars olish','callback_data':'fragment_stars'},{'text':'🔗 Business','callback_data':'customer_business'}])
        if role != 'user':
            rows.append([{'text':'🛡 Admin profil','callback_data':'admin'}])
    rows.append([{'text':'⬅️ Asosiy menyu','callback_data':'services'}])
    return screen(text, rows)


def finance_amount(tx):
    whole, nano = tx.get('amount'), tx.get('nanostar_amount', 0)
    if type(whole) is not int or type(nano) is not int or not 0 <= nano < 10**9:
        raise ValueError('Invalid Star transaction amount')
    return abs(Decimal(whole)) + Decimal(nano)/Decimal(10**9)


def finance_summary(transactions):
    if not isinstance(transactions,list) or len(transactions)>100:
        raise ValueError('Invalid Star history')
    totals = dict(invoices=Decimal(0), refunds=Decimal(0), delivery=Decimal(0),
                  other_out=Decimal(0), other_in=Decimal(0))
    refunded_ids=set()
    payments=[]
    seen=set()
    for tx in transactions:
        if not isinstance(tx,dict) or not isinstance(tx.get('id'),str):
            raise ValueError('Invalid Star transaction')
        incoming=isinstance(tx.get('source'),dict)
        outgoing=isinstance(tx.get('receiver'),dict)
        if incoming==outgoing:
            raise ValueError('Unknown Star transaction direction')
        direction='in' if incoming else 'out'
        unique=(tx['id'],direction)
        if unique in seen:
            raise ValueError('Duplicate Star transaction')
        seen.add(unique)
        amount=finance_amount(tx)
        party=tx['source'] if incoming else tx['receiver']
        kind=party.get('transaction_type') if party.get('type')=='user' else None
        if incoming and kind=='invoice_payment':
            totals['invoices']+=amount
            payments.append((tx,party))
        elif outgoing and kind=='invoice_payment':
            totals['refunds']+=amount
            refunded_ids.add(tx['id'])
        elif outgoing and kind in ('gift_purchase','premium_purchase'):
            totals['delivery']+=amount
        else:
            totals['other_in' if incoming else 'other_out']+=amount
            # A refund can reuse the original transaction ID, irrespective
            # of whether its receiver includes the original transaction type.
            if outgoing:
                refunded_ids.add(tx['id'])
    return totals,payments,refunded_ids


def finance_text_amount(value):
    return format(value.quantize(Decimal('0.000000001')),'f').rstrip('0').rstrip('.') if value else '0'


def admin_finance_page(uid,owner,send):
    if role_for(uid,owner)=='user':
        return screen('🔒 Moliyaviy hisobot faqat tasdiqlangan admin uchun.')
    rows=[[{'text':'🔄 Hisobotni yangilash','callback_data':'admin_finance'}],
          [{'text':'⬅️ Admin profil','callback_data':'admin'}]]
    try:
        balance=send('getMyStarBalance',{})
        if not isinstance(balance,dict): raise ValueError('Balance unavailable')
        whole=balance.get('amount')
        if type(whole) is not int or whole<0: raise ValueError('Balance unavailable')
        real_balance=finance_amount(balance)
        data=send('getStarTransactions',{'offset':0,'limit':100})
        if not isinstance(data,dict): raise ValueError('History unavailable')
        transactions=data.get('transactions')
        totals,payments,refund_ids=finance_summary(transactions)
    except Exception:
        return screen('💰 Bot moliyasi\nTelegram balans yoki tranzaksiya tarixini tasdiqlay olmadi. Soxta balans ko‘rsatilmaydi.',rows)
    fmt=finance_text_amount
    text=('💰 BOT MOLIYASI\n━━━━━━━━━━━━━━\n'
          f'Botning Telegram Stars balansi: {fmt(real_balance)} ⭐\n\n'
          f'So‘nggi {len(transactions)} tranzaksiya (ko‘pi bilan 100):\n'
          f'📥 Invoice tushumi: {fmt(totals["invoices"])} ⭐\n'
          f'📤 Refund: {fmt(totals["refunds"])} ⭐\n'
          f'🎁 Gift/Premium xarajati: {fmt(totals["delivery"])} ⭐\n'
          f'Boshqa tushum: {fmt(totals["other_in"])} ⭐\n'
          f'Boshqa chiqim: {fmt(totals["other_out"])} ⭐\n')
    # A cash-flow difference is not profit. Reconcile only a bounded sample
    # of durable fulfilled orders to the original Telegram charge.
    verified=0
    margin=Decimal(0)
    if premium.bridge_configured():
        for tx,party in sorted(payments,key=lambda pair: pair[0].get('date',0) if type(pair[0].get('date')) is int else 0,reverse=True)[:3]:
            if tx['id'] in refund_ids:
                continue
            order_id=party.get('invoice_payload')
            buyer=(party.get('user') or {}).get('id') if isinstance(party.get('user'),dict) else None
            if not isinstance(order_id,str) or not re.fullmatch(r'(gift|premium):[A-Za-z0-9_-]{20,64}',order_id) or type(buyer) is not int:
                continue
            try:
                row=premium.bridge('lookup',uid=buyer,id=order_id).get('row')
                if not isinstance(row,dict) or row.get('state')!='fulfilled' or row.get('charge')!=tx['id'] or row.get('uid')!=buyer:
                    continue
                cost,price=row.get('cost'),row.get('price')
                if type(cost) is not int or type(price) is not int or not 0<cost<=100000 or not 0<price<=100000 or finance_amount(tx)!=Decimal(price):
                    continue
                margin+=Decimal(price-cost)
                verified+=1
            except Exception:
                continue
    if verified:
        text+=f'\nBaza bilan solishtirilgan {verified} ta bajarilgan buyurtma: yalpi marja {fmt(margin)} ⭐ (hosting va boshqa xarajatlardan oldin).'
    else:
        text+='\nTasdiqlangan bajarilgan buyurtma marjasi: ma’lumot yo‘q.'
    text+=('\n\nBu hisobot jami sof foyda yoki yechishga tayyor mablag‘ emas. '
           'NFT, refund zaxirasi va hosting uchun mablag‘ni alohida rejalashtiring. '
           'Bot balansi shaxsiy balans emas. Fragment mukofotiga Stars yechish 21 kungacha kutishi mumkin. '
           'Avtomatik pul yechish va shaxsiy xarid o‘chirilgan.')
    return screen(text,rows)


# Offline checks: actual Telegram direction, matching refund ID, no false
# settled profit or spendable balance from invoice receipts.
_finance_test,_,_finance_refunds=finance_summary([
    {'id':'a','amount':110,'source':{'type':'user','transaction_type':'invoice_payment'}},
    {'id':'b','amount':100,'receiver':{'type':'user','transaction_type':'gift_purchase'}},
    {'id':'a','amount':110,'receiver':{'type':'user','transaction_type':'invoice_payment'}}])
assert _finance_test['invoices']==110 and _finance_test['delivery']==100 and _finance_test['refunds']==110 and 'a' in _finance_refunds
assert finance_text_amount(Decimal('100'))=='100'
del _finance_test,_finance_refunds


def main_menu(user_id, owner=None):
    native_active=premium.enabled() and premium.pilot_allowed(user_id)
    status=('Avval to‘lov • Telegram Stars' if premium.pay_first_allowed() else 'Telegram Stars • zaxira tekshiriladi') if native_active else 'Katalog va bepul so‘rovlar'
    rows=[
        [{'text':'✦  Fragment Market','callback_data':'fragment'}],
        [{'text':'🌟  Telegram Stars','callback_data':'fragment_stars'}],
        [{'text':'⭐  Telegram Premium','callback_data':'premium'}],
        [{'text':'🎮  Donat Market • UC / Diamonds','callback_data':'pubg_uc'}],
        [{'text':'💎  Gift & NFT Market','callback_data':'nft'}],
        [{'text':'🏷  Username Market','callback_data':'fragment_names'}],
        [{'text':'📱  Collectible +888','callback_data':'fragment_numbers'}],
        [{'text':'📈 NFT Trader','callback_data':'trader'},{'text':'💰 Earn GRAM','callback_data':'earn'}],
        [{'text':'💳  To‘lov va karta usullari','callback_data':'fragment_checkout'}],
        [{'text':'👤 Profil','callback_data':'account'},{'text':'💳 Hamyon','callback_data':'customer_wallet'}],
        [{'text':'📋 Buyurtmalar','callback_data':'orders'},{'text':'🎮 Donat tarixi','callback_data':'gameorders'}],
        [{'text':'📣 SMM','callback_data':'smm'},{'text':'📚 Qo‘llanma','callback_data':'guide'}],
        [{'text':'💳 Karta orqali Stars','callback_data':'card_payment'},{'text':'💳 To‘lov holati','callback_data':'payment_status'}],
        [{'text':'☎️ Yordam','callback_data':'support'},{'text':'📢 Kanal','url':'https://t.me/davlatbei'}]]
    if role_for(user_id,owner)!='user':
        rows.append([{'text':'🛡 Admin panel','callback_data':'admin'},{'text':'💰 Depozitlar','callback_data':'provider_deposits'}])
    return screen('✦ Abdullokh × Davlatbek\n'
                  'Telegram Digital Market\n'
                  '━━━━━━━━━━━━━━━━━━━━\n\n'
                  'DIGITAL MARKETPLACE\n'
                  'Stars • Premium • Game top-up\n'
                  'Gifts • Collectibles • Usernames\n\n'
                  f'🆔 {user_id}\n💳 {status}\n\n'
                  'Quyidagi bo‘limlardan birini tanlang.',rows)

_welcome_lock=threading.Lock()
_welcome_last=OrderedDict()


_sticker_lock=threading.Lock()
_sticker_cache=None

def welcome_sticker_choice(send):
    # Use actual Telegram metadata, never fabricated premium IDs or purchases.
    global _sticker_cache
    with _sticker_lock:
        if _sticker_cache and time.monotonic()-_sticker_cache[0]<3600:
            return _sticker_cache[1]
        configured=os.getenv('SHOP_WELCOME_STICKER_FILE_ID','').strip()
        if configured:
            return configured,'configured'
        fallback=None
        names=[os.getenv('SHOP_PREMIUM_STICKER_SET','').strip() or 'UtyaDuck','HotCherry']
        for name in dict.fromkeys(names):
            if not re.fullmatch(r'[A-Za-z0-9_]{1,64}',name): continue
            try:
                result=send('getStickerSet',{'name':name})
                stickers=[item for item in result.get('stickers',[]) if isinstance(item,dict) and isinstance(item.get('file_id'),str) and item.get('file_id') and item.get('type')=='regular']
                preferred=[item for item in stickers if isinstance(item.get('premium_animation'),dict) and item['premium_animation'].get('file_id')]
                if preferred:
                    selected=next((item for item in preferred if item.get('emoji') in ('👋','🎉','👍','✨')),preferred[0])
                    choice=(selected['file_id'],'premium')
                    _sticker_cache=(time.monotonic(),choice)
                    return choice
                if not fallback:
                    animated=next((item for item in stickers if item.get('is_animated') or item.get('is_video')),None)
                    if animated: fallback=(animated['file_id'],'animated')
            except (TelegramError,ValueError,TypeError,AttributeError):
                pass
        if fallback:
            _sticker_cache=(time.monotonic(),fallback)
            return fallback
        try:
            gifts=send('getAvailableGifts',{}).get('gifts',[])
            stickers=[g.get('sticker',{}) for g in gifts if isinstance(g,dict)]
            stickers=[item for item in stickers if isinstance(item,dict) and isinstance(item.get('file_id'),str) and item.get('file_id')]
            chosen=next((item for item in stickers if item.get('is_animated') or item.get('is_video')),None)
            if chosen is None: chosen=next(iter(stickers),None)
            if chosen:
                choice=(chosen['file_id'],'animated-gift' if chosen.get('is_animated') or chosen.get('is_video') else 'gift')
                _sticker_cache=(time.monotonic(),choice)
                return choice
        except (TelegramError,ValueError,TypeError,AttributeError):
            pass
        return '', 'unavailable'

def welcome_sticker(chat_id,send):
    # One greeting per chat per 10 minutes. Sending a sticker is not a gift purchase.
    with _welcome_lock:
        now=time.monotonic()
        if chat_id in _welcome_last and now-_welcome_last[chat_id]<600:
            return
        _welcome_last[chat_id]=now
        _welcome_last.move_to_end(chat_id)
        while len(_welcome_last)>2048: _welcome_last.popitem(last=False)
    file_id,_=welcome_sticker_choice(send)
    if file_id:
        try:
            send('sendSticker',{'chat_id':chat_id,'sticker':file_id,'disable_notification':True,
                                'reply_markup':{'remove_keyboard':True}})
            return
        except TelegramError:
            pass
    send('sendMessage',{'chat_id':chat_id,'text':'✨ Digital Market’ga xush kelibsiz!',
                        'reply_markup':{'remove_keyboard':True},'disable_notification':True})


def send_menu(chat_id,user_id,send,owner=None,previous=None,greet=False):
    # Remove persistent legacy reply keyboards even when sticker greeting is throttled.
    if previous is None:
        send('sendMessage',{'chat_id':chat_id,'text':'✨ Menyu yangilandi.','reply_markup':{'remove_keyboard':True},'disable_notification':True})
    if greet:
        welcome_sticker(chat_id,send)
    text,markup=main_menu(user_id,owner)
    caption=html.escape(text).replace('Abdullokh × Davlatbek','<b>Abdullokh × Davlatbek</b>',1).replace('Telegram Digital Market','<i>Telegram Digital Market</i>',1)
    payload={'chat_id':chat_id,'text':caption,'parse_mode':'HTML','link_preview_options':{'is_disabled':True},'reply_markup':markup}
    if previous and previous.get('text') and previous.get('message_id'):
        try:
            send('editMessageText',{**payload,'message_id':previous['message_id']})
            return
        except TelegramError:
            pass
    send('sendMessage',payload)


SMM_SECTIONS={
    'content':('📝 Kontent va matn','Post matnlari, kontent reja va brend ovozi bo‘yicha xizmatlar.'),
    'design':('🎨 Dizayn','Post, banner va vizual uslub bo‘yicha xizmatlar.'),
    'ads':('📊 Reklama strategiyasi','Rasmiy reklama kampaniyalari va auditoriya tahlili.'),
    'audit':('🔎 Sahifa auditi','Kontent sifati, sahifa tuzilishi va rivojlanish rejasi.'),
}

def smm_page():
    rows=[[{'text':title,'callback_data':'smm:'+key}] for key,(title,_) in SMM_SECTIONS.items()]
    rows.append([{'text':'⬅️ Asosiy menyu','callback_data':'services'}])
    return screen('📣 SMM xizmatlari\n\nKontent, dizayn va reklama bo‘yicha xizmatlar. Soxta obunachi, bot faolligi yoki kafolatlangan natija sotilmaydi.\nNarxlar va ijrochi hali belgilanmagan.',rows)

def smm_detail(key):
    title,description=SMM_SECTIONS[key]
    rows=[]
    contact=premium.support()
    if contact:
        rows.append([{'text':'☎️ Xizmat haqida so‘rash','url':'https://t.me/'+contact[1:]}])
    rows.append([{'text':'⬅️ SMM','callback_data':'smm'}])
    return screen(title+'\n\n'+description+'\n\nNarx va muddat administrator bilan kelishiladi. Hozir avtomatik buyurtma yoki to‘lov mavjud emas.',rows)

DIGITAL_SERVICES = {
    'premium': ('⭐ Telegram Premium', 'Telegram Premium obunasi yoki sovg‘a obunasi uchun rasmiy Telegram xizmatidan foydalaning.', 'Premium haqida', 'https://telegram.org/faq_premium'),
    'stars': ('🌟 Telegram Stars', 'Stars xarid qilish uchun Telegram sozlamalaridagi My Stars yoki rasmiy PremiumBot xizmatidan foydalaning.', 'Rasmiy PremiumBot', 'https://t.me/PremiumBot'),
    'gift': ('🎁 Telegram Gift', 'Sovg‘a yuborish uchun qabul qiluvchining Telegram profilini oching va Send a Gift bo‘limini tanlang.', 'Sovg‘alar haqida', 'https://telegram.org/faq#q-what-are-gifts'),
    'nft': ('💎 NFT / kolleksion sovg‘alar', 'Kolleksion sovg‘alarni Telegram profilidagi Gifts bo‘limida ko‘rish va boshqarish mumkin. Blokcheyn tranzaksiyalarida ehtiyot bo‘ling.', 'Kolleksion sovg‘alar haqida', 'https://telegram.org/faq#q-what-are-collectible-gifts'),
}

def digital_service(name):
    if name=='stars':
        return screen('🌟 Telegram Stars\n\nStars xaridini Telegramning o‘z xarid oynasida amalga oshirish mumkin. Bot orqali Stars qayta sotilmaydi. Bu xaridlardan botga foyda tushmaydi.\n\nPremium va Gift buyurtmalari uchun Stars orqali to‘lov tizimi tayyorlanmoqda.',
            [[{'text':'💫 Stars balansini ochish','url':'tg://stars'}],
             [{'text':'⭐ Premium','callback_data':'premium'},{'text':'🎁 Gift','callback_data':'gift'}],
             [{'text':'⬅️ Asosiy menyu','callback_data':'services'}]])
    title,desc,label,url=DIGITAL_SERVICES[name]
    return screen(title+'\n\n'+desc+'\n\nBot ichida sotuv va to‘lov faol emas. Faqat rasmiy Telegram yo‘riqnomasi yoki xizmatiga o‘tish mumkin.',
        [[{'text':label,'url':url}],
         [{'text':'⬅️ Asosiy menyu','callback_data':'services'}]])

# Portals pricing is deliberately read-only until a funded, tested fulfillment
# integration and durable payment reconciliation are available.
_PORTALS_ROOT = 'https://portal-market.com/partners'
_portals_lock = threading.Lock()
_portals_cache = None
_portals_cache_time = 0.0
_portals_retry_after = 0.0
_portals_last_request = 0.0
_NFT_WITHDRAW_FEE = Decimal('0.35')


def nft_decimal(value, minimum, maximum):
    if isinstance(value, bool) or not re.fullmatch(r'[0-9]{1,12}(?:\.[0-9]{1,12})?', str(value)):
        raise ValueError('Invalid NFT price or rate')
    value = Decimal(str(value))
    if not minimum <= value <= maximum:
        raise ValueError('NFT price or rate outside configured bounds')
    return value


_uzs_lock=threading.Lock()
_uzs_cached=None


def usd_uzs_rate():
    global _uzs_cached
    with _uzs_lock:
        now=time.monotonic()
        if _uzs_cached and now-_uzs_cached[0]<900:
            return _uzs_cached[1],_uzs_cached[2]
        try:
            date=datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=5))).date()
            url='https://cbu.uz/uz/arkhiv-kursov-valyut/json/USD/'+date.isoformat()+'/'
            req=urllib.request.Request(url,headers={'Accept':'application/json','User-Agent':'DigitalMarketRates/1.0'})
            with urllib.request.urlopen(req,timeout=4) as resp:
                data=resp.read(64001)
            if len(data)>64000: raise ValueError('Rate response too large')
            rows=json.loads(data)
            row=next(x for x in rows if isinstance(x,dict) and x.get('Ccy')=='USD')
            rate=nft_decimal(row['Rate'],Decimal(1000),Decimal(100000))
            nominal=nft_decimal(row['Nominal'],Decimal(1),Decimal(1000))
            effective=datetime.datetime.strptime(row['Date'],'%d.%m.%Y').date()
            if effective>date or (date-effective).days>7: raise ValueError('Stale rate')
            _uzs_cached=(now,rate/nominal,effective.isoformat())
            return _uzs_cached[1],_uzs_cached[2]
        except Exception:
            return None,None


def uzs_display(usd,rate):
    if rate is None: return 'so‘m kursi tasdiqlanmadi'
    amount=int((Decimal(usd)*rate).to_integral_value(rounding=ROUND_CEILING))
    return f'{amount:,}'.replace(',',' ')+' so‘m'


def usd_sale_quote(cost,markup):
    return Decimal(cost)*(100+Decimal(markup))/100


def gram_uzs_rate():
    try:
        usd,_=usd_uzs_rate()
        if usd is None or not os.getenv('NFT_PROVIDER_API_KEY','').strip(): return None
        gram,_=_portals_quotes(os.environ['NFT_PROVIDER_API_KEY'].strip())
        return usd*gram
    except Exception:
        return None


def nft_quote_stars(price, usd_per_gram, markup, reserve_gram, reward_usd_per_star):
    cost = (price + _NFT_WITHDRAW_FEE + reserve_gram) * usd_per_gram
    gross = cost * (1 + markup / 100)
    return int((gross / reward_usd_per_star).to_integral_value(rounding=ROUND_CEILING))


def nft_pricing_config():
    markup = nft_decimal(os.getenv('NFT_MARKUP_PERCENT', '10'), Decimal(0), Decimal(200))
    reserve = nft_decimal(os.getenv('NFT_NETWORK_RESERVE_GRAM', '0.05'), Decimal(0), Decimal(10))
    reward = nft_decimal(os.getenv('NFT_NET_USD_PER_STAR', '0.013'), Decimal('0.0001'), Decimal('0.1'))
    return markup, reserve, reward


class _PortalsNoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_PORTALS_ERROR_CODES={
    'PARTNER_INVALID_KEY':'API kaliti yaroqsiz yoki yangilangan.',
    'PARTNER_KEY_DISABLED':'API kaliti o‘chirilgan.',
    'PARTNER_USER_BANNED':'Provayder hisobga kirishni cheklagan.',
    'PARTNER_SUBSCRIPTION_REQUIRED':'Partner API tarifini tanlang.',
    'PARTNER_SUBSCRIPTION_EXPIRED':'Partner API tarifi tugagan.',
    'PARTNER_READ_ONLY':'Yozish ruxsati o‘chiq yoki 24 soatlik muddat tugamagan.',
    'PARTNER_FREE_PLAN_CONDITIONS':'Bepul API tarifi shartlari bajarilmagan.',
}
class PortalsAccessError(RuntimeError):
    def __init__(self,status,code):
        self.code=status
        self.provider_code=code
        super().__init__('Portals HTTP '+str(status)+'; '+code)

def portals_error_detail(error):
    if isinstance(error,PortalsAccessError):
        return _PORTALS_ERROR_CODES.get(error.provider_code,'Portals API so‘rovi vaqtincha rad etildi.')
    return 'Portals bilan ulanish tasdiqlanmadi.'

def _portals_get(path, key):
    global _portals_last_request
    remaining = 1.1 - (time.monotonic() - _portals_last_request)
    if remaining > 0:
        time.sleep(remaining)
    _portals_last_request = time.monotonic()
    request = urllib.request.Request(_PORTALS_ROOT + path, headers={
        'Authorization': 'partners ' + key, 'Accept': 'application/json',
        'User-Agent': 'DigitalCollectiblesQuote/1.0'}, method='GET')
    try:
        with urllib.request.build_opener(_PortalsNoRedirect()).open(request, timeout=5) as response:
            raw = response.read(2000001)
    except urllib.error.HTTPError as error:
        status=error.code
        code='unknown'
        try:
            body=error.read(8193)
            data=json.loads(body) if len(body)<=8192 else None
            reason=data.get('code') if isinstance(data,dict) else None
            if isinstance(reason,str) and reason in _PORTALS_ERROR_CODES:
                code=reason
        except (ValueError,TypeError,OSError):
            pass
        finally:
            error.close()
        raise PortalsAccessError(status,code) from None
    if len(raw) > 2000000:
        raise ValueError('Portals response too large')
    result = json.loads(raw)
    if not isinstance(result, dict):
        raise ValueError('Unexpected Portals response')
    return result


def _portals_quotes(key):
    global _portals_cache, _portals_cache_time, _portals_retry_after
    with _portals_lock:
        now = time.monotonic()
        if _portals_cache is not None and now - _portals_cache_time < 60:
            return _portals_cache
        if now < _portals_retry_after:
            raise RuntimeError('Portals temporarily unavailable')
        try:
            config = _portals_get('/market/config', key)
            rate = nft_decimal(config.get('usd_course'), Decimal('0.000001'), Decimal(100000))
            query = urllib.parse.urlencode({'status':'listed','is_owned':'false','mint_status':'not_minted',
                                            'sort_by':'price asc','limit':20})
            data = _portals_get('/nfts/search?' + query, key)
            if not isinstance(data.get('results'), list):
                raise ValueError('Unexpected Portals listing response')
            items = []
            for item in data['results'][:20]:
                if not isinstance(item, dict) or item.get('status') != 'listed' or item.get('is_owned') is not False:
                    continue
                slug = item.get('tg_id')
                name = item.get('name')
                number = item.get('external_collection_number')
                if not isinstance(slug, str) or not re.fullmatch(r'[A-Za-z0-9]+-[0-9]{1,12}', slug):
                    continue
                if not isinstance(name, str) or not name.strip() or len(name) > 100:
                    continue
                if type(number) is not int or number <= 0 or slug.rsplit('-',1)[-1] != str(number):
                    continue
                unlock = item.get('unlocks_at')
                try:
                    if unlock is not None:
                        dt = datetime.datetime.fromisoformat(unlock.replace('Z', '+00:00'))
                        if dt.tzinfo is None or dt.timestamp() > time.time():
                            continue
                    price = nft_decimal(item.get('price'), Decimal('0.000001'), Decimal(1000000))
                except (TypeError, ValueError, AttributeError, OverflowError):
                    continue
                items.append((name, number, slug, price))
            _portals_cache = (rate, items[:8])
            _portals_cache_time = time.monotonic()
            return _portals_cache
        except Exception:
            _portals_retry_after = time.monotonic() + 30
            raise


def portals_quote_page():
    back = [{'text':'⬅️ Gift va NFT','callback_data':'nft'}]
    try:
        markup, reserve, reward = nft_pricing_config()
    except Exception:
        return screen('NFT narxlash sozlamalari tekshiruvda. To‘lov olinmaydi.', [back])
    intro = ('💎 NFT narxi va ustama\n\nTannarx + 0.35 GRAM Telegram yetkazish + '
             + str(reserve) + ' GRAM zaxira + ' + str(markup) + '% ustama.\n'
             'Stars qiymati: ' + str(reward) + ' USD/⭐ (hisoblash uchun sozlama).\n'
             'Bu taxminiy narx, to‘lov yoki sotuv kafolati emas.\n\n')
    key = os.getenv('NFT_PROVIDER_API_KEY', '').strip()
    if not key or len(key)>1000 or not re.fullmatch(r'[!-~]+', key):
        example = nft_quote_stars(Decimal(10), Decimal(1), markup, reserve, reward)
        return screen(intro + 'Portals API hali ulanmagan.\nMisol: 10 GRAM NFT, shartli kurs 1 GRAM = 1 USD → '
                      + str(example) + ' ⭐.\nBu haqiqiy bozor narxi emas. Avtomatik xarid va to‘lov yopiq.', [back])
    try:
        rate, items = _portals_quotes(key)
        uzs,fx_date=usd_uzs_rate()
        rows = []
        for name, number, slug, price in items:
            stars = nft_quote_stars(price, rate, markup, reserve, reward)
            display=uzs_display(usd_sale_quote((price+_NFT_WITHDRAW_FEE+reserve)*rate,markup),uzs) if uzs else str(stars)+' ⭐'
            rows.append([{'text': (name + ' #' + str(number))[:32] + ' · ' + display,
                          'url':'https://t.me/nft/' + slug}])
        text = intro + 'Portals kursi: 1 GRAM = ' + str(rate) + ' USD.\n'
        if uzs: text+='So‘m narxi Markaziy bank kursida ('+fx_date+'), taxminiy.\n'
        text += ('Quyidagi aniq NFTlar bozor listinglari, bot zaxirasi emas. '
                 'Narxlar o‘zgarishi mumkin. To‘lov va avtomatik yetkazish hali yopiq.' if items else
                 'Hozir yetkazishga mos listing topilmadi. To‘lov olinmaydi.')
        return screen(text, rows + [[{'text':'🔄 Narxlarni ko‘rish','callback_data':'portals_quotes'}],back])
    except Exception:
        return screen(intro + 'Portals narxlari yoki API ulanishi tasdiqlanmadi. To‘lov olinmaydi.', 
                      [[{'text':'🔄 Qayta urinish','callback_data':'portals_quotes'}],back])


# Deterministic, offline unit check; no provider calls, invoices or spending.
assert nft_quote_stars(Decimal('10'), Decimal('1'), Decimal('10'), Decimal('0.05'), Decimal('0.013')) == 880


# Unified Fragment-style storefront. The third-party adapter is quote-only.
# No /buy endpoints, payment collection, wallet seed, or transfer are used here.
_fragment_pending = OrderedDict()
_fragment_lock = threading.Lock()
_fragment_api_lock = threading.Lock()
_fragment_last_request = 0.0
_FRAGMENT_ROOT = 'https://starsapi.uz'
_FRAGMENT_REFERENCE_PREMIUM = {3:Decimal('11.99'), 6:Decimal('15.99'), 12:Decimal('28.99')}


def fragment_key():
    key = os.getenv('FRAGMENT_PROVIDER_API_KEY', '').strip()
    return key if 0 < len(key) <= 512 and re.fullmatch(r'[!-~]+', key) else ''


def fragment_price(cost_usd):
    markup = premium.markup_percent()
    if markup is None:
        raise ValueError('Invalid markup')
    reward = nft_decimal(os.getenv('FRAGMENT_NET_USD_PER_STAR','0.013'), Decimal('0.001'), Decimal('0.1'))
    gas = nft_decimal(os.getenv('FRAGMENT_GAS_RESERVE_USD','0.10'), Decimal(0), Decimal(10))
    return int(((cost_usd + gas) * (100 + Decimal(markup)) / 100 / reward).to_integral_value(rounding=ROUND_CEILING))


def fragment_back():
    return [{'text':'⬅️ Fragment Market','callback_data':'fragment'}]


def fragment_menu():
    provider_status='narx so‘rovi mavjud' if fragment_key() else 'API kaliti ulanmagan'
    nft_status='katalog so‘rovi mavjud' if os.getenv('NFT_PROVIDER_API_KEY','').strip() else 'API kaliti ulanmagan'
    title=('✦ FRAGMENT MARKET\n━━━━━━━━━━━━━━━━━━━━\n\n'
           'TELEGRAM DIGITAL ASSETS\n'
           'Stars • Premium • Collectibles • Username\n\n'
           'StarsAPI: '+provider_status+'\nPortals: '+nft_status+'\n\n'
           'Jonli narx va mavjudlik paket tanlanganda tekshiriladi. '
           'Telegram Premium va Gift uchun XTR to‘lov bo‘limi mavjud. '
           'Tashqi provayder yetkazishi tasdiqlanmaguncha pul olinmaydi.')
    rows=[
        [{'text':'🌟  Telegram Stars','callback_data':'fragment_stars'}],
        [{'text':'⭐  Premium obunalari','callback_data':'premium'}],
        [{'text':str(m)+' oy • narx', 'callback_data':f'fragselect:premium:{m}'} for m in (3,6,12)],
        [{'text':'🎁  Gift & Collectibles','callback_data':'gift'}],
        [{'text':'💎  NFT Market','callback_data':'nft'}],
        [{'text':'🏷  Username Market','callback_data':'fragment_names'}],
        [{'text':'📱  +888 raqamlar','callback_data':'fragment_numbers'}],
        [{'text':'📈 NFT Trader','callback_data':'trader'},{'text':'📋 NFT Rent','callback_data':'tonrent'}],
        [{'text':'💰 Earn GRAM','callback_data':'earn'},{'text':'🧮 NFT narxi','callback_data':'portals_quotes'}],
        [{'text':'🎮  Game Donat','callback_data':'pubg_uc'}],
        [{'text':'TGTools • Stars / Premium / NFT','callback_data':'tgt_prices'}],
        [{'text':'💳  To‘lov va Stars','callback_data':'fragment_checkout'}],
        [{'text':'📋 Buyurtmalar','callback_data':'orders'},{'text':'👤 Profil','callback_data':'account'}],
        [{'text':'📣 Boshqa xizmatlar','callback_data':'fragment_other'}],
        [{'text':'⬅️ Asosiy menyu','callback_data':'services'}]]
    return screen(title,rows)

def card_payment_page(uid,owner=None):
    lines=['💳 TO‘LOV USULLARI','━━━━━━━━━━━━━━━━━━━━',
           '01 • Bank kartasi orqali Stars olish\nTelegram ilovasi yoki rasmiy @PremiumBot taqdim etgan to‘lov oynasini oching. Mavjud karta usullari mamlakat va qurilmaga bog‘liq.',
           '02 • Mahsulot uchun to‘lov\nStars balansini to‘ldirgach, botga qayting va mahsulotni tanlang. Raqamli mahsulotlar Telegram Stars (XTR) orqali to‘lanadi.',
           'HUMO / UZCARD qo‘llanishi rasmiy to‘lov oynasida ko‘rsatiladi; bu bot kartadan o‘zi pul yechmaydi. Karta raqami, CVV va SMS kodini bu botga yubormang.']
    rows=[[{'text':'💳  Rasmiy Stars olish','url':'https://t.me/PremiumBot'}],
          [{'text':'🛒  Mahsulot uchun Stars to‘lovi','callback_data':'fragment_checkout'}],
          [{'text':'🌟 Stars paketlari','callback_data':'fragment_stars'},{'text':'🎮 Donat','callback_data':'pubg_uc'}],
          [{'text':'📋 Buyurtmalar','callback_data':'orders'},{'text':'☎️ To‘lov yordami','callback_data':'paysupport'}]]
    if role_for(uid,owner)!='user':
        lines.append('ADMIN: HamyonAPI HUMO/UZCARD kirimlarini kuzatadi. Telegram raqamli mahsulotlari uchun to‘g‘ridan-to‘g‘ri karta to‘lovi yoqilmagan. Provayder depozitlari alohida to‘ldiriladi.')
        rows.append([{'text':'HamyonAPI kabineti','url':'https://hamyon-api.uz/'},{'text':'Depozitlar','callback_data':'provider_deposits'}])
    rows.append([{'text':'⬅️ Asosiy menyu','callback_data':'services'}])
    return screen('\n\n'.join(lines),rows)

def fragment_checkout_page(uid,send):
    # This page routes only to the existing durable Telegram XTR checkout.
    # External Fragment and Portals products are deliberately not invoiced.
    rows=[]
    prices=premium.prices()
    active=premium.enabled() and premium.pilot_allowed(uid)
    text=['💳 Digital Market — Stars to‘lovi','━━━━━━━━━━━━━━━━',
          'Telegram Stars (XTR) • 10% standart ustama (server sozlamasi asosida).',
          '1. Mahsulotni tanlang.\n2. Telegram hisob-fakturasini tasdiqlang.\n3. To‘lov tasdiqlangach, bot yetkazadi yoki xato holatini tekshiradi.',
          'Premium va Gift faqat to‘lovchi akkauntiga.']
    markup=premium.markup_percent()
    text[2]='Telegram Stars (XTR) • Ustama: '+(str(markup)+'%' if markup is not None else 'tekshirilmagan')
    if active:
        try:
            balance=send('getMyStarBalance',{}).get('amount')
        except Exception:
            balance=None
        if type(balance) is int and balance>=0:
            for months,price in sorted(prices.items()):
                if balance>=premium.COSTS[months] or premium.pay_first_allowed():
                    rows.append([{'text':f'⭐ {months} oy • {price:,} Stars','callback_data':f'premium_plan:{months}'}])
            rows.append([{'text':'🎁 Gift katalogi','callback_data':'gpage:0:0'}])
            if premium.pay_first_allowed():
                text.append('Avval to‘lov rejimi. Telegram to‘lovidan so‘ng haqiqiy Stars zaxirasi tekshiriladi. Yetkazish imkonsiz bo‘lsa qaytarish, natija noma’lum bo‘lsa administrator tekshiruvi amalga oshiriladi.')
            elif not any(balance>=cost for cost in premium.COSTS.values()):
                text.append('Premium zaxirasi yetarli emas. Gift uchun mavjudlik to‘lovdan avval tekshiriladi.')
        else:
            text.append('To‘lov zaxirasi tasdiqlanmadi. Hisob-faktura chiqarilmadi.')
    else:
        text.append('Haqiqiy to‘lov ushbu akkaunt uchun faol emas. Bepul buyurtma so‘rovini yuborish mumkin.')
    text.append('Donat: Player ID, narx va YuPay depoziti tasdiqlansa, avval XTR to‘lovi, keyin yetkazish. Mijozning Stars to‘lovi YuPay USD yoki StarsAPI TON hamyonini darhol to‘ldirmaydi.')
    text.append('Fragment orqali boshqa @username uchun Premium, Stars, kolleksion username va Portals NFT avtomatik yetkazilishi ulanmagan. Bu mahsulotlar uchun bot to‘lov olmaydi.')
    try:
        game_ready=game_checkout.enabled(uid) and game_checkout.balance()>0
    except Exception:
        game_ready=False
    text.append('🎮 Donat: '+('zaxira mavjud; aniq paket va ID xarid oldidan tekshiriladi.' if game_ready else 'provayder zaxirasi yetarli emas yoki tasdiqlanmadi; pul olinmaydi.'))
    rows.append([{'text':'🎮 Donat Market','callback_data':'pubg_uc'},{'text':'🌟 Stars','callback_data':'fragment_stars'}])
    rows.insert(0,[{'text':'💳  Karta orqali Stars olish • rasmiy','callback_data':'card_payment'}])
    rows.extend([[{'text':'⭐ Premium / bepul so‘rov','callback_data':'premium'},{'text':'🎁 Gift','callback_data':'gift'}],
                 [{'text':'🏷 Username Market','callback_data':'fragment_names'},{'text':'💎 NFT','callback_data':'nft'}],
                 [{'text':'📋 Buyurtmalarim','callback_data':'orders'},{'text':'💳 To‘lov holati','callback_data':'payment_status'}],
                 [{'text':'⬅️ Fragment Market','callback_data':'fragment'}]])
    return screen('\n\n'.join(text),rows)


def fragment_stars_page():
    return screen('🌟 Telegram Stars • StarsAPI\n━━━━━━━━━━━━━━━━\n'
                  'Miqdorni tanlang va qabul qiluvchi @username yozing. '
                  'Bot provayderdan joriy narxni tekshiradi, so‘mdagi hisobni ko‘rsatadi. '
                  'Bu bepul narx so‘rovi. Bot orqali tashqi yetkazish hali faol emas. O‘zingiz uchun Starsni rasmiy Telegram orqali olishingiz mumkin.',
                  [[{'text':str(n)+' ⭐','callback_data':'fragselect:stars:'+str(n)} for n in (50,100,250)],
                   [{'text':str(n)+' ⭐','callback_data':'fragselect:stars:'+str(n)} for n in (500,1000,2500)],
                   [{'text':'🔢 Boshqa miqdor','callback_data':'fragselect:stars:0'}],
                   [{'text':'🌟 Rasmiy PremiumBot','url':'https://t.me/PremiumBot'},{'text':'YuPay Telegram','callback_data':'tgproducts:0'}],
                   [{'text':'💳 Hamyon va xaridlar','callback_data':'customer_wallet'}],fragment_back()])


def customer_wallet_page(uid):
    # This is an order history, not a stored-value or withdrawable wallet.
    lines=['💳 SHAXSIY HISOB','━━━━━━━━━━━━━━━━',
           'Telegram Stars balansi: Telegram sozlamalaridagi haqiqiy balans.',
           'Alohida so‘m depoziti: ulanmagan.']
    try:
        if not premium.store_configured(): raise ValueError('Ledger unavailable')
        if premium.bridge_configured():
            data=premium.bridge('orders',uid=uid)
            records=data.get('rows')
            if not isinstance(records,list): raise ValueError('Orders unavailable')
        else:
            with premium.ledger() as db:
                records=db.execute('SELECT price,state FROM orders WHERE uid=? ORDER BY created DESC LIMIT 10',(uid,)).fetchall()
        counts={}
        total=0
        for row in records[:10]:
            state=row['state']
            counts[state]=counts.get(state,0)+1
            if state=='fulfilled' and type(row['price']) is int and row['price']>0:
                total+=row['price']
        lines.extend([f'Oxirgi {min(len(records),10)} ta buyurtma:',
                      f'✅ Bajarilgan: {counts.get("fulfilled",0)}',
                      f'↩️ Qaytarilgan: {counts.get("refunded",0)}',
                      f'📋 Bepul so‘rov: {counts.get("requested",0)}',
                      f'Tasdiqlangan bajarilgan buyurtmalar summasi: {total:,} ⭐'])
    except Exception:
        lines.append('Buyurtmalar bazasi hozir tasdiqlanmadi.')
    lines.append('Raqamli mahsulotlar Telegram Stars orqali to‘lanadi. Bank kartasi, CVV yoki SMS kodini botga yubormang.')
    return screen('\n\n'.join(lines),[
        [{'text':'💳 Mahsulot uchun to‘lov','callback_data':'fragment_checkout'},{'text':'💳 HUMO / UZCARD','callback_data':'card_payment'}],
        [{'text':'🌟 Stars olish','callback_data':'fragment_stars'},{'text':'📋 Buyurtmalar','callback_data':'orders'}],
        [{'text':'💎 Tonkeeper','callback_data':'tonwallet'},{'text':'🪙 Tokenlar','callback_data':'tontokens'}],
        [{'text':'🔗 Telegram Business','callback_data':'customer_business'}],
        [{'text':'⬅️ Profil','callback_data':'account'}]])





_names_lock = threading.Lock()
_names_cache = {}
_names_last_attempt = 0.0


def _fragment_names_parse(source, mode, kind='username'):
    # Fail closed: only explicitly priced rows with official username links.
    items = []
    seen = set()
    for row in re.findall(r'<tr\b[^>]*>.*?</tr\s*>',source,re.I|re.S):
        pattern = (r'\bhref\s*=\s*["\x27](?:https://fragment\.com)?/number/(888[0-9]{8})(?:\?[^"\x27]*)?["\x27]' if kind=='number' else
                   r'\bhref\s*=\s*["\x27](?:https://fragment\.com)?/username/([A-Za-z0-9_]{4,32})(?:\?[^"\x27]*)?["\x27]')
        link = re.search(pattern,row,re.I)
        if not link: continue
        username = link[1].lower()
        if username in seen: continue
        plain = ' '.join(html.unescape(re.sub(r'<[^>]+>',' ',row)).split()).lower()
        if re.search(r'\b(?:sold|taken|unavailable|auction ended|not for sale)\b',plain): continue
        if mode=='sale':
            if not re.search(r'\b(?:for sale|on sale|buy now)\b',plain): continue
            if 'on auction' in plain or 'minimum bid' in plain: continue
        else:
            if not (re.search(r'\b(?:on auction|auction ends|minimum bid)\b',plain) or
                    re.search(r'\b\d+\s*[dhms](?:\s+\d+\s*[dhms])*\s+left\b',plain)):
                continue
        value = re.search(r'<(?:div|span)\b[^>]*\bclass\s*=\s*["\x27][^"\x27]*\btm-value\b[^"\x27]*["\x27][^>]*>(.*?)</(?:div|span)\s*>',row,re.I|re.S)
        if not value: continue
        price_text = html.unescape(re.sub(r'<[^>]+>','',value[1])).strip().replace('\u00a0',' ').replace('\u202f',' ')
        if not re.fullmatch(r'(?:\d{1,10}|\d{1,3}(?:[ ,]\d{3}){1,3})(?:\.\d{1,8})?',price_text): continue
        try:
            price=nft_decimal(price_text.replace(',','').replace(' ',''),Decimal('0.000001'),Decimal('1000000000'))
        except ValueError: continue
        items.append((username,price))
        seen.add(username)
    return sorted(items,key=lambda item:item[1])[:30]


def _fragment_names_live(mode='sale',query='',kind='username'):
    global _names_last_attempt
    if kind not in ('username','number') or mode not in ('sale','auction') or (query and not re.fullmatch(r'888[0-9]{8}' if kind=='number' else r'[A-Za-z0-9_]{4,32}',query)):
        raise ValueError('Invalid username catalog filter')
    cache_key=(kind,mode,query.lower())
    with _names_lock:
        now=time.monotonic()
        cached=_names_cache.get(cache_key)
        if cached and now-cached[0]<120:
            return cached[1]
        if now-_names_last_attempt<2:
            raise RuntimeError('Username catalog rate limited')
        _names_last_attempt=now
        args={'filter':mode,'sort':'price'}
        if query: args['query']=query
        root='https://fragment.com/numbers' if kind=='number' else 'https://fragment.com/'
        req=urllib.request.Request(root+'?'+urllib.parse.urlencode(args),headers={
            'Accept':'text/html','User-Agent':'TelegramUsernameCatalog/1.0'},method='GET')
        with urllib.request.build_opener(_PortalsNoRedirect()).open(req,timeout=6) as response:
            raw=response.read(2000001)
        if len(raw)>2000000: raise ValueError('Username catalog too large')
        source=raw.decode('utf-8')
        if not re.search(r'\btm-table\b',source): raise ValueError('Fragment catalog not verified')
        items=_fragment_names_parse(source,mode,kind)
        if query: items=[item for item in items if item[0]==query.lower()]
        if len(_names_cache)>=64: _names_cache.clear()
        _names_cache[cache_key]=(time.monotonic(),items)
        return items


def fragment_numbers_page(mode='sale'):
    if mode not in ('sale','auction'): mode='sale'
    label='Sotuvdagi raqamlar' if mode=='sale' else 'Auksiondagi raqamlar'
    rows=[]
    lines=['📱 Collectible +888','━━━━━━━━━━━━━━━━',label]
    try:
        markup=premium.markup_percent()
        if markup is None: raise ValueError('Markup unavailable')
        items=_fragment_names_live(mode,kind='number')
        fx=gram_uzs_rate() if items else None
        lines.append(f'Ustama: {markup}%')
        for number,price in items[:8]:
            total=_username_quote(price,markup)
            display='+'+number[:3]+' '+number[3:7]+' '+number[7:]
            lines.append(f'{display}\nBozor narxi: {price} GRAM\nUstama bilan: {total} GRAM'+(' ≈ '+uzs_display(total,fx) if fx else ''))
            rows.append([{'text':f'{display} • {total} GRAM','url':'https://fragment.com/number/'+number}])
        if not items: lines.append('Tasdiqlangan listing topilmadi.')
    except Exception:
        lines.append('Rasmiy Fragment listinglari hozir tasdiqlanmadi. Soxta raqam va narx ko‘rsatilmaydi.')
    lines.append('Bu SIM-karta emas; Telegram kolleksion raqami. Xarid va egalik o‘tkazish faqat rasmiy Fragment’da. Bot pul yoki login kodini so‘ramaydi. Ustamali narx hisob-kitob, avtomatik sotuv emas.')
    rows.extend([[{'text':'🏷 Sotuvda','callback_data':'fragment_numbers'},{'text':'🔨 Auksion','callback_data':'fragment_number_auctions'}],
                 [{'text':'🌐 Rasmiy raqamlar bozori','url':'https://fragment.com/numbers?filter='+mode}],
                 fragment_back()])
    return screen('\n\n'.join(lines),rows)


def fragment_wallet_page(uid,owner):
    rows=[[{'text':'🔄 Yangilash','callback_data':'fragment_wallet'}],[{'text':'⬅️ Admin panel','callback_data':'admin'}]]
    if role_for(uid,owner)=='user': return screen('🔒 Kassa balansi faqat tasdiqlangan admin uchun.')
    try:
        key=fragment_key()
        if not key: raise ValueError('API not configured')
        data=fragment_api('/wallet/balance',None,key)
        ton=nft_decimal(data.get('balance_ton'),Decimal(0),Decimal('100000000000'))
        raw=data.get('balance_usdt')
        usdt='tasdiqlanmadi' if raw is None else str(nft_decimal(raw,Decimal(0),Decimal('100000000000')))
        gas=data.get('gas_ok')
        gas_label='Yetarli' if gas is True else ('Yetarli emas' if gas is False else 'Tasdiqlanmadi')
        result=fragment_api('/wallet/calculate',None,key)
        packages=(result.get('premium') or {}).get('packages')
        if not isinstance(packages,list): raise ValueError('Packages unavailable')
        months=sorted(set(p.get('months') for p in packages if isinstance(p,dict) and type(p.get('months')) is int and p['months'] in (3,6,12)))
        return screen(f'💳 StarsAPI kassa\nTON: {ton}\nUSDT: {usdt}\nGaz zaxirasi: {gas_label}\nBalansga sig‘adigan Premium: '+(', '.join(str(m)+' oy' for m in months) or 'yo‘q')+'\n\nFaqat o‘qish. To‘lov va xarid amalga oshirilmaydi.',rows)
    except Exception:
        return screen('Kassa balansini yoki xarid imkoniyatini tasdiqlab bo‘lmadi. Pul olinmadi.',rows)


def _username_quote(price,markup):
    return (price*(1+Decimal(markup)/100)).quantize(Decimal('0.01'),rounding=ROUND_CEILING)


def fragment_names_page(mode='sale',query=''):
    rows=[]
    label='Sotuvdagi username’lar' if mode=='sale' else 'Auksiondagi username’lar'
    try:
        markup=premium.markup_percent()
        items=_fragment_names_live(mode,query)
        fx=gram_uzs_rate() if items else None
        lines=['🏷 '+label,'Fragment • Ustama: '+str(markup)+'%']
        if query: lines.append('Qidiruv: @'+query)
        for username,price in items[:8]:
            total=_username_quote(price,markup)
            lines.append(f'@{username}\n'+('Bozor narxi' if mode=='sale' else 'Auksiondagi ko‘rsatilgan narx')+f': {price} GRAM\nUstama bilan: {total} GRAM'+(' ≈ '+uzs_display(total,fx) if fx else ''))
            rows.append([{'text':f'@{username} · {total} GRAM','callback_data':'namecard:'+mode+':'+username},
                         {'text':'Telegram','url':'https://t.me/'+username}])
        if not items: lines.append('Hozir tasdiqlangan listing topilmadi. Rasmiy sahifadan tekshiring.')
        lines.append('Bu 120 soniyagacha keshdagi narx hisobi. Tarmoq haqi alohida. Auksion yakuniy narxi o‘zgaradi. Bot to‘lov olmaydi; xarid Fragment’da bajariladi.')
    except Exception:
        lines=['🏷 '+label,'Fragment’dan joriy listingni tasdiqlab bo‘lmadi. Soxta nom yoki narx ko‘rsatilmaydi.']
    if query:
        rows.append([{'text':'@'+query+' — Fragment','url':'https://fragment.com/username/'+query},
                     {'text':'Telegram','url':'https://t.me/'+query}])
    rows.extend([[{'text':'🏷 Sotuvdagilar','callback_data':'fragment_names'},{'text':'🔨 Auksion','callback_data':'fragment_auctions'}],
                 [{'text':'🌐 Rasmiy Fragment','url':'https://fragment.com/?filter='+mode}],fragment_back()])
    lines.append('Aniq nomni tekshirish: /fragname @username')
    return screen('\n\n'.join(lines),rows)


def username_card(mode,username):
    back=[[{'text':'⬅️ Username Market','callback_data':'fragment_names'}]]
    if mode not in ('sale','auction') or not re.fullmatch(r'[a-z0-9_]{4,32}',username):
        return screen('Username noto‘g‘ri.',back)
    url='https://fragment.com/username/'+username
    rows=[[{'text':'🌐 Fragment’da xarid / auksion','url':url,'style':'primary'}],
          [{'text':'👤 Telegram profil','url':'https://t.me/'+username}]]
    title='🏷 @'+username+'\n━━━━━━━━━━━━━━━━'
    try:
        items=_fragment_names_live(mode)
        price=next((p for u,p in items if u==username),None)
        if price is None:
            items=_fragment_names_live(mode,username)
            price=next((p for u,p in items if u==username),None)
        if price is None:
            raise ValueError('Listing not confirmed')
        markup=premium.markup_percent()
        total=_username_quote(price,markup)
        title+=f'\nBozor narxi: {price} GRAM\nUstama: {markup}%\nHisoblangan narx: {total} GRAM\n'
        fx=gram_uzs_rate()
        if fx: title+='Taxminan '+uzs_display(total,fx)+'\n'
        contact=premium.support()
        if mode=='sale' and contact:
            draft=f'Assalomu alaykum. Fragment username @{username} uchun xarid so‘rovi. Hisoblangan narx: {total} GRAM. Yakuniy narx va yetkazish shartlarini tasdiqlang.'
            rows.insert(0,[{'text':'🛒 Xarid so‘rovi (bepul)','url':'https://t.me/'+contact[1:]+'?text='+urllib.parse.quote(draft,safe=''),'style':'success'}])
        title+='\nNarx va mavjudlik o‘zgarishi mumkin. Tarmoq haqi alohida.'
    except Exception:
        title+='\nNarx yoki sotuv holati tasdiqlanmadi.'
    title+='\n\nBot hozir pul olmaydi. Fragment havolasi orqali mustaqil xarid qilinadi; bu botning ustamali avtomatik savdosi emas.'
    return screen(title,rows+back)


# Synthetic fixture checks parser and markup, without a network request.
assert _fragment_names_parse('<tr><a href="/username/example_name">@example_name</a><div class="tm-value">1,250</div>For sale</tr>','sale') == [('example_name',Decimal('1250'))]
assert not _fragment_names_parse('<tr><a href="/username/example_name">@example_name</a><div class="tm-value">100</div>Sold</tr>','sale')
assert _username_quote(Decimal('10'),10)==Decimal('11.00')
assert _fragment_names_parse('<tr><a href="/number/88812345678">+888 1234 5678</a><div class="tm-value">100</div>For sale</tr>','sale','number') == [('88812345678',Decimal('100'))]


def fragment_other_page():
    return screen('📣 Fragment boshqa xizmatlari\n\nTelegram Ads va boshqa rasmiy Fragment xizmatlari. '
                  'Bu bot orqali ularning avtomatik xaridi yoki to‘lovi ochilmagan.',
                  [[{'text':'Rasmiy Fragment','url':'https://fragment.com'}],
                   [{'text':'Telegram Ads','url':'https://ads.telegram.org'}],fragment_back()])


def fragment_api(path, payload, key):
    global _fragment_last_request
    # Explicitly restrict the adapter to non-spending methods.
    if path not in ('/premium/pricing','/stars/pricing','/wallet/balance','/wallet/calculate') and not path.startswith('/searchUser?username='):
        raise ValueError('Disallowed provider method')
    with _fragment_api_lock:
        if time.monotonic()-_fragment_last_request < 0.55:
            time.sleep(max(0,0.55-(time.monotonic()-_fragment_last_request)))
        _fragment_last_request=time.monotonic()
        req=urllib.request.Request(_FRAGMENT_ROOT+path,
            data=json.dumps(payload).encode() if payload is not None else b'',
            headers={'X-API-Key':key,'Content-Type':'application/json','Accept':'application/json'},
            method='POST')
        with urllib.request.build_opener(_PortalsNoRedirect()).open(req,timeout=5) as resp:
            data=resp.read(256001)
    if len(data)>256000:
        raise ValueError('Provider response too large')
    data=json.loads(data)
    if not isinstance(data,dict) or data.get('ok') is not True or not isinstance(data.get('result'),dict):
        raise ValueError('Provider result not confirmed')
    return data['result']


def fragment_valid_username(value):
    return value.lstrip('@') if isinstance(value,str) and re.fullmatch(r'@?[A-Za-z][A-Za-z0-9_]{2,31}',value) else None


def fragment_quote_page(product, amount, recipient):
    username=fragment_valid_username(recipient)
    valid=type(amount) is int and ((product=='premium' and amount in (3,6,12)) or (product=='stars' and 50<=amount<=100000))
    if not username or not valid:
        return screen('Username yoki miqdor noto‘g‘ri.\n/fragpremium 3 @username\n/fragstars 100 @username\nStars: 50–100 000.',[fragment_back()])
    title=f'{"⭐ Premium — "+str(amount)+" oy" if product=="premium" else "🌟 "+str(amount)+" Stars"}\nQabul qiluvchi: @{username}\n'
    key=fragment_key()
    if not key:
        return screen(title+'\nAPI kaliti ulanmagan. Joriy narx tasdiqlanmadi; pul olinmaydi.',[fragment_back()])
    try:
        person=fragment_api('/searchUser?username='+urllib.parse.quote(username,safe=''),None,key)
        actual=person.get('username')
        if not isinstance(actual,str) or actual.lstrip('@').lower()!=username.lower():
            raise ValueError('Recipient not confirmed')
        if product=='premium' and person.get('is_premium') is not False:
            return screen(title+'\nQabul qiluvchida Premium mavjud yoki holati tasdiqlanmadi. To‘lov olinmaydi.',[fragment_back()])
        field='months' if product=='premium' else 'amount'
        result=fragment_api('/'+product+'/pricing',{field:amount},key)
        if type(result.get(field)) is not int or result[field]!=amount or not isinstance(result.get('total'),dict):
            raise ValueError('Quote product mismatch')
        total=nft_decimal(result['total'].get('usd'),Decimal('0.000001'),Decimal(1000000))
        markup=premium.markup_percent()
        if markup is None: raise ValueError('Markup unavailable')
        gas=nft_decimal(os.getenv('FRAGMENT_GAS_RESERVE_USD','0.10'),Decimal(0),Decimal(10))
        fx,fx_date=usd_uzs_rate()
        uzs=uzs_display(usd_sale_quote(total+gas,markup),fx)
        quote=fragment_price(total)
        # Do not expose a private provider's deposit balance to customers.
        rows=[]
        if product=='premium':
            rows.append([{'text':'⭐ Telegram Premium to‘lovi (o‘zimga)','callback_data':'fragment_checkout'}])
        else:
            rows.append([{'text':'🌟 Rasmiy Stars olish','url':'https://t.me/PremiumBot'}])
            rows.append([{'text':'⬅️ Stars paketlari','callback_data':'fragment_stars'}])
        return screen(title+f'\nProvayder tannarxi: {total} USD (gazsiz)\n'
                      f'Ustama: {markup}%\nHisoblangan sotuv narxi: {uzs} (taxminiy) / {quote:,} ⭐\n'
                      '\nUsername va narx tekshirildi. Kurs va gaz xarajati o‘zgarishi mumkin. '
                      'Bu narx so‘rovi. Tashqi provayder orqali haqiqiy to‘lov va yetkazish hali ochilmagan.',rows+[fragment_back()])
    except Exception:
        return screen(title+'\nProvayder narxi yoki username tasdiqlanmadi. To‘lov olinmaydi.',[fragment_back()])


def fragment_prompt(chat_id,uid,product,amount,send):
    if not (type(amount) is int and ((product=='premium' and amount in (3,6,12)) or (product=='stars' and (amount==0 or 50<=amount<=100000)))):
        return
    prompt=('Miqdor va username yozing: 100 @username' if amount==0 else
            f'{"Premium "+str(amount)+" oy" if product=="premium" else str(amount)+" Stars"} — qabul qiluvchi @username’ini yozing.')
    prompt+='\nOchiq username provayder orqali tekshirilishi mumkin. Bu bepul narx so‘rovi; pul olinmaydi.'
    message=send('sendMessage',{'chat_id':chat_id,'text':prompt,'reply_markup':{'force_reply':True,'selective':True,'input_field_placeholder':'@username'}})
    mid=message.get('message_id') if isinstance(message,dict) else None
    if type(mid) is int:
        with _fragment_lock:
            _fragment_pending[uid]=(time.monotonic()+300,product,amount,mid)
            _fragment_pending.move_to_end(uid)
            while len(_fragment_pending)>512: _fragment_pending.popitem(last=False)


def fragment_reply(uid,msg):
    with _fragment_lock:
        pending=_fragment_pending.get(uid)
        if not pending:
            return None
        expiry,product,amount,mid=pending
        if expiry<time.monotonic():
            _fragment_pending.pop(uid,None)
            return None
        if (msg.get('reply_to_message') or {}).get('message_id')!=mid:
            return None
        _fragment_pending.pop(uid,None)
    parts=msg['text'].strip().split()
    if amount==0 and len(parts)==2 and re.fullmatch(r'[0-9]{1,6}',parts[0]):
        amount=int(parts[0])
        recipient=parts[1]
    elif amount and len(parts)==1:
        recipient=parts[0]
    else:
        recipient=''
    return fragment_quote_page(product,amount,recipient)


def fragment_command(command,text):
    parts=text.strip().split()
    if command=='/fragname':
        username=fragment_valid_username(parts[1]) if len(parts)==2 else None
        if not username:
            return fragment_names_page()
        return username_card('sale',username.lower())
    if len(parts)!=3 or not re.fullmatch(r'[0-9]{1,6}',parts[1]):
        return screen('Misol: /fragpremium 3 @username\nUsername narx so‘rovi uchun provayderga uzatilishi mumkin. To‘lov olinmaydi.',[fragment_back()])
    return fragment_quote_page('premium' if command=='/fragpremium' else 'stars',int(parts[1]),parts[2])


assert fragment_valid_username('@example_user') == 'example_user'
assert fragment_valid_username('https://bad.example') is None


def nft_page():
    return screen('🎁 Gift va NFT market\n\nTelegramdagi barcha mavjud Giftlar Stars narxida. NFTga yangilanadigan Giftlar alohida. Noyob tayyor NFTlar TON bozoridan olinadi; ularning narxi TONda, xarid rasmiy sahifada tekshiriladi.',
        [[{'text':'🎁 Barcha Stars Giftlar','callback_data':'gpage:0:0'}],
         [{'text':'⭐ Resale — Starsdagi NFTlar','callback_data':'resale:0'}],
         [{'text':'💎 NFTga yangilanadigan Giftlar','callback_data':'gpage:1:0'}],
         [{'text':'💎 Sotuvdagi TON NFTlar','callback_data':'tonmarket'},{'text':'📋 NFT Rent','callback_data':'tonrent'}],
         [{'text':'🧮 NFT narxi va ustama','callback_data':'portals_quotes'}],
         [{'text':'TGTools NFT kolleksiyalari','callback_data':'tgt_nft'}],
         [{'text':'📈 NFT Trader','callback_data':'trader'},{'text':'💰 Earn GRAM','callback_data':'earn'}],
         [{'text':'💳 To‘lov holati','callback_data':'payment_status'}],
         [{'text':'⬅️ Asosiy menyu','callback_data':'services'}]])

def send_gift_card(chat_id,send,upgrade=False,page=0,previous=None):
    """A live visual catalog, with Telegram's own sticker and a priced buy button."""
    back_to={'text':'⬅️ NFT va Gift menyusi','callback_data':'nft'}
    try:
        items=list(premium.gift_catalog(send,upgrade).items())
        if not items:
            text=('💎 Hozir NFTga yangilanadigan Gift sotuvda yo‘q.\nYangi sovg‘alar chiqsa, katalog avtomatik yangilanadi.'
                  if upgrade else '🎁 Hozir sotuvda Gift mavjud emas.')
            rows=[[{'text':'🔄 Yangilash','callback_data':f'gpage:{int(upgrade)}:0'}]]
            if upgrade:
                rows.append([{'text':'🎁 Oddiy Giftlarni ko‘rish','callback_data':'gift'}])
            rows.append([back_to])
            send('sendMessage',{'chat_id':chat_id,'text':text,'reply_markup':{'inline_keyboard':rows}})
            return
        page=max(0,min(page,len(items)-1))
        gid,(cost,label,item)=items[page]
        price=premium.sale_price(cost)
        title='NFTga yangilanadigan Gift' if upgrade else 'Telegram Gift'
        rows=[[{'text':f'{label} {title} • {price} ⭐','callback_data':f'gplan:{int(upgrade)}:{gid}'}],
              [{'text':f'🛒 Sotib olish — {price} ⭐','callback_data':f'gplan:{int(upgrade)}:{gid}'}]]
        nav=[]
        if page>0: nav.append({'text':'◀️','callback_data':f'gpage:{int(upgrade)}:{page-1}'})
        nav.append({'text':f'{page+1} / {len(items)}','callback_data':'noop'})
        if page+1<len(items): nav.append({'text':'▶️','callback_data':f'gpage:{int(upgrade)}:{page+1}'})
        rows.extend([nav,[{'text':'🔄 Narx va mavjudlikni yangilash','callback_data':f'gpage:{int(upgrade)}:{page}'}],[back_to]])
        markup={'inline_keyboard':rows}
        file_id=item.get('sticker',{}).get('file_id')
        if isinstance(file_id,str) and file_id:
            try:
                send('sendSticker',{'chat_id':chat_id,'sticker':file_id,'reply_markup':markup,'disable_notification':True})
            except TelegramError:
                send('sendMessage',{'chat_id':chat_id,'text':f'{label} {title}\nNarx: {price} ⭐\nRasmni yuklab bo‘lmadi.','reply_markup':markup})
        else:
            send('sendMessage',{'chat_id':chat_id,'text':f'{label} {title}\nNarx: {price} ⭐','reply_markup':markup})
        if previous and previous.get('sticker') and previous.get('message_id'):
            try:
                send('editMessageReplyMarkup',{'chat_id':chat_id,'message_id':previous['message_id'],'reply_markup':{'inline_keyboard':[]}})
            except TelegramError:
                pass
    except Exception:
        send('sendMessage',{'chat_id':chat_id,'text':'Katalogni olish imkoni bo‘lmadi. To‘lov olinmadi.',
             'reply_markup':{'inline_keyboard':[[{'text':'🔄 Qayta urinish','callback_data':f'gpage:{int(upgrade)}:0'}],[back_to]]}})

def public_collectibles(user_id,send):
    rows=[]
    try:
        data=send('getUserGifts',{'user_id':user_id,'exclude_unlimited':True,
                  'exclude_limited_upgradable':True,'exclude_limited_non_upgradable':True,'limit':30})
        unique=[x.get('gift',{}) for x in data.get('gifts',[]) if x.get('type')=='unique']
        text=['💎 Profilingizdagi ochiq kolleksion sovg‘alar']
        for gift in unique[:15]:
            name=gift.get('name','')
            label=str(gift.get('base_name') or name or 'Sovg‘a')[:60]
            number=gift.get('number','')
            text.append(f'{label} #{number}')
            if re.fullmatch(r'[A-Za-z0-9-]{1,100}',name):
                rows.append([{'text':f'💎 {label} #{number}'[:64],'url':'https://t.me/nft/'+name}])
        if not unique: text.append('Ochiq kolleksion sovg‘alar topilmadi.')
        if data.get('next_offset') or len(unique)>15: text.append('Ro‘yxatning birinchi qismi ko‘rsatilgan.')
        text.append('Faqat ochiq profil ma’lumotlari. Business ulanmaydi va sovg‘alar o‘tkazilmaydi.')
    except Exception:
        text=['💎 Ochiq kolleksion sovg‘alarni olish imkoni bo‘lmadi. Telegram profilingizdagi Gift bo‘limidan tekshiring.']
    rows.append([{'text':'⬅️ NFT','callback_data':'nft'}])
    return screen('\n\n'.join(text),rows)

_portals_private_cache = {}

def _portals_private_read(path, key):
    if path not in ('/users/wallets/', '/nfts/search?is_owned=true&limit=20'):
        raise ValueError('Read-only route not allowed')
    with _portals_lock:
        now = time.monotonic()
        cached = _portals_private_cache.get(path)
        if cached and now - cached[0] < 30:
            return cached[1]
        data = _portals_get(path,key)
        _portals_private_cache[path] = (time.monotonic(),data)
        return data


def trader_menu(uid,owner):
    rows = [[{'text':'📊 Jonli NFT narxlari','callback_data':'trader_market'}],
            [{'text':'🧮 Stars sotuv narxi','callback_data':'portals_quotes'}],
            [{'text':'💰 Earn / Staking','callback_data':'earn'}],
            [{'text':'🛍 Portals rasmiy bozori','url':'https://t.me/portals'}]]
    if role_for(uid,owner) != 'user':
        rows.insert(0,[{'text':'💳 Portals balans','callback_data':'trader_wallet'},
                       {'text':'💎 Mening Portals NFTlarim','callback_data':'trader_inventory'}])
    rows.append([{'text':'⬅️ Asosiy menyu','callback_data':'services'}])
    return screen('📈 NFT Trader\n━━━━━━━━━━━━━━\nJonli bozor va hisoblangan sotuv narxlari. Savdo valyutasi: GRAM.\n\n'
                  'Avtomatik xarid, sotuv, pul yechish va NFT o‘tkazish faol emas. Foyda kafolatlanmaydi. '
                  'Portals shaxsiy balansi va inventari faqat tasdiqlangan adminlarga ko‘rinadi.',rows)


def trader_market():
    rows = [[{'text':'🔄 Yangilash','callback_data':'trader_market'}],
            [{'text':'⬅️ NFT Trader','callback_data':'trader'}]]
    key = os.getenv('NFT_PROVIDER_API_KEY','').strip()
    if not key:
        return screen('Portals API ulanmagan.',rows)
    try:
        rate,items = _portals_quotes(key)
        lines = ['📊 Portals — jonli NFT bozori',f'1 GRAM = {rate} USD']
        for name,number,slug,price in items:
            lines.append(f'{name} #{number}: {price} GRAM')
        if not items: lines.append('Mos listing topilmadi.')
        lines.append('Birinchi 8 ta mos listing, 60 soniyagacha kesh. Narx o‘zgarishi mumkin. Xarid qilinmaydi.')
        return screen('\n\n'.join(lines),rows)
    except Exception as error:
        return screen('Portals bozorini o‘qib bo‘lmadi. '+portals_error_detail(error)+' Pul olinmaydi.',rows)


def trader_private(name,uid,owner):
    back = [[{'text':'⬅️ NFT Trader','callback_data':'trader'}]]
    if role_for(uid,owner)=='user':
        return screen('🔒 Portals shaxsiy hisobi faqat tasdiqlangan adminlar uchun.',back)
    key = os.getenv('NFT_PROVIDER_API_KEY','').strip()
    if not key: return screen('Portals API ulanmagan.',back)
    try:
        if name=='trader_wallet':
            data = _portals_private_read('/users/wallets/',key)
            balance = nft_decimal(data.get('balance'),Decimal(0),Decimal('100000000000'))
            frozen = nft_decimal(data.get('frozen_funds'),Decimal(0),Decimal('100000000000'))
            return screen(f'💰 Portals hamyoni\n\nMavjud: {balance} GRAM\nBand qilingan: {frozen} GRAM\n\n'
                          'Bu API kaliti egasining Portals balansi; bot Stars balansidan alohida. Faqat ko‘rish.',
                          [[{'text':'🔄 Yangilash','callback_data':'trader_wallet'}]]+back)
        data = _portals_private_read('/nfts/search?is_owned=true&limit=20',key)
        items = data.get('results')
        if not isinstance(items,list): raise ValueError('Inventory invalid')
        lines = ['💎 Portals shaxsiy inventari']
        for item in items[:20]:
            if not isinstance(item,dict) or item.get('is_owned') is not True: continue
            label = str(item.get('name') or 'NFT')[:80]
            number = item.get('external_collection_number')
            if type(number) is not int or number<=0: continue
            status = {'listed':'sotuvda','unlisted':'sotuvda emas'}.get(item.get('status'),'boshqa holat')
            lines.append(f'{label} #{number} — {status}')
        if len(lines)==1: lines.append('Birinchi sahifada NFT topilmadi.')
        lines.append('Birinchi 20 ta NFT. Bu faqat ko‘rish rejimi.')
        return screen('\n\n'.join(lines),[[{'text':'🔄 Yangilash','callback_data':'trader_inventory'}]]+back)
    except Exception:
        return screen('Portals hisobi ma’lumotlarini tekshirib bo‘lmadi. Balans yoki inventar noma’lum.',back)


def earn_page():
    return screen('💰 Earn GRAM / Staking\n━━━━━━━━━━━━━━\n'
                  'GRAM Staking — Portals balansidagi GRAM uchun mukofot.\n'
                  'Gift Staking — mos NFTlar uchun GRAM mukofoti.\n\n'
                  'Minimal balans yoki NFT qiymati va faol staking talab qilinadi. Stavka o‘zgaradi; daromad kafolatlanmaydi.\n'
                  'Ochiq Partners API hujjatlarida stakingni faollashtirish yoki mukofotni olish metodi ko‘rsatilmagan. '
                  'Shu sababli staking holati, faollashtirish va claim rasmiy ilovada bajariladi.',
                  [[{'text':'💰 Portals Earn / Staking','url':'https://t.me/portals'}],
                   [{'text':'📘 GRAM Staking','url':'https://docs.portals.tg/staking/gram-staking'},
                    {'text':'📘 Gift Staking','url':'https://docs.portals.tg/staking/gifts-staking'}],
                   [{'text':'📈 NFT Trader','callback_data':'trader'}],
                   [{'text':'⬅️ Asosiy menyu','callback_data':'services'}]])


# YuPay Merchant API: authenticated read-only catalog and balance.
# Real order creation intentionally disabled until fulfillment/receipt integration passes.
_UC_ROOT='https://www.midasbuy.com/midasbuy/uz/buy/pubgm'
_YUPAY_ROOT='https://api.yupay.uz/merchant/v1'
_yupay_lock=threading.Lock()
_yupay_cache={}


def yupay_key():
    key=os.getenv('YUPAY_API_KEY','').strip()
    return key if re.fullmatch(r'ypk_[A-Za-z0-9_-]{8,500}',key) else ''


def yupay_get(path,key):
    if path not in ('/me','/catalog') or not key:
        raise ValueError('Read-only YuPay route required')
    with _yupay_lock:
        old=_yupay_cache.get(path)
        if old and time.monotonic()-old[0] < 60:
            return old[1]
        req=urllib.request.Request(_YUPAY_ROOT+path,headers={
            'Authorization':'Bearer '+key,'Accept':'application/json',
            'User-Agent':'DigitalMarketReadOnly/1.0'},method='GET')
        with urllib.request.build_opener(_PortalsNoRedirect()).open(req,timeout=8) as response:
            raw=response.read(16000001)
        if len(raw)>16000000: raise ValueError('YUPAY_TOO_LARGE')
        try:
            data=json.loads(raw)
        except (ValueError,UnicodeError):
            raise ValueError('YUPAY_INVALID_JSON') from None
        if not isinstance(data,dict): raise ValueError('YUPAY_INVALID_OBJECT')
        if path=='/catalog' and not isinstance(data.get('brands'),list):
            for wrapper in ('data','result'):
                nested=data.get(wrapper)
                if isinstance(nested,dict) and isinstance(nested.get('brands'),list):
                    data=nested
                    break
            else:
                raise ValueError('YUPAY_BRANDS_MISSING')
        _yupay_cache[path]=(time.monotonic(),data)
        return data


def yupay_catalog(data):
    import hashlib
    brands=data.get('brands')
    # Some API gateways wrap their response; accept only a recognizable catalog.
    if not isinstance(brands,list):
        for wrapper in ('data','result'):
            nested=data.get(wrapper)
            if isinstance(nested,dict) and isinstance(nested.get('brands'),list):
                brands=nested['brands']
                break
    if not isinstance(brands,list):
        raise ValueError('Catalog brands missing')
    catalog={}
    seen=set()
    for brand in brands:
        if not isinstance(brand,dict): continue
        slug=brand.get('slug')
        label=brand.get('name')
        if not isinstance(slug,str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}',slug): continue
        if not isinstance(label,str) or not label.strip(): label=slug
        # Include Telegram products in the live catalog; only quote, no order creation.
        products=brand.get('products')
        if not isinstance(products,list): continue
        items=[]
        for product in products:
            if not isinstance(product,dict) or not isinstance(product.get('skus'),list): continue
            for sku in product['skus']:
                if not isinstance(sku,dict) or sku.get('stock')==0: continue
                sid=sku.get('sku_id')
                if not isinstance(sid,str) or not re.fullmatch(r'[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}',sid) or sid in seen: continue
                kind=sku.get('kind')
                name=sku.get('name') or product.get('name')
                if not isinstance(name,str) or not name.strip(): continue
                try:
                    if kind=='fixed':
                        cost=nft_decimal(sku.get('price_usd'),Decimal('0.000001'),Decimal(1000000))
                        detail=''
                    elif kind=='unit':
                        cost=nft_decimal(sku.get('unit_price_usd'),Decimal('0.000001'),Decimal(1000000))
                        qty=sku.get('min_qty')
                        if type(qty) is not int or not 1<=qty<=1000000: continue
                        cost*=qty
                        detail=f'Minimal miqdor: {qty}; yakuniy narx miqdorga bog‘liq.'
                    elif kind=='amount':
                        cost=nft_decimal(sku.get('min_amount_usd'),Decimal('0.000001'),Decimal(1000000))
                        detail='Minimal summa; yakuniy narx tanlangan summaga bog‘liq.'
                    else: continue
                except ValueError: continue
                if cost>1000000: continue
                seen.add(sid)
                items.append((sid,' '.join(name.split())[:100],cost,kind,detail))
        if items:
            token=hashlib.sha256(slug.encode()).hexdigest()[:16]
            catalog[token]=(' '.join(label.split())[:80],slug,sorted(items,key=lambda item:item[2]))
    return catalog


# Explicit game allowlist: the provider category is delivery type, not genre.
# Prefixes admit regional variants of the same title, not arbitrary retailers.
_GAME_PREFIXES=('pubg-mobile','pubg','mobile-legends','mlbb','free-fire','garena-free-fire',
                'roblox','standoff-2','brawl-stars','clash-of-clans','clash-royale',
                'call-of-duty-mobile','cod-mobile','genshin-impact','honkai-star-rail',
                'valorant','league-of-legends','wild-rift','fortnite','efootball',
                'fc-mobile','fifa-mobile','arena-of-valor','honor-of-kings',
                'blood-strike','delta-force','wuthering-waves','zenless-zone-zero',
                'identity-v','afk-journey','diablo-immortal','pokemon-go',
                'world-of-tanks','war-thunder','minecraft','hay-day','8-ball-pool',
                'lords-mobile','rise-of-kingdoms','state-of-survival','whiteout-survival',
                'lifeafter','undawn','asphalt','farlight-84','among-us','tft','teamfight-tactics')
def game_brand(slug):
    return isinstance(slug,str) and any(slug==prefix or slug.startswith(prefix+'-') for prefix in _GAME_PREFIXES)


def game_catalog(data):
    return {token:entry for token,entry in yupay_catalog(data).items() if game_brand(entry[1])}


def game_rank(entry):
    label,slug,_=entry[1]
    priorities=('pubg-mobile','pubg','mobile-legends','mlbb','free-fire','garena-free-fire')
    rank=next((i for i,x in enumerate(priorities) if slug==x or slug.startswith(x+'-')),len(priorities))
    return (rank,label.casefold(),slug)


def yupay_player_check(slug,player_id,server_id=None):
    # Documented validation method only. Never creates a paid order.
    if not game_brand(slug) or not re.fullmatch(r'[a-z0-9][a-z0-9-]{1,63}',slug):
        raise ValueError('Game not allowed')
    if not isinstance(player_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',player_id):
        raise ValueError('Player ID invalid')
    if server_id is not None and (not isinstance(server_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',server_id)):
        raise ValueError('Server ID invalid')
    key=yupay_key()
    if not key: raise ValueError('YuPay unavailable')
    payload={'brand':slug,'player_id':player_id}
    if server_id is not None: payload['server_id']=server_id
    req=urllib.request.Request(_YUPAY_ROOT+'/validate/player',data=json.dumps(payload).encode(),
        headers={'Authorization':'Bearer '+key,'Accept':'application/json','Content-Type':'application/json','User-Agent':'DigitalMarketReadOnly/1.0'},
        method='POST')
    with urllib.request.build_opener(_PortalsNoRedirect()).open(req,timeout=8) as response:
        raw=response.read(65537)
    if len(raw)>65536: raise ValueError('Response too large')
    data=json.loads(raw)
    if not isinstance(data,dict) or data.get('status') not in ('valid','invalid','error','unsupported'):
        raise ValueError('Invalid player-check response')
    return data


_game_check_lock=threading.Lock()
_game_check_pending={}
_game_check_last={}

def game_check_prompt(chat_id,uid,token,send):
    try:
        label,slug,_=game_catalog(yupay_get('/catalog',yupay_key()))[token]
    except Exception:
        send('sendMessage',{'chat_id':chat_id,'text':'O‘yin katalogda tasdiqlanmadi.'})
        return
    info='Player ID yozing. Server kerak bo‘lsa, bo‘sh joy bilan Server ID ham yozing.'
    message=send('sendMessage',{'chat_id':chat_id,'text':label+' — '+info+
        '\nID YuPay orqali tekshiriladi. Bu bepul so‘rov, xarid emas. Login paroli yubormang.',
        'reply_markup':{'force_reply':True,'selective':True,'input_field_placeholder':'Player ID [Server ID]'}})
    mid=message.get('message_id') if isinstance(message,dict) else None
    if type(mid) is int:
        with _game_check_lock:
            if len(_game_check_pending)>=512: _game_check_pending.clear()
            _game_check_pending[uid]=(time.monotonic()+300,mid,slug,label,token)


def game_check_reply(uid,msg):
    with _game_check_lock:
        pending=_game_check_pending.get(uid)
        if not pending: return None
        expiry,mid,slug,label,token=pending
        if expiry<time.monotonic():
            _game_check_pending.pop(uid,None)
            return None
        if (msg.get('reply_to_message') or {}).get('message_id')!=mid: return None
        _game_check_pending.pop(uid,None)
        now=time.monotonic()
        if now-_game_check_last.get(uid,-100)<5:
            return screen('ID tekshiruvini juda tez takrorlamang.',[[{'text':'⬅️ O‘yin','callback_data':'donatbrand:'+token+':0'}]])
        if len(_game_check_last)>=1024: _game_check_last.clear()
        _game_check_last[uid]=now
    back=[[{'text':'⬅️ O‘yin paketlari','callback_data':'donatbrand:'+token+':0'}]]
    parts=msg['text'].strip().split()
    if len(parts) not in (1,2) or any(not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',part) for part in parts):
        return screen('Player ID yoki Server ID noto‘g‘ri.',back)
    try:
        data=yupay_player_check(slug,parts[0],parts[1] if len(parts)==2 else None)
        status=data['status']
        if status=='valid':
            name=data.get('name')
            text='✅ O‘yinchi ID tasdiqlandi.'
            if isinstance(name,str) and name.strip(): text+='\nNickname: '+' '.join(name.split())[:100]
        elif status=='invalid': text='❌ ID yoki o‘yin hududi mos emas. ID va serverni tekshiring.'
        elif status=='unsupported': text='Ushbu o‘yin uchun avtomatik ID tekshiruvi mavjud emas.'
        else: text='Provayder IDni tekshira olmadi.'
    except Exception:
        text='ID tekshiruvi vaqtincha ishlamadi.'
    return screen(label+'\n'+text+'\nTo‘lov olinmadi.',back)


def yupay_pubg_items(data):
    return [(sid,name,cost) for _,slug,items in yupay_catalog(data).values() if slug=='pubg-mobile' for sid,name,cost,kind,_ in items if kind=='fixed']


def donat_page(brand_token=None,page=0,sid=None,telegram_only=False,uid=None):
    back=[[{'text':'⬅️ Asosiy menyu','callback_data':'services'}]]
    title=['🌟 TELEGRAM MAHSULOTLARI' if telegram_only else '🎮 GAME DONAT','━━━━━━━━━━━━━━━━']
    rows=[]
    key=yupay_key()
    if not key:
        title.append('YuPay API kaliti ulanmagan.')
    else:
        try:
            raw_catalog=yupay_get('/catalog',key)
            catalog=({token:entry for token,entry in yupay_catalog(raw_catalog).items() if entry[1].startswith('telegram')} if telegram_only else game_catalog(raw_catalog))
            offers={} if telegram_only else game_checkout.eligible(raw_catalog)
            brand_prefix='tgbrand' if telegram_only else 'donatbrand'
            sku_prefix='tgsku' if telegram_only else 'ucsku'
            markup=premium.markup_percent()
            if markup is None: raise ValueError('Markup unavailable')
            fx,fx_date=usd_uzs_rate()
            title.append(f'YuPay jonli katalogi • Ustama: {markup}%')
            if fx: title.append('So‘m hisob-kitobi: Markaziy bank kursi, '+fx_date+'.')
            if sid:
                match=next(((label,slug,token,item) for token,(label,slug,items) in catalog.items() for item in items if item[0]==sid),None)
                if match is None:
                    title.append('Mahsulot endi katalogda tasdiqlanmadi.')
                else:
                    label,slug,token,(_,name,cost,kind,detail)=match
                    candidate=offers.get(sid)
                    quote=candidate['price'] if candidate else fragment_price(cost)
                    title.extend([label+' — '+name,f'Ulgurji hisob: {cost} USD',f'Hisoblangan narx: {quote} ⭐'+(' dan' if kind!='fixed' else '')])
                    if not candidate:
                        title.append('So‘m bo‘yicha taxminiy narx: '+uzs_display(usd_sale_quote(cost,markup),fx))
                    if detail: title.append(detail)
                    contact=premium.support()
                    if contact:
                        draft=f'Assalomu alaykum. {label} — {name} uchun bepul donat so‘rovi. Yakuniy narx va yetkazish imkoniyatini tasdiqlang.'
                        rows.append([{'text':'📋 Bepul xarid so‘rovi','url':'https://t.me/'+contact[1:]+'?text='+urllib.parse.quote(draft,safe='')}])
                    if not telegram_only:
                        rows.append([{'text':'🔍 Player ID tekshirish','callback_data':'gamecheck:'+token}])
                        if candidate:
                            if uid is None or not game_checkout.enabled(uid):
                                title.append('Avtomatik savdo bu hisob uchun hali faol emas. Pul olinmaydi.')
                            else:
                                try:
                                    funded=game_checkout.balance()>=game_checkout.reserve_cost(game_checkout.money(candidate['expected_usd']))
                                except Exception:
                                    funded=False
                                if funded:
                                    rows.append([{'text':'🛒 Stars orqali xarid','callback_data':'gamebuy:'+sid}])
                                else:
                                    title.append('Provayder zaxirasi yetarli emas yoki tasdiqlanmadi. Pul olinmaydi.')
                        else:
                            title.append('Bu paket uchun avtomatik yetkazish mavjud emas. Pul olinmaydi.')
                    rows.append([{'text':'⬅️ Paketlar','callback_data':brand_prefix+':'+token+':0'}])
            elif brand_token:
                brand=catalog.get(brand_token)
                if brand is None: title.append('O‘yin endi katalogda tasdiqlanmadi.')
                else:
                    label,slug,items=brand
                    pages=max(1,(len(items)+7)//8)
                    page=max(0,min(page,pages-1))
                    title.append(f'{label} • {len(items)} paket')
                    if not telegram_only: rows.append([{'text':'🔍 Player ID tekshirish','callback_data':'gamecheck:'+brand_token}])
                    for item_id,name,cost,kind,detail in items[page*8:page*8+8]:
                        candidate=offers.get(item_id)
                        quote=candidate['price'] if candidate else fragment_price(cost)
                        display=str(quote)+' ⭐' if candidate or not fx else uzs_display(usd_sale_quote(cost,markup),fx)
                        rows.append([{'text':f'{name[:30]} • {display}'+(' dan' if kind!='fixed' else ''),'callback_data':sku_prefix+':'+item_id}])
                    nav=[]
                    if page: nav.append({'text':'◀️','callback_data':f'{brand_prefix}:{brand_token}:{page-1}'})
                    nav.append({'text':f'{page+1}/{pages}','callback_data':'noop'})
                    if page+1<pages: nav.append({'text':'▶️','callback_data':f'{brand_prefix}:{brand_token}:{page+1}'})
                    rows.append(nav)
            else:
                games=sorted(catalog.items(),key=(lambda entry:entry[1][0].casefold()) if telegram_only else game_rank)
                pages=max(1,(len(games)+7)//8)
                page=max(0,min(page,pages-1))
                title.append(f'Mavjud {"Telegram xizmatlari" if telegram_only else "o‘yin brendlari"}: {len(games)}. Tanlang.')
                for token,(label,slug,items) in games[page*8:page*8+8]:
                    rows.append([{'text':f'🎮 {label[:45]} • {len(items)} paket','callback_data':f'{brand_prefix}:{token}:0'}])
                nav=[]
                prefix='tgproducts' if telegram_only else 'donat'
                if page: nav.append({'text':'◀️','callback_data':f'{prefix}:{page-1}'})
                nav.append({'text':f'{page+1}/{pages}','callback_data':'noop'})
                if page+1<pages: nav.append({'text':'▶️','callback_data':f'{prefix}:{page+1}'})
                rows.append(nav)
                if not games: title.append('Tasdiqlangan o‘yin paketlari topilmadi.')
            title.append('Narxlar 60 soniyagacha keshlanadi. So‘m narxi taxminiy; haqiqiy Telegram to‘lovi faqat Stars (XTR) orqali.')
        except Exception:
            title.append('YuPay katalogi tasdiqlanmadi. Soxta paket yoki narx ko‘rsatilmaydi.')
    if not telegram_only:
        title.append('Xarid tartibi: paket → Player ID → zaxira tekshiruvi → Stars (XTR) to‘lovi → yetkazish.')
        title.append('Avtomatik donat: '+('haqiqiy XTR to‘lovi faqat zaxira yetarli bo‘lsa ochiladi.' if uid is not None and game_checkout.enabled(uid) else 'bu hisob uchun haqiqiy to‘lov hozir faol emas. Pul olinmaydi.'))
        rows.append([{'text':'📋 Donat buyurtmalarim','callback_data':'gameorders'},{'text':'💳 To‘lov','callback_data':'fragment_checkout'}])
    rows.append([{'text':'🔄 Yangilash','callback_data':'tgproducts:0' if telegram_only else 'pubg_uc'}])
    return screen('\n\n'.join(title),rows+back)


def provider_deposits_page(uid,owner):
    if role_for(uid,owner)=='user':
        return screen('🔒 Depozitlar faqat tasdiqlangan admin uchun.')
    fx,date=usd_uzs_rate()
    lines=['💰 PROVAYDER DEPOZITLARI','━━━━━━━━━━━━━━━━']
    try:
        data=yupay_get('/me',yupay_key())
        balance=nft_decimal(data.get('balance_usd'),Decimal(0),Decimal('100000000000'))
        lines.append(f'🎮 YuPay: {balance} USD'+(' ≈ '+uzs_display(balance,fx) if fx else ''))
    except Exception:
        lines.append('🎮 YuPay: balans tasdiqlanmadi.')
    try:
        data=_portals_private_read('/users/wallets/',os.getenv('NFT_PROVIDER_API_KEY','').strip())
        balance=nft_decimal(data.get('balance'),Decimal(0),Decimal('100000000000'))
        lines.append(f'💎 Portals: {balance} GRAM')
    except Exception as error:
        lines.append('💎 Portals: '+portals_error_detail(error))
    try:
        data=fragment_api('/wallet/balance',None,fragment_key())
        ton=nft_decimal(data.get('balance_ton'),Decimal(0),Decimal('100000000000'))
        usdt=nft_decimal(data.get('balance_usdt'),Decimal(0),Decimal('100000000000'))
        lines.append(f'⭐ StarsAPI: {ton} TON / {usdt} USDT')
    except Exception:
        lines.append('⭐ StarsAPI: balans tasdiqlanmadi.')
    lines.append('Depozit rasmiy provayder kabinetida to‘ldiriladi. Bu faqat balans tekshiruvi; mijozlardan pul olinmaydi.')
    if fx: lines.append('USD/UZS: Markaziy bank, '+date+'.')
    return screen('\n\n'.join(lines),[
        [{'text':'🎮 YuPay kabineti','url':'https://reseller.yupay.uz/'}],
        [{'text':'⭐ StarsAPI kassa','callback_data':'fragment_wallet'},{'text':'💎 Portals hamyoni','callback_data':'trader_wallet'}],
        [{'text':'🌐 StarsAPI','url':'https://starsapi.uz/'},{'text':'🌐 Portals','url':'https://t.me/portals'}],
        [{'text':'🔄 Yangilash','callback_data':'provider_deposits'}],
        [{'text':'⬅️ Admin panel','callback_data':'admin'}]])


def view(name,chat_id,user_id,owner=None,identity=None):
    if name=='tgt_prices': return tgtools.page()
    if name=='tgt_nft': return tgtools.nft_page()
    if name=='card_payment': return card_payment_page(user_id,owner)
    if name=='provider_deposits': return provider_deposits_page(user_id,owner)
    if name=='customer_wallet': return customer_wallet_page(user_id)
    if name=='tonwallet': return ton_market.wallet_page()
    if name=='tontokens': return ton_market.tokens_page()
    if name=='pubg_uc' or name.startswith('ucpack:'): return donat_page(uid=user_id)
    tg_match=re.fullmatch(r'tgproducts:(\d{1,5})',name)
    if tg_match: return donat_page(page=int(tg_match[1]),telegram_only=True)
    donat_match=re.fullmatch(r'donat:(\d{1,5})',name)
    if donat_match: return donat_page(page=int(donat_match[1]),uid=user_id)
    brand_match=re.fullmatch(r'donatbrand:([a-f0-9]{16}):(\d{1,5})',name)
    if brand_match: return donat_page(brand_token=brand_match[1],page=int(brand_match[2]),uid=user_id)
    tg_brand=re.fullmatch(r'tgbrand:([a-f0-9]{16}):(\d{1,5})',name)
    if tg_brand: return donat_page(brand_token=tg_brand[1],page=int(tg_brand[2]),telegram_only=True)
    uc_match=re.fullmatch(r'ucsku:([A-Fa-f0-9-]{36})',name)
    if uc_match: return donat_page(sid=uc_match[1],uid=user_id)
    tg_sku=re.fullmatch(r'tgsku:([A-Fa-f0-9-]{36})',name)
    if tg_sku: return donat_page(sid=tg_sku[1],telegram_only=True)
    if name=='trader': return trader_menu(user_id,owner)
    if name=='trader_market': return trader_market()
    if name in ('trader_wallet','trader_inventory'): return trader_private(name,user_id,owner)
    if name=='earn': return earn_page()
    if name=='fragment': return fragment_menu()
    if name in ('fragment_stars','stars'): return fragment_stars_page()
    if name=='fragment_names': return fragment_names_page()
    if name=='fragment_auctions': return fragment_names_page('auction')
    if name=='fragment_numbers': return fragment_numbers_page()
    if name=='fragment_number_auctions': return fragment_numbers_page('auction')
    if name=='fragment_wallet': return fragment_wallet_page(user_id,owner)
    name_card=re.fullmatch(r'namecard:(sale|auction):([a-z0-9_]{4,32})',name)
    if name_card: return username_card(name_card[1],name_card[2])
    if name=='fragment_other': return fragment_other_page()
    if name=='admin': return profile_page(user_id,owner,admin_only=True,identity=identity)
    if name in ('nft','gift'): return nft_page()
    if name=='portals_quotes': return portals_quote_page()
    if name=='tonmarket': return ton_market.menu()
    if name=='tonrent': return ton_market.rent()
    if name=='smm': return smm_page()
    if name.startswith('smm:') and name[4:] in SMM_SECTIONS: return smm_detail(name[4:])
    if name=='channel': return screen('📢 Davlatbei | Rasmiy kanal\n\nYangiliklar va e’lonlar.',[[{'text':'Kanalni ochish','url':'https://t.me/davlatbei'}],[{'text':'⬅️ Asosiy menyu','callback_data':'services'}]])
    if name=='premium': return premium.page()
    if name.startswith('premium_plan:') and name[13:].isdigit(): return premium.plan(int(name[13:]))
    if name in ('paysupport','support'):
        contact=premium.support()
        rows=[]
        if contact:
            rows.append([{'text':'☎️ Administrator '+contact,'url':'https://t.me/'+contact[1:]}])
        rows.append([{'text':'📋 Buyurtmalar','callback_data':'orders'}])
        rows.append([{'text':'⬅️ Asosiy menyu','callback_data':'services'}])
        return screen('☎️ Murojaat\n\n'+premium.support_text(),rows)
    if name=='orders': return screen(premium.orders(user_id))
    if name in DIGITAL_SERVICES:
        return digital_service(name)
    if name=='billing':
        status='faol' if premium.enabled() else 'hozircha faol emas'
        return screen('💳 To‘lovlar\n\nPremium va Gift buyurtmalari Telegram Stars (XTR) orqali to‘lanadi. Savdo: '+status+'.\nHUMO, UZCARD yoki Visa kartasiga ushbu raqamli mahsulotlar uchun to‘g‘ridan-to‘g‘ri pul yubormang. Alohida bot balansi mavjud emas.',
            [[{'text':'💫 Stars balansini ochish','url':'tg://stars'}],[{'text':'📋 Buyurtmalar','callback_data':'orders'}],[{'text':'⬅️ Asosiy menyu','callback_data':'services'}]])
    if name=='account':
        return profile_page(user_id,owner,identity=identity)
    if name=='guide':
        return screen('📚 Qo‘llanma\n\nPremium, Gift yoki boshqa xizmatni menyudan tanlang. To‘lov holatini /paymentstatus, buyurtmalarni /orders orqali tekshiring. Yordam: /paysupport.',[[{'text':'⬅️ Asosiy menyu','callback_data':'services'}]])
    return main_menu(user_id,owner)

class TelegramError(Exception):
    pass

def menu_payload(method,payload):
    # Apply the blue design to all non-payment message keyboards, including
    # pages produced by premium, game_checkout, stars_resale and ton_market.
    if method not in ('sendMessage','editMessageText','sendPhoto','editMessageCaption','editMessageReplyMarkup','sendSticker','sendAnimation','sendVideo','sendDocument') or not isinstance(payload,dict):
        return payload
    markup=payload.get('reply_markup')
    if not isinstance(markup,dict) or not isinstance(markup.get('inline_keyboard'),list): return payload
    return {**payload,'reply_markup':{**markup,'inline_keyboard':blue_keyboard(markup['inline_keyboard'])}}

def plain_menu_payload(payload):
    return {**payload,'reply_markup':{**payload['reply_markup'],'inline_keyboard':[[{k:v for k,v in b.items() if k not in ('style','icon_custom_emoji_id')} for b in row] for row in payload['reply_markup']['inline_keyboard']]}}

def request(token, method, payload=None):
    styled=menu_payload(method,payload)
    try:
        return raw_request(token,method,styled)
    except TelegramError as error:
        # Only retry a definite bad-request response, never an ambiguous network
        # outcome, invoice, gift purchase, transfer or refund.
        if styled is not payload and str(error)==f'Telegram returned HTTP 400 for {method}':
            plain=plain_menu_payload(styled)
            if plain!=styled: return raw_request(token,method,plain)
        raise

def raw_request(token, method, payload=None):
    req=urllib.request.Request('https://api.telegram.org/bot'+token+'/'+method,data=json.dumps(payload or {}).encode(),headers={'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(req,timeout=25) as res: result=json.load(res)
    except urllib.error.HTTPError as e:
        raise TelegramError(f'Telegram returned HTTP {e.code} for {method}') from None
    except (OSError,ValueError):
        raise TelegramError(f'Connection or response error during {method}') from None
    if not result.get('ok'): raise TelegramError(f'Telegram rejected {method}')
    return result['result']

_prompts=OrderedDict()
_prompt_lock=threading.Lock()

def show_subscription(send,callback_message,payload):
    """Reuse a subscription notice instead of sending repeated copies."""
    chat_id=payload['chat_id']
    with _prompt_lock:
        if callback_message and callback_message.get('message_id'):
            message_id=callback_message['message_id']
            if callback_message.get('text')==payload['text'] and callback_message.get('reply_markup',{})==payload.get('reply_markup',{}):
                _prompts[chat_id]=(time.monotonic(),payload['text'])
            else:
                try:
                    send('editMessageText',{**payload,'message_id':message_id})
                    _prompts[chat_id]=(time.monotonic(),payload['text'])
                except TelegramError:
                    # In particular, do not send another notice for an unchanged message.
                    pass
        else:
            last=_prompts.get(chat_id)
            if last and last[1]==payload['text'] and time.monotonic()-last[0]<20:
                return
            send('sendMessage',payload)
            _prompts[chat_id]=(time.monotonic(),payload['text'])
        if chat_id in _prompts:
            _prompts.move_to_end(chat_id)
        while len(_prompts)>2048:
            _prompts.popitem(last=False)

_join_links={}
_join_lock=threading.Lock()

def required_channels():
    raw=os.environ.get('REQUIRED_CHANNELS','').strip()
    channels=[]
    for item in raw.split(','):
        channel=item.strip()
        if channel.startswith('https://t.me/'):
            channel='@'+channel.removeprefix('https://t.me/').strip('/')
        if not channel.startswith('@') and not channel.startswith('-100'):
            channel='@'+channel
        if not re.fullmatch(r'@[A-Za-z0-9_]{5,32}|-100[0-9]{5,16}',channel):
            raise ValueError('Required channel is invalid')
        if channel.lower() not in [x.lower() for x in channels]:
            channels.append(channel)
    return channels

def membership(user_id,send,owner=None):
    if owner and user_id==owner:
        return []
    channels=required_channels()
    missing=[]
    for index,channel in enumerate(channels):
        member=send('getChatMember',{'chat_id':channel,'user_id':user_id})
        status=member.get('status')
        # Only the verified owner of the primary required channel can bypass
        # all channels when an explicit owner ID is not configured.
        if index==0 and owner is None and status=='creator':
            return []
        if status not in ('creator','administrator','member') and not (status=='restricted' and member.get('is_member') is True):
            missing.append(channel)
    return missing

def request_link(channel,send):
    # Reuse one short-lived join-request link, not a link per visitor.
    with _join_lock:
        now=int(time.time())
        saved=_join_links.get(channel)
        if saved and saved[1]>now+300:
            return saved[0]
        expires=now+86400
        result=send('createChatInviteLink',{'chat_id':channel,'name':'Majburiy obuna - zayavka','creates_join_request':True,'expire_date':expires})
        url=result.get('invite_link','')
        if result.get('creates_join_request') is not True or not re.fullmatch(r'https://t\.me/(?:\+|joinchat/)[A-Za-z0-9_-]+',url):
            raise TelegramError('Join-request link unavailable')
        _join_links[channel]=(url,expires)
        return url

def prepare_join_links(send,bot_id):
    for channel in required_channels():
        try:
            info=send('getChatMember',{'chat_id':channel,'user_id':bot_id})
            if info.get('status')=='administrator' and info.get('can_invite_users') is True:
                request_link(channel,send)
                print('Subscription: join-request link ready for '+channel,flush=True)
            else:
                print('Subscription: admin invite permission missing for '+channel,flush=True)
        except (TelegramError,ValueError):
            print('Subscription: join-request link unavailable for '+channel,flush=True)

def subscription_gate(chat_id,user_id,send,callback_message=None,owner=None):
    try:
        missing=membership(user_id,send,owner)
    except (TelegramError,ValueError):
        show_subscription(send,callback_message,{'chat_id':chat_id,'text':'🔒 Obunani tekshirib bo‘lmadi. Administratorga murojaat qiling.',
            'reply_markup':{'inline_keyboard':[[{'text':'🔄 Qayta tekshirish','callback_data':'check_subscription'}]]}})
        return False
    if not missing:
        with _prompt_lock:
            _prompts.pop(chat_id,None)
        return True
    rows=[]
    unavailable=False
    for channel in missing:
        try:
            url=request_link(channel,send)
            rows.append([{'text':'📨 Zayavka yuborish — '+channel,'url':url}])
        except TelegramError:
            unavailable=True
    rows.append([{'text':'✅ Obunani tekshirish','callback_data':'check_subscription'}])
    text='🔒 Majburiy obuna\n\nKanalga zayavka yuboring. Admin tasdiqlagandan keyin tekshirish tugmasini bosing. Tasdiqlanmaguncha bot ochilmaydi.'
    if unavailable:
        text+='\n\nKanalga zayavka havolasi hozir mavjud emas. Admin @dt_571 ga murojaat qiling.'
    show_subscription(send,callback_message,{'chat_id':chat_id,'text':text,'reply_markup':{'inline_keyboard':rows}})
    return False

def handle(update,send,owner=None):
    if 'business_connection' in update:
        connection=update['business_connection']
        business_shop.remember(connection)
        return
    if 'pre_checkout_query' in update:
        q=update['pre_checkout_query']
        try:
            allowed=not membership(q.get('from',{}).get('id'),send,owner)
        except (TelegramError,ValueError):
            allowed=False
        if allowed:
            if str(q.get('invoice_payload','')).startswith('game:'):
                game_checkout.precheckout(q,send)
            else:
                premium.precheckout(q,send)
        else:
            send('answerPreCheckoutQuery',{'pre_checkout_query_id':q['id'],'ok':False,'error_message':'Kanalga a’zo bo‘ling. Pul olinmadi.'})
        return
    if 'successful_payment' in update.get('message',{}):
        msg=update['message']
        if str(msg['successful_payment'].get('invoice_payload','')).startswith('game:'):
            game_checkout.payment(msg,send)
        else:
            premium.payment(msg,send)
        return
    callback=update.get('callback_query')
    if callback:
        send('answerCallbackQuery',{'callback_query_id':callback['id']})
        msg=callback.get('message',{})
        chat=msg.get('chat',{})
        user_id=callback.get('from',{}).get('id')
        if chat.get('type')!='private' or not user_id or chat.get('id')!=user_id:
            return
        value=callback.get('data','')
        # Retire old demo buttons: route them through normal access checks to the live catalog.
        if re.fullmatch(r'shopdemo:[0-3]',value): value='pubg_uc'
        if not subscription_gate(chat['id'],user_id,send,msg,owner): return
        if value=='gameorders':
            try: text=game_checkout.orders(user_id)
            except Exception: text='Donat buyurtmalari vaqtincha tekshirilmadi.'
            send('sendMessage',{'chat_id':chat['id'],'text':text})
            return
        checkout=re.fullmatch(r'gamebuy:([a-fA-F0-9-]{36})',value)
        if checkout:
            game_checkout.prompt(user_id,checkout[1],send)
            return
        if value=='fragment_checkout':
            text,markup=fragment_checkout_page(user_id,send)
            if msg.get('text') and msg.get('message_id'):
                try:
                    send('editMessageText',{'chat_id':chat['id'],'message_id':msg['message_id'],'text':text,'reply_markup':markup})
                    return
                except TelegramError:
                    pass
            send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':markup})
            return
        if value=='admin_finance':
            text,markup=admin_finance_page(user_id,owner,send)
            send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':markup})
            return
        if value in ('admin_health','admin_collectibles'):
            if role_for(user_id,owner)=='user':
                send('sendMessage',{'chat_id':chat['id'],'text':'🔒 Ruxsat yo‘q.'})
                return
            if value=='admin_health':
                text,markup=screen(premium.payment_status(user_id,send),[[{'text':'⬅️ Admin profil','callback_data':'admin'}]])
            else:
                text,markup=business_shop.collectibles(user_id,send)
            payload={'chat_id':chat['id'],'text':text}
            if markup: payload['reply_markup']=markup
            send('sendMessage',payload)
            return
        fragment_pick=re.fullmatch(r'fragselect:(premium|stars):(\d{1,6})',value)
        if fragment_pick:
            fragment_prompt(chat['id'],user_id,fragment_pick[1],int(fragment_pick[2]),send)
            return
        if value=='check_subscription':
            try:
                send('editMessageText',{'chat_id':chat['id'],'message_id':msg['message_id'],'text':'✅ Obuna tasdiqlandi.'})
            except TelegramError:
                pass
            send_menu(chat['id'],user_id,send,owner)
            return
        if value=='noop': return
        if value=='resalebuy':
            text='🛒 Kolleksion sovg‘a xaridi\n\nTelegram profilingizdagi Gifts → Collectibles bo‘limidan kerakli kolleksiyani tanlang. Resale ro‘yxatida aniq NFT va yakuniy Stars narxini tekshirib xarid qiling. Bu bot faqat bozor narxlarini ko‘rsatadi; tayyor NFT uchun to‘lov olmaydi.'
            send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':{'inline_keyboard':[[{'text':'⬅️ Resale','callback_data':'resale:0'}],[{'text':'🎁 Botdagi Giftlar','callback_data':'gpage:0:0'}]]}})
            return
        resale=re.fullmatch(r'resale:(\d{1,4})',value)
        if resale:
            text,markup=stars_resale.page(send,int(resale[1]))
            if msg.get('text') and msg.get('message_id'):
                try:
                    send('editMessageText',{'chat_id':chat['id'],'message_id':msg['message_id'],'text':text,'reply_markup':markup})
                    return
                except TelegramError:
                    pass
            send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':markup})
            return
        resale_item=re.fullmatch(r'resalecard:([a-z0-9-]{1,48})',value)
        if resale_item:
            stars_resale.card(chat['id'],send,resale_item[1])
            return
        if value in ('my_public_gifts','payment_status'):
            if value=='my_public_gifts':
                text,markup=public_collectibles(user_id,send)
            else:
                text,markup=screen(premium.payment_status(user_id,send),[[{'text':'⬅️ NFT','callback_data':'nft'}]])
            send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':markup})
            return
        if value in ('business_status','customer_business','customer_business_gifts'):
            if value=='customer_business_gifts':
                text,markup=business_shop.collectibles(user_id,send)
                rows=(markup or {}).get('inline_keyboard',[])
                rows.append([{'text':'⬅️ Business','callback_data':'customer_business'}])
            else:
                text=business_shop.status(user_id,send)
                rows=[[{'text':'🔄 Tekshirish','callback_data':'customer_business'}],
                      [{'text':'💎 Shaxsiy Business Giftlar','callback_data':'customer_business_gifts'}],
                      [{'text':'⬅️ Profil','callback_data':'account'}]]
            payload={'chat_id':chat['id'],'text':text,'reply_markup':{'inline_keyboard':rows}}
            if msg.get('text') and msg.get('message_id'):
                try:
                    send('editMessageText',{**payload,'message_id':msg['message_id']})
                    return
                except TelegramError:
                    pass
            send('sendMessage',payload)
            return
        game_check=re.fullmatch(r'gamecheck:([a-f0-9]{16})',value)
        if game_check:
            game_check_prompt(chat['id'],user_id,game_check[1],send)
            return
        req=re.fullmatch(r'prequest:(3|6|12)',value)
        if req:
            premium.request_order(chat['id'],user_id,send,months=int(req[1]))
            return
        req=re.fullmatch(r'grequest:([01]):(\d{1,24})',value)
        if req:
            premium.request_order(chat['id'],user_id,send,gid=req[2],upgrade=req[1]=='1')
            return
        gm=re.fullmatch(r'ginvoice:([01]):(\d{1,24}):(\d{1,6})',value)
        if gm:
            premium.gift_invoice(chat['id'],user_id,gm[2],gm[1]=='1',int(gm[3]),send)
            return
        gm=re.fullmatch(r'gplan:([01]):(\d{1,24})',value)
        gp=re.fullmatch(r'gpage:([01]):(\d{1,4})',value)
        tm=re.fullmatch(r'toncat:(cat|pepe|bear|watch):(\d{1,2}):(\d{1,3})',value)
        if tm:
            ton_market.card(chat['id'],send,tm[1],int(tm[2]),int(tm[3]))
            return
        if gp:
            send_gift_card(chat['id'],send,bool(gp and gp[1]=='1'),int(gp[2]) if gp else 0,msg)
            return
        if gm:
            text,markup=premium.gift_plan(send,gm[2],gm[1]=='1')
            if msg.get('text') and msg.get('message_id'):
                try:
                    send('editMessageText',{'chat_id':chat['id'],'message_id':msg['message_id'],'text':text,'reply_markup':markup})
                    return
                except TelegramError:
                    pass
            send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':markup})
            return
        match=re.fullmatch(r'premium_invoice:(3|6|12):(\d{1,6})',value)
        if match:
            premium.invoice(chat['id'],user_id,int(match[1]),int(match[2]),send)
            return
        if value in ('services','servers','backup','private_sms','private_status','private_test','demo_otp') or value.startswith(('regions:','region:')):
            send_menu(chat['id'],user_id,send,owner,previous=msg)
            return
        text,markup=view(value,chat['id'],user_id,owner,callback.get('from'))
        if 'inline_keyboard' in markup and msg.get('message_id'):
            try:
                send('editMessageText',{'chat_id':chat['id'],'message_id':msg['message_id'],'text':text,'reply_markup':markup})
                return
            except TelegramError:
                pass
        send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':markup})
        return

    msg=update.get('message',{})
    chat=msg.get('chat',{})
    user_id=msg.get('from',{}).get('id')
    if chat.get('type')!='private' or not user_id or chat.get('id')!=user_id or not isinstance(msg.get('text'),str):
        return
    command=msg['text'].strip().split(maxsplit=1)
    command=command[0].split('@',1)[0].lower() if command else ''
    if command=='/id':
        send('sendMessage',{'chat_id':chat['id'],'text':f'🆔 Sizning Telegram ID: {user_id}'})
        return
    if command=='/demo': command='/donat'
    if command not in ('/paysupport','/terms') and not subscription_gate(chat['id'],user_id,send,owner=owner): return
    if command=='/gameorders':
        try: text=game_checkout.orders(user_id)
        except Exception: text='Donat buyurtmalari vaqtincha tekshirilmadi.'
        send('sendMessage',{'chat_id':chat['id'],'text':text})
        return
    if command in ('/tonwallet','/tokens'):
        parts=msg['text'].strip().split(maxsplit=1)
        address=parts[1] if len(parts)==2 else ''
        text,markup=(ton_market.wallet_page(address) if command=='/tonwallet' else ton_market.tokens_page(address))
        send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':markup})
        return
    if command=='/pay':
        text,markup=fragment_checkout_page(user_id,send)
        send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':markup})
        return
    if command=='/finance':
        text,markup=admin_finance_page(user_id,owner,send)
        send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':markup})
        return
    if command=='/stars' or (command=='/fragstars' and len(msg['text'].split())==1) or msg['text'].strip()=='🌟 Stars':
        text,markup=fragment_stars_page()
        send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':markup})
        return
    if command in ('/fragpremium','/fragname','/fragstars'):
        text,markup=fragment_command(command,msg['text'])
        send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':markup})
        return
    if not command.startswith('/'):
        if game_checkout.reply(user_id,msg,send): return
        checked=game_check_reply(user_id,msg)
        if checked is not None:
            text,markup=checked
            send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':markup})
            return
        quoted=fragment_reply(user_id,msg)
        if quoted is not None:
            text,markup=quoted
            send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':markup})
            return
    if command in ('/business','/mycollectibles','/paymentstatus','/nftinfo'):
        if command=='/business':
            text,markup=business_shop.status(user_id,send),None
        elif command=='/mycollectibles':
            text,markup=public_collectibles(user_id,send)
        elif command=='/nftinfo':
            parts=msg['text'].strip().split(maxsplit=1)
            text,markup=business_shop.unique_info(parts[1] if len(parts)>1 else '',send)
        else:
            text,markup=premium.payment_status(user_id,send),None
        payload={'chat_id':chat['id'],'text':text}
        if markup: payload['reply_markup']=markup
        send('sendMessage',payload)
        return
    if command in ('/paysupport','/terms'):
        if command=='/paysupport':
            text,markup=view('paysupport',chat['id'],user_id)
            send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':markup})
        else:
            send('sendMessage',{'chat_id':chat['id'],'text':premium.TERMS})
        return
    screens={'/deposit':'provider_deposits','/wallet':'customer_wallet','/donat':'pubg_uc','/uc':'pubg_uc','/numbers':'fragment_numbers','/usernames':'fragment_names','/trader':'trader','/earn':'earn','/fragment':'fragment','/admin':'admin','/profile':'account','/orders':'orders','/account':'account','/help':'guide','/support':'support','/premium':'premium','/gift':'gift','/nft':'nft','/smm':'smm','/channel':'channel'}
    selection='admin' if msg['text'].strip()=='🛡 Admin profil' else ('account' if msg['text'].strip()=='👤 Mening hisobim' else KEY_VIEWS.get(msg['text'].strip(),screens.get(command,'services')))
    if selection=='services':
        send_menu(chat['id'],user_id,send,owner,greet=command=='/start')
        return
    if selection=='billing':
        text,markup=premium.payment_status(user_id,send),{'inline_keyboard':[[{'text':'💎 NFT va kolleksion sovg‘alar','callback_data':'nft'}],[{'text':'⬅️ Asosiy menyu','callback_data':'services'}]]}
    elif selection=='gift':
        text,markup=nft_page()
    else:
        text,markup=view(selection,chat['id'],user_id,owner,msg.get('from'))
    send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':markup})


def ui_selftest():
    from unittest.mock import patch
    original={'chat_id':42,'text':'test','reply_markup':{'inline_keyboard':[[{'text':'Go','callback_data':'go'},{'text':'Back','callback_data':'back','style':'primary'},{'text':'Delete','callback_data':'delete','style':'danger'}]]}}
    styled=menu_payload('sendMessage',original)
    assert [item['style'] for item in styled['reply_markup']['inline_keyboard'][0]]==['primary','primary','danger']
    assert 'style' not in original['reply_markup']['inline_keyboard'][0][0]
    assert menu_payload('sendInvoice',original) is original
    assert menu_payload('refundStarPayment',original) is original
    assert plain_menu_payload(styled)['reply_markup']['inline_keyboard'][0][1]=={'text':'Back','callback_data':'back'}
    with patch(__name__+'.raw_request',side_effect=[TelegramError('Telegram returned HTTP 400 for sendMessage'),{'message_id':1}]) as raw:
        assert request('test','sendMessage',original)=={'message_id':1} and raw.call_count==2
    with patch(__name__+'.raw_request',side_effect=TelegramError('Connection or response error during sendMessage')) as raw:
        try: request('test','sendMessage',original)
        except TelegramError: pass
        else: raise AssertionError('Ambiguous network error ignored')
        assert raw.call_count==1
    with patch.dict(os.environ,{'SHOP_WELCOME_STICKER_FILE_ID':'','SHOP_PREMIUM_STICKER_SET':'UtyaDuck'}),patch(__name__+'._sticker_cache',None):
        def fake_send(method,payload):
            assert method=='getStickerSet'
            return {'stickers':[{'type':'regular','file_id':'plain','is_animated':True},{'type':'regular','file_id':'premium','emoji':'👋','premium_animation':{'file_id':'effect'}}]}
        assert welcome_sticker_choice(fake_send)==('premium','premium')
    for text,markup in (main_menu(42),fragment_menu(),fragment_stars_page()):
        assert text and all(button.get('style')=='primary' for row in markup['inline_keyboard'] for button in row)
    callbacks={button.get('callback_data') for row in main_menu(42)[1]['inline_keyboard'] for button in row}
    assert {'pubg_uc','fragment_stars','fragment','fragment_checkout','premium','nft','orders','card_payment'}<=callbacks
    home=main_menu(42)[1]['inline_keyboard']
    assert all(len(row)==1 for row in home[:7])
    _,card=card_payment_page(42)
    assert any(button.get('url')=='https://t.me/PremiumBot' for row in card['inline_keyboard'] for button in row)
    assert not any('hamyon-api.uz' in button.get('url','') for row in card['inline_keyboard'] for button in row)
    with patch(__name__+'.yupay_key',return_value='ypk_test'),patch(__name__+'.yupay_get',return_value={'brands':[]}),patch(__name__+'.usd_uzs_rate',return_value=(None,'')):
        text,markup=donat_page(uid=42)
        assert 'demo' not in text.lower()
        assert not any('shopdemo:' in button.get('callback_data','') for row in markup['inline_keyboard'] for button in row)
    from io import BytesIO
    err=urllib.error.HTTPError('https://portal-market.com/partners/market/config',403,'test',{},BytesIO(b'{"code":"PARTNER_FREE_PLAN_CONDITIONS"}'))
    with patch('urllib.request.build_opener') as opener,patch(__name__+'._portals_last_request',0):
        opener.return_value.open.side_effect=err
        try: _portals_get('/market/config','test-only')
        except PortalsAccessError as exc:
            assert exc.code==403 and exc.provider_code=='PARTNER_FREE_PLAN_CONDITIONS'
        else: raise AssertionError('Portals access failure was ignored')
    return 'PASS: blue marketplace, official Stars route, admin-only Hamyon info, premium sticker, live-only catalog, Portals access error classification, safe style fallback; no messages or payments sent'
