"""Uzbek-language bot for authorized private SMS transport testing."""
import json
import os
import secrets
import urllib.request
import urllib.error
import sms_test

def screen(text, rows=None):
    return text, {'inline_keyboard': rows or [[{'text':'⬅️ Asosiy menyu','callback_data':'services'}]]}

def main_menu(user_id):
    return screen(
        f'🏠 Asosiy menyu\n\n🆔 ID: {user_id}\n💰 To‘lov tizimi: ulanmagan\n\nKerakli bo‘limni tanlang.',
        [
            [{'text':'📱 Shaxsiy raqamlar','callback_data':'private_sms'}, {'text':'📋 Buyurtmalarim','callback_data':'orders'}],
            [{'text':'💳 Hisob to‘ldirish','callback_data':'billing'}, {'text':'👤 Mening hisobim','callback_data':'account'}],
            [{'text':'📚 Qo‘llanma','callback_data':'guide'}, {'text':'☎️ Murojaat','callback_data':'support'}]
        ])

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

def view(name,chat_id,user_id):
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
        if value=='private_test':
            sms_test.start(chat['id'],user_id,send)
            return
        if value=='demo_otp':
            send('sendMessage',{'chat_id':chat['id'],'text':demo_code()})
            return
        text,markup=view(value,chat['id'],user_id)
        send('editMessageText',{'chat_id':chat['id'],'message_id':msg['message_id'],'text':text,'reply_markup':markup})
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
    screens={'/private':'private_sms','/number':'private_sms','/mynumbers':'private_sms','/orders':'orders','/account':'account','/help':'guide','/otp':'guide','/support':'support'}
    text,markup=view(screens.get(command,'services'),chat['id'],user_id)
    send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':markup})
