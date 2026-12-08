"""Uzbek-language bot for authorized private SMS transport testing."""
import json
import os
import re
import time
import threading
from collections import OrderedDict
import secrets
import urllib.request
import urllib.error
import sms_test
import premium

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
    if name=='stars':
        return screen('🌟 Telegram Stars\n\nStars xaridini Telegramning o‘z xarid oynasida amalga oshirish mumkin. Bot orqali Stars qayta sotilmaydi. Bu xaridlardan botga foyda tushmaydi.\n\nPremium va Gift buyurtmalari uchun Stars orqali to‘lov tizimi tayyorlanmoqda.',
            [[{'text':'💫 Stars balansini ochish','url':'tg://stars'}],
             [{'text':'⭐ Premium','callback_data':'premium'},{'text':'🎁 Gift','callback_data':'gift'}],
             [{'text':'⬅️ Asosiy menyu','callback_data':'services'}]])
    title,desc,label,url=DIGITAL_SERVICES[name]
    return screen(title+'\n\n'+desc+'\n\nBot ichida sotuv va to‘lov faol emas. Faqat rasmiy Telegram yo‘riqnomasi yoki xizmatiga o‘tish mumkin.',
        [[{'text':label,'url':url}],
         [{'text':'⬅️ Asosiy menyu','callback_data':'services'}]])

def view(name,chat_id,user_id):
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
        status='faol' if premium.enabled() else 'hozircha faol emas'
        return screen('💳 To‘lovlar\n\nPremium va Gift buyurtmalari Telegram Stars (XTR) orqali to‘lanadi. Savdo: '+status+'.\nUzum yoki Visa kartasiga to‘g‘ridan-to‘g‘ri pul yubormang. Alohida bot balansi mavjud emas.',
            [[{'text':'💫 Stars balansini ochish','url':'tg://stars'}],[{'text':'📋 Buyurtmalar','callback_data':'orders'}],[{'text':'⬅️ Asosiy menyu','callback_data':'services'}]])
    if name=='account':
        return screen(f'👤 Mening hisobim\n\n🆔 Telegram ID: {user_id}\nTo‘lov hisobi: ulanmagan.')
    if name=='guide':
        return screen('📚 Qo‘llanma\n\nShaxsiy raqamlar bo‘limida o‘zingiz nazorat qiladigan SMS raqamini tekshirishingiz mumkin.\n\nSinov kodi haqiqiy akkaunt OTPsi emas. Login kodlarini botga yubormang.',
        [[{'text':'Bepul sinov kodi','callback_data':'demo_otp'}],[{'text':'⬅️ Asosiy menyu','callback_data':'services'}]])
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

def subscription_gate(chat_id,user_id,send,callback_message=None):
    """Check configured public channels on every protected interaction."""
    raw=os.environ.get('REQUIRED_CHANNELS','').strip()
    if not raw:
        return True
    channels=[]
    for item in raw.split(','):
        channel=item.strip()
        if channel.startswith('https://t.me/'):
            channel='@'+channel.removeprefix('https://t.me/').strip('/')
        if not channel.startswith('@'):
            channel='@'+channel
        if not re.fullmatch(r'@[A-Za-z0-9_]{5,32}',channel):
            show_subscription(send,callback_message,{'chat_id':chat_id,'text':'Obuna sozlamalarida xatolik bor. Administratorga murojaat qiling.'})
            return False
        if channel.lower() not in [x.lower() for x in channels]:
            channels.append(channel)
    missing=[]
    try:
        for channel in channels:
            member=send('getChatMember',{'chat_id':channel,'user_id':user_id})
            status=member.get('status')
            if status not in ('creator','administrator','member') and not (status=='restricted' and member.get('is_member') is True):
                missing.append(channel)
    except TelegramError:
        show_subscription(send,callback_message,{'chat_id':chat_id,'text':'Obunani tekshirib bo‘lmadi. Bot kanal administratori ekanini tekshiring va qayta urinib ko‘ring.',
             'reply_markup':{'inline_keyboard':[[{'text':'🔄 Qayta tekshirish','callback_data':'check_subscription'}]]}})
        return False
    if not missing:
        with _prompt_lock:
            _prompts.pop(chat_id,None)
        return True
    rows=[[{'text':'📢 '+channel,'url':'https://t.me/'+channel[1:]}] for channel in missing]
    rows.append([{'text':'✅ Obuna bo‘ldim — tekshirish','callback_data':'check_subscription'}])
    show_subscription(send,callback_message,{'chat_id':chat_id,'text':'🔒 Majburiy obuna\n\nBotdan foydalanish uchun quyidagi kanallarga a’zo bo‘ling. So‘ng tekshirish tugmasini bosing.',
         'reply_markup':{'inline_keyboard':rows}})
    return False

def handle(update,send,owner=None):
    if 'pre_checkout_query' in update:
        premium.precheckout(update['pre_checkout_query'],send)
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
        if chat.get('type')!='private' or not user_id or (owner and user_id!=owner):
            return
        value=callback.get('data','')
        if not subscription_gate(chat['id'],user_id,send,msg): return
        if value=='check_subscription':
            try:
                send('editMessageText',{'chat_id':chat['id'],'message_id':msg['message_id'],'text':'✅ Obuna tasdiqlandi.'})
            except TelegramError:
                pass
            text,markup=main_menu(user_id)
            send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':markup})
            return
        if value=='noop': return
        gm=re.fullmatch(r'ginvoice:([01]):(\d{1,24}):(\d{1,6})',value)
        if gm:
            premium.gift_invoice(chat['id'],user_id,gm[2],gm[1]=='1',int(gm[3]),send)
            return
        gm=re.fullmatch(r'gplan:([01]):(\d{1,24})',value)
        gp=re.fullmatch(r'gpage:([01]):(\d{1,4})',value)
        if gm or gp or value in ('gift','nft'):
            if gm:
                text,markup=premium.gift_plan(send,gm[2],gm[1]=='1')
            elif gp:
                text,markup=premium.gift_page(send,gp[1]=='1',int(gp[2]))
            else:
                text,markup=premium.gift_page(send,value=='nft')
            try:
                send('editMessageText',{'chat_id':chat['id'],'message_id':msg['message_id'],'text':text,'reply_markup':markup})
            except TelegramError:
                send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':markup})
            return
        match=re.fullmatch(r'premium_invoice:(3|6|12):(\d{1,6})',value)
        if match:
            premium.invoice(chat['id'],user_id,int(match[1]),int(match[2]),send)
            return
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
    if command in ('/paysupport','/terms'):
        if command=='/paysupport':
            text,markup=view('paysupport',chat['id'],user_id)
            send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':markup})
        else:
            send('sendMessage',{'chat_id':chat['id'],'text':premium.TERMS})
        return
    if not subscription_gate(chat['id'],user_id,send): return
    if command=='/testotp':
        send('sendMessage',{'chat_id':chat['id'],'text':demo_code()})
        return
    if command=='/smstest':
        sms_test.start(chat['id'],user_id,send)
        return
    screens={'/private':'private_sms','/number':'servers','/mynumbers':'private_sms','/orders':'orders','/account':'account','/help':'guide','/otp':'guide','/support':'support','/premium':'premium','/stars':'stars','/gift':'gift','/nft':'nft'}
    selection=KEY_VIEWS.get(msg['text'].strip(),screens.get(command,'services'))
    if selection in ('gift','nft'):
        text,markup=premium.gift_page(send,selection=='nft')
    else:
        text,markup=view(selection,chat['id'],user_id)
    send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':markup})
