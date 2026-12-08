"""Private, opt-in SMS transport test. Never relays arbitrary SMS or account OTPs."""
import base64
import hashlib
import hmac
import os
import re
import secrets
import threading
import time
from urllib.parse import parse_qsl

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

def start(chat_id, user_id, send):
    global _PENDING
    cfg = config()
    if not cfg:
        send('sendMessage', {'chat_id':chat_id, 'text':'Private SMS test is not configured. Set up your own SMS provider account and number first.'})
        return
    owner, _, _, sender, receiver = cfg
    if chat_id != owner or user_id != owner:
        send('sendMessage', {'chat_id':chat_id, 'text':'This private test is restricted to the configured owner.'})
        return
    code = f'{secrets.randbelow(1000000):06d}'
    body = 'APP SMS TEST '+secrets.token_hex(12)+' '+code
    with _LOCK:
        _PENDING = (time.monotonic()+600, body, code)
    send('sendMessage', {'chat_id':owner,'text':'Private SMS transport test\n\nSend the exact test text below from your approved test phone to '+receiver+' within 10 minutes:\n\n'+body+'\n\nThis test code was generated here. It cannot verify any third-party account.'})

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
    send('sendMessage', {'chat_id':owner, 'text':'Private test SMS received successfully.\n\nTest code: '+code+'\n\nTransport verified. This is a synthetic test code, not an account OTP.'})
    return 200
