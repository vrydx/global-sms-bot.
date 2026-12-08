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

def screen(text, rows=None):
    return text, {'inline_keyboard': rows or [[{'text':'⬅️ Asosiy menyu','callback_data':'services'}]]}

MAIN_KEYS = [
    ['📋 Buyurtmalar', '👤 Mening profilim'],
    ['💳 Hisob to‘ldirish'],
    ['⭐ Premium', '🌟 Stars'],
    ['🎁 Gift', '💎 NFT'],
    ['📣 SMM xizmatlari', '📢 Kanalimiz'],
    ['📚 Qo‘llanma', '☎️ Murojaat'],
]
KEY_VIEWS = dict(zip(sum(MAIN_KEYS, []), ['orders','account','billing','premium','stars','gift','nft','smm','channel','guide','support']))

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
        rows.insert(0,[{'text':'💳 Savdo holati','callback_data':'admin_health'}])
        rows.append([{'text':'🔗 Business (ixtiyoriy)','callback_data':'business_status'}])
        rows.append([{'text':'💎 Business NFTlarim','callback_data':'admin_collectibles'}])
        rows.append([{'text':'👤 Shaxsiy profil','callback_data':'account'}])
        if role == 'owner':
            text += '\n\nAdmin huquqi serverdagi tasdiqlangan Telegram ID ro‘yxati orqali beriladi.'
    else:
        text += '\n\nBu bot ichidagi shaxsiy profil. Telegram Business yoki Premium shart emas.'
        if role != 'user':
            rows.append([{'text':'🛡 Admin profil','callback_data':'admin'}])
    rows.append([{'text':'⬅️ Asosiy menyu','callback_data':'services'}])
    return screen(text, rows)


def main_menu(user_id, owner=None):
    status='Faol' if premium.enabled() else 'Hozircha faol emas'
    keys = MAIN_KEYS + ([['🛡 Admin profil']] if role_for(user_id, owner) != 'user' else [])
    return (
        f'💎 Abdullokh × Davlatbek\n━━━━━━━━━━━━━━\n⭐ Premium · 🌟 Stars · 🎁 Gift\n💎 Kolleksion sovg‘alar · 📣 SMM\n━━━━━━━━━━━━━━\n🆔 ID: {user_id}\n💳 To‘lov: {status}\n\n👇 Xizmatni tanlang!',
        {'keyboard': [[{'text':x} for x in row] for row in keys],
         'resize_keyboard':True,'is_persistent':True}
    )

def send_menu(chat_id,user_id,send,owner=None):
    text,markup=main_menu(user_id,owner)
    contact=premium.support()
    caption=html.escape(text).replace('Abdullokh × Davlatbek','<b>Abdullokh × Davlatbek</b>',1)
    caption+='\n\n<a href="https://t.me/davlatbei">📢 Rasmiy kanal</a>'
    if contact:
        caption+=' · <a href="https://t.me/'+contact[1:]+'">☎️ Administrator</a>'
    base=(os.getenv('PUBLIC_BASE_URL') or os.getenv('RENDER_EXTERNAL_URL') or '').rstrip('/')
    if base.startswith('https://'):
        try:
            send('sendPhoto',{'chat_id':chat_id,'photo':base+'/banner-abdullokh-davlatbek-v2.png','caption':caption,
                              'parse_mode':'HTML','reply_markup':markup})
            return
        except TelegramError:
            pass
    send('sendMessage',{'chat_id':chat_id,'text':caption,'parse_mode':'HTML',
                        'link_preview_options':{'is_disabled':True},'reply_markup':markup})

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


def _portals_get(path, key):
    global _portals_last_request
    remaining = 1.1 - (time.monotonic() - _portals_last_request)
    if remaining > 0:
        time.sleep(remaining)
    _portals_last_request = time.monotonic()
    request = urllib.request.Request(_PORTALS_ROOT + path, headers={
        'Authorization': 'partners ' + key, 'Accept': 'application/json',
        'User-Agent': 'DigitalCollectiblesQuote/1.0'}, method='GET')
    with urllib.request.build_opener(_PortalsNoRedirect()).open(request, timeout=5) as response:
        raw = response.read(2000001)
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
        rows = []
        for name, number, slug, price in items:
            stars = nft_quote_stars(price, rate, markup, reserve, reward)
            rows.append([{'text': (name + ' #' + str(number))[:40] + ' · ' + str(stars) + ' ⭐',
                          'url':'https://t.me/nft/' + slug}])
        text = intro + 'Portals kursi: 1 GRAM = ' + str(rate) + ' USD.\n'
        text += ('Quyidagi aniq NFTlar bozor listinglari, bot zaxirasi emas. '
                 'Narxlar o‘zgarishi mumkin. To‘lov va avtomatik yetkazish hali yopiq.' if items else
                 'Hozir yetkazishga mos listing topilmadi. To‘lov olinmaydi.')
        return screen(text, rows + [[{'text':'🔄 Narxlarni ko‘rish','callback_data':'portals_quotes'}],back])
    except Exception:
        return screen(intro + 'Portals narxlari yoki API ulanishi tasdiqlanmadi. To‘lov olinmaydi.', 
                      [[{'text':'🔄 Qayta urinish','callback_data':'portals_quotes'}],back])


