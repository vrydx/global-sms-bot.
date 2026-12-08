"""Uzbek-language bot for authorized private SMS transport testing."""
import json
import os
import secrets
import urllib.request
import urllib.error
import sms_test

def screen(text, rows=None):
    return text, {'inline_keyboard': rows or [[{'text':'⬅️ Asosiy menyu','callback_data':'services'}]]}

MAIN_KEYS = [
    ['📞 Raqam olish', '📋 Buyurtmalar'],
    ['👤 Mening hisobim', '💳 Hisob to‘ldirish'],
    ['⭐ Premium', '🌟 Stars'],
    ['🎁 Gift', '💎 NFT'],
    ['📚 Qo‘llanma', '☎️ Murojaat'],
]
KEY_VIEWS = dict(zip(sum(MAIN_KEYS, []), ['servers','orders','account','billing','premium','stars','gift','nft','guide','support']))

REGIONS = [
    ('uz','🇺🇿 O‘zbekiston'),('kg','🇰🇬 Qirg‘iziston'),('ge','🇬🇪 Gruziya'),
    ('az','🇦🇿 Ozarbayjon'),('tm','🇹🇲 Turkmaniston'),('kz','🇰🇿 Qozog‘iston'),
    ('tj','🇹🇯 Tojikiston'),('tr','🇹🇷 Turkiya'),('de','🇩🇪 Germaniya'),
    ('gb','🇬🇧 Buyuk Britaniya'),('us','🇺🇸 AQSH'),('ca','🇨🇦 Kanada'),
    ('fr','🇫🇷 Fransiya'),('it','🇮🇹 Italiya'),('hr','🇭🇷 Xorvatiya'),
    ('au','🇦🇺 Avstraliya'),('jp','🇯🇵 Yaponiya'),('kr','🇰🇷 Janubiy Koreya'),
    ('in','🇮🇳 Hindiston'),('br','🇧🇷 Braziliya'),('ae','🇦🇪 BAA'),
    ('qa','🇶🇦 Qatar'),('no','🇳🇴 Norvegiya'),('se','🇸🇪 Shvetsiya'),
]
REGION_MAP=dict(REGIONS)

def main_menu(user_id):
    return (
        f'🏠 Siz asosiy menyudasiz!\n━━━━━━━━━━━━━━\n📱 Shaxsiy SMS raqamlar\n⭐ Premium • 🌟 Stars\n🎁 Gift • 💎 NFT\n📋 Hisob va buyurtmalar\n━━━━━━━━━━━━━━\n🆔 ID: {user_id}\n💰 Hisob: to‘lov tizimi ulanmagan\n\n👇 Kerakli bo‘limni tanlang!',
        {'keyboard': [[{'text':x} for x in row] for row in MAIN_KEYS],
         'resize_keyboard':True,'is_persistent':True}
    )

def servers():
    status='sozlamalar mavjud, SMS sinovi talab etiladi' if sms_test.ready() else 'ulanmagan'
    return screen(
        '🖥 Serverni tanlang\n\n⚡ Server №1 — Asosiy (shaxsiy SMS testi)\nHolati: '+status+
        '\n\n🔥 Server №2 — Zaxira\nHolati: ulanmagan\n\nDavlatlar ro‘yxati ma’lumot uchun. Narx va mavjudlik tasdiqlanmagan.',
        [[{'text':'⚡ Server №1','callback_data':'regions:0'},{'text':'🔥 Server №2','callback_data':'backup'}],
         [{'text':'⬅️ Asosiy menyu','callback_data':'services'}]]
    )

def region_menu(page=0):
    size=8
    pages=(len(REGIONS)+size-1)//size
    page=max(0,min(page,pages-1))
    rows=[[{'text':label,'callback_data':'region:'+code}] for code,label in REGIONS[page*size:(page+1)*size]]
    nav=[]
    if page: nav.append({'text':'◀️','callback_data':f'regions:{page-1}'})
    nav.append({'text':f'{page+1} / {pages}','callback_data':'noop'})
    if page+1<pages: nav.append({'text':'▶️','callback_data':f'regions:{page+1}'})
    rows.append(nav)
    rows.append([{'text':'⬅️ Serverlar','callback_data':'servers'}])
    return screen('🌍 Davlatni tanlang\n\nMa’lumot uchun ro‘yxat. Provayder narxlari va raqamlar mavjudligi tasdiqlanmagan.',rows)

def region_detail(code):
    return screen(REGION_MAP[code]+'\n\nRaqam mavjudligi va narxi tasdiqlanmagan. Bu bo‘lim orqali xarid qilish faol emas.',
        [[{'text':'⬅️ Davlatlar','callback_data':f'regions:{list(REGION_MAP).index(code)//8}'}]])

def private_number(chat_id,user_id):
    cfg=sms_test.config()
    rows=[]
    if not cfg:
        text='📱 Shaxsiy raqamlar\n\nSMS provayderi ulanmagan. Faol shaxsiy raqam tasdiqlanmagan. Xarid qilish hozircha mavjud emas.'
    elif cfg[0]!=chat_id or cfg[0]!=user_id:
        text='📱 Shaxsiy raqamlar\n\nBu raqamni faqat uning sozlangan egasi ko‘ra oladi.'
    else:
        text='📱 Shaxsiy raqamlar\n\nRaqam: '+cfg[4]+'\nProvayder: Twilio\nSMS yetkazilishi test orqali tekshiriladi.'
        rows.append([{'text':'SMS yetkazilishini tekshirish','callback_data':'private_test'}])
    rows.append([{'text':'⬅️ Asosiy menyu','callback_data':'services'}])
    return screen(text,rows)

