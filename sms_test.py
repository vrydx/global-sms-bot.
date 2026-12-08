"""Private, opt-in SMS transport test. Never relays arbitrary SMS or account OTPs."""
import base64
import hashlib
import hmac
import json
import urllib.request
import urllib.error
import os
import re
import secrets
import threading
import time
from urllib.parse import parse_qsl, urlencode

_LOCK = threading.Lock()
_PENDING = None
PATH = '/sms-test/inbound'
E164 = re.compile(r'\+[1-9]\d{6,14}\Z')

def config():
    owner = os.environ.get('TELEGRAM_OWNER_ID', '').strip()
    account = os.environ.get('TWILIO_ACCOUNT_SID', '').strip()
    token = os.environ.get('TWILIO_AUTH_TOKEN', '').strip()
    sender = os.environ.get('SMS_TEST_FROM', '').strip()
    receiver = os.environ.get('TWILIO_TEST_NUMBER', '').strip()
    if not (owner.isascii() and owner.isdecimal() and int(owner)>0 and
            re.fullmatch(r'AC[0-9a-fA-F]{32}', account) and token and
            E164.fullmatch(sender) and E164.fullmatch(receiver) and sender != receiver):
        return None
    return (int(owner), account, token, sender, receiver)

def ready():
    return config() is not None

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def owned_number(cfg):
    # Read-only, exact-number inventory check. Never purchases numbers, reads
    # message history, or forwards third-party verification messages.
    _, account, token, _, receiver=cfg
    url='https://api.twilio.com/2010-04-01/Accounts/'+account+'/IncomingPhoneNumbers.json?'+urlencode({'PhoneNumber':receiver,'PageSize':20})
    credential=base64.b64encode((account+':'+token).encode()).decode('ascii')
    request=urllib.request.Request(url,headers={'Authorization':'Basic '+credential,'Accept':'application/json'},method='GET')
    try:
        with urllib.request.build_opener(_NoRedirect()).open(request,timeout=6) as response:
            raw=response.read(262145)
        if len(raw)>262144:
            return False
        data=json.loads(raw)
        if not isinstance(data,dict):
            return False
        return any(isinstance(n,dict) and n.get('account_sid')==account and n.get('phone_number')==receiver and isinstance(n.get('capabilities'),dict) and n['capabilities'].get('sms') is True for n in data.get('incoming_phone_numbers',[]))
    except (OSError,ValueError,TypeError):
        return False

def status(chat_id,user_id,send):
    cfg=config()
    if not cfg or chat_id!=user_id or cfg[0]!=user_id:
        return send('sendMessage',{'chat_id':chat_id,'text':'Shaxsiy SMS tekshiruvi egasi uchun sozlanadi. Hozir raqam tasdiqlanmagan yoki sizga biriktirilmagan. Pul olinmaydi.'})
    verified=owned_number(cfg)
    return send('sendMessage',{'chat_id':chat_id,'text':('✅ Twilio hisobingizdagi SMS raqami tasdiqlandi. SMS yetkazilishini sinash mumkin.' if verified else 'Raqam egaligi yoki SMS imkoniyati tasdiqlanmadi. Twilio hisobingizni tekshiring. Pul olinmadi.')})

def start(chat_id, user_id, send):
    global _PENDING
    cfg = config()
    if not cfg:
        send('sendMessage', {'chat_id':chat_id, 'text':'Shaxsiy SMS sinovi sozlanmagan. O‘zingizga tegishli provayder hisobi va raqam kerak. Pul olinmaydi.'})
        return
    owner, _, _, sender, receiver = cfg
    if chat_id != owner or user_id != owner:
        send('sendMessage', {'chat_id':chat_id, 'text':'Shaxsiy SMS sinovidan faqat raqam egasi foydalanishi mumkin.'})
        return
    if not owned_number(cfg):
        send('sendMessage', {'chat_id':chat_id,'text':'Raqam egaligi tasdiqlanmadi. Twilio hisobingizdagi SMS raqamini tekshiring. Pul olinmadi.'})
        return
    code = f'{secrets.randbelow(1000000):06d}'
    body = 'APP SMS TEST '+secrets.token_hex(12)+' '+code
    with _LOCK:
        _PENDING = (time.monotonic()+600, body, code)
    send('sendMessage', {'chat_id':owner,'text':'Shaxsiy SMS sinovi\n\nQuyidagi maxsus sinov matnini tasdiqlangan telefoningizdan ushbu raqamga yuboring: '+receiver+' (10 daqiqa ichida):\n\n'+body+'\n\nBu bot yaratgan sinov kodi. Boshqa akkauntlarni tasdiqlamaydi.'})

def inbound(raw, signature, url, send):
    global _PENDING
    cfg = config()
    if cfg is None:
        return 503
    owner, account, token, sender, receiver = cfg
    try:
        pairs = parse_qsl(raw.decode('utf-8'), keep_blank_values=True, strict_parsing=True, max_num_fields=100)
        fields = dict(pairs)
        if len(pairs) != len(fields):
            return 400
        signed = url+''.join(k+fields[k] for k in sorted(fields))
        expected = base64.b64encode(hmac.new(token.encode(), signed.encode(), hashlib.sha1).digest()).decode('ascii')
        if not hmac.compare_digest(expected.encode(), signature.encode()):
            return 403
    except (ValueError, UnicodeError):
        return 400
    if (fields.get('AccountSid') != account or fields.get('From') != sender or
            fields.get('To') != receiver or fields.get('NumMedia', '0') != '0'):
        return 200
    with _LOCK:
        if _PENDING is None:
            return 200
        expiry, challenge, code = _PENDING
        if time.monotonic()>expiry:
            _PENDING = None
            return 200
        if not hmac.compare_digest(fields.get('Body','').encode(), challenge.encode()):
            return 200
        _PENDING = None
    send('sendMessage', {'chat_id':owner, 'text':'✅ Shaxsiy SMS sinovi muvaffaqiyatli.\n\nSinov kodi: '+code+'\n\nSMS yetkazilishi tasdiqlandi. Bu sun’iy test kodi, akkaunt OTPsi emas.'})
    return 200


# Telnyx diagnostics are read-only. No number ordering, message retrieval,
# forwarding, account verification, or charges are supported here.
def telnyx_status():
    key=os.getenv('TELNYX_API_KEY','').strip()
    if not key:
        return 'Telnyx: API sozlanmagan'
    if not re.fullmatch(r'[A-Za-z0-9_-]{20,200}',key):
        return 'Telnyx: API kaliti formati noto‘g‘ri'
    req=urllib.request.Request('https://api.telnyx.com/v2/balance',
        headers={'Authorization':'Bearer '+key,'Accept':'application/json'},method='GET')
    try:
        with urllib.request.build_opener(_NoRedirect()).open(req,timeout=5) as res:
            raw=res.read(65537)
        if len(raw)>65536:
            return 'Telnyx: javob tekshirilmadi'
        data=json.loads(raw).get('data')
        if not isinstance(data,dict) or data.get('record_type')!='balance':
            return 'Telnyx: javob tekshirilmadi'
        return 'Telnyx: API ulanishi tasdiqlandi (faqat o‘qish)'
    except urllib.error.HTTPError as error:
        return 'Telnyx: API ruxsati rad etildi' if error.code in (401,403) else 'Telnyx: API javob bermadi'
    except (OSError,ValueError,TypeError,AttributeError):
        return 'Telnyx: ulanish tasdiqlanmadi'