# Deterministic, offline unit check; no provider calls, invoices or spending.
assert nft_quote_stars(Decimal('10'), Decimal('1'), Decimal('10'), Decimal('0.05'), Decimal('0.013')) == 880


def nft_page():
    return screen('🎁 Gift va NFT market\n\nTelegramdagi barcha mavjud Giftlar Stars narxida. NFTga yangilanadigan Giftlar alohida. Noyob tayyor NFTlar TON bozoridan olinadi; ularning narxi TONda, xarid rasmiy sahifada tekshiriladi.',
        [[{'text':'🎁 Barcha Stars Giftlar','callback_data':'gpage:0:0'}],
         [{'text':'⭐ Resale — Starsdagi NFTlar','callback_data':'resale:0'}],
         [{'text':'💎 NFTga yangilanadigan Giftlar','callback_data':'gpage:1:0'}],
         [{'text':'💎 Sotuvdagi TON NFTlar','callback_data':'tonmarket'}],
         [{'text':'🧮 NFT narxi va ustama','callback_data':'portals_quotes'}],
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

def view(name,chat_id,user_id,owner=None,identity=None):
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
        return screen('💳 To‘lovlar\n\nPremium va Gift buyurtmalari Telegram Stars (XTR) orqali to‘lanadi. Savdo: '+status+'.\nUzum yoki Visa kartasiga to‘g‘ridan-to‘g‘ri pul yubormang. Alohida bot balansi mavjud emas.',
            [[{'text':'💫 Stars balansini ochish','url':'tg://stars'}],[{'text':'📋 Buyurtmalar','callback_data':'orders'}],[{'text':'⬅️ Asosiy menyu','callback_data':'services'}]])
    if name=='account':
        return profile_page(user_id,owner,identity=identity)
    if name=='guide':
        return screen('📚 Qo‘llanma\n\nPremium, Gift yoki boshqa xizmatni menyudan tanlang. To‘lov holatini /paymentstatus, buyurtmalarni /orders orqali tekshiring. Yordam: /paysupport.',[[{'text':'⬅️ Asosiy menyu','callback_data':'services'}]])
    return main_menu(user_id,owner)

class TelegramError(Exception):
    pass

def request(token, method, payload=None):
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
            premium.precheckout(q,send)
        else:
            send('answerPreCheckoutQuery',{'pre_checkout_query_id':q['id'],'ok':False,'error_message':'Kanalga a’zo bo‘ling. Pul olinmadi.'})
        return
    if 'successful_payment' in update.get('message',{}):
        premium.payment(update['message'],send)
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
        if not subscription_gate(chat['id'],user_id,send,msg,owner): return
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
        if value=='business_status':
            send('sendMessage',{'chat_id':chat['id'],'text':business_shop.status(user_id,send)})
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
            send_menu(chat['id'],user_id,send,owner)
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
    if command not in ('/paysupport','/terms') and not subscription_gate(chat['id'],user_id,send,owner=owner): return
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
    screens={'/admin':'admin','/profile':'account','/orders':'orders','/account':'account','/help':'guide','/support':'support','/premium':'premium','/stars':'stars','/gift':'gift','/nft':'nft','/smm':'smm','/channel':'channel'}
    selection='admin' if msg['text'].strip()=='🛡 Admin profil' else ('account' if msg['text'].strip()=='👤 Mening hisobim' else KEY_VIEWS.get(msg['text'].strip(),screens.get(command,'services')))
    if selection=='services':
        send_menu(chat['id'],user_id,send,owner)
        return
    if selection=='billing':
        text,markup=premium.payment_status(user_id,send),{'inline_keyboard':[[{'text':'💎 NFT va kolleksion sovg‘alar','callback_data':'nft'}],[{'text':'⬅️ Asosiy menyu','callback_data':'services'}]]}
    elif selection=='gift':
        text,markup=nft_page()
    else:
        text,markup=view(selection,chat['id'],user_id,owner,msg.get('from'))
    send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':markup})