def demo_code():
    return f'🔐 Sinov kodi: {secrets.randbelow(1000000):06d}\n\nBu sun’iy test kodi, haqiqiy SMS yoki akkaunt tasdiqlash kodi emas.'

DIGITAL_SERVICES = {
    'premium': ('⭐ Telegram Premium', 'Telegram Premium obunasi yoki sovg‘a obunasi uchun rasmiy Telegram xizmatidan foydalaning.', 'Premium haqida', 'https://telegram.org/faq_premium'),
    'stars': ('🌟 Telegram Stars', 'Stars xarid qilish uchun Telegram sozlamalaridagi My Stars yoki rasmiy PremiumBot xizmatidan foydalaning.', 'Rasmiy PremiumBot', 'https://t.me/PremiumBot'),
    'gift': ('🎁 Telegram Gift', 'Sovg‘a yuborish uchun qabul qiluvchining Telegram profilini oching va Send a Gift bo‘limini tanlang.', 'Sovg‘alar haqida', 'https://telegram.org/faq#q-what-are-gifts'),
    'nft': ('💎 NFT / kolleksion sovg‘alar', 'Kolleksion sovg‘alarni Telegram profilidagi Gifts bo‘limida ko‘rish va boshqarish mumkin. Blokcheyn tranzaksiyalarida ehtiyot bo‘ling.', 'Kolleksion sovg‘alar haqida', 'https://telegram.org/faq#q-what-are-collectible-gifts'),
}

def digital_service(name):
    title,desc,label,url=DIGITAL_SERVICES[name]
    return screen(title+'\n\n'+desc+'\n\nBot ichida sotuv va to‘lov faol emas. Faqat rasmiy Telegram yo‘riqnomasi yoki xizmatiga o‘tish mumkin.',
        [[{'text':label,'url':url}],
         [{'text':'⬅️ Asosiy menyu','callback_data':'services'}]])

def view(name,chat_id,user_id):
    if name in DIGITAL_SERVICES:
        return digital_service(name)
    if name=='servers':
        return servers()
    if name=='backup':
        return screen('🔥 Zaxira server\n\nProvayder ulanmagan.', [[{'text':'⬅️ Serverlar','callback_data':'servers'}]])
    if name.startswith('regions:') and name[8:].isdigit():
        return region_menu(int(name[8:]))
    if name.startswith('region:') and name[7:] in REGION_MAP:
        return region_detail(name[7:])
    if name=='private_sms':
        return private_number(chat_id,user_id)
    if name=='orders':
        return screen('📋 Buyurtmalarim\n\nBuyurtma tizimi hali ulanmagan. Bot hozircha raqam sotmaydi.')
    if name=='billing':
        return screen('💳 Hisob to‘ldirish\n\nTo‘lov tizimi hali faol emas. Hozircha bot orqali pul yubormang.')
    if name=='account':
        return screen(f'👤 Mening hisobim\n\n🆔 Telegram ID: {user_id}\nTo‘lov hisobi: ulanmagan.')
    if name=='guide':
        return screen('📚 Qo‘llanma\n\nShaxsiy raqamlar bo‘limida o‘zingiz nazorat qiladigan SMS raqamini tekshirishingiz mumkin.\n\nSinov kodi haqiqiy akkaunt OTPsi emas. Login kodlarini botga yubormang.',
        [[{'text':'Bepul sinov kodi','callback_data':'demo_otp'}],[{'text':'⬅️ Asosiy menyu','callback_data':'services'}]])
    if name=='support':
        return screen('☎️ Murojaat\n\nYordam uchun alohida kontakt hali sozlanmagan.')
    return main_menu(user_id)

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

def handle(update,send,owner=None):
    callback=update.get('callback_query')
    if callback:
        send('answerCallbackQuery',{'callback_query_id':callback['id']})
        msg=callback.get('message',{})
        chat=msg.get('chat',{})
        user_id=callback.get('from',{}).get('id')
        if chat.get('type')!='private' or not user_id or (owner and user_id!=owner):
            return
        value=callback.get('data','')
        if value=='noop': return
        if value=='services':
            text,markup=main_menu(user_id)
            send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':markup})
            return
        if value=='private_test':
            sms_test.start(chat['id'],user_id,send)
            return
        if value=='demo_otp':
            send('sendMessage',{'chat_id':chat['id'],'text':demo_code()})
            return
        text,markup=view(value,chat['id'],user_id)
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
    if chat.get('type')!='private' or not user_id or not isinstance(msg.get('text'),str):
        return
    command=msg['text'].strip().split(maxsplit=1)
    command=command[0].split('@',1)[0].lower() if command else ''
    if command=='/id':
        send('sendMessage',{'chat_id':chat['id'],'text':f'🆔 Sizning Telegram ID: {user_id}'})
        return
    if owner and user_id!=owner:
        return
    if command=='/testotp':
        send('sendMessage',{'chat_id':chat['id'],'text':demo_code()})
        return
    if command=='/smstest':
        sms_test.start(chat['id'],user_id,send)
        return
    screens={'/private':'private_sms','/number':'servers','/mynumbers':'private_sms','/orders':'orders','/account':'account','/help':'guide','/otp':'guide','/support':'support','/premium':'premium','/stars':'stars','/gift':'gift','/nft':'nft'}
    selection=KEY_VIEWS.get(msg['text'].strip(),screens.get(command,'services'))
    text,markup=view(selection,chat['id'],user_id)
    send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':markup})
