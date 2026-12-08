"""HTTPS webhook entry point for the country directory bot."""
import hmac
import json
import os
import re
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
import bot
import sms_test
import banner
import premium
import shop_selftest

def main():
    # Isolated mocks only: this checks checkout logic without Telegram calls or spending.
    print(shop_selftest.run(),flush=True)
    token = os.environ.get('TELEGRAM_BOT_TOKEN','').strip()
    if token and not re.fullmatch(r'\d+:[A-Za-z0-9_-]+',token):
        raise SystemExit('Invalid TELEGRAM_BOT_TOKEN.')
    base = (os.environ.get('PUBLIC_BASE_URL') or os.environ.get('RENDER_EXTERNAL_URL') or '').rstrip('/')
    secret = os.environ.get('TELEGRAM_WEBHOOK_SECRET') or secrets.token_urlsafe(32)
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,256}',secret):
        raise SystemExit('Invalid TELEGRAM_WEBHOOK_SECRET.')
    owner_raw = os.environ.get('TELEGRAM_OWNER_ID','').strip()
    if owner_raw and not owner_raw.isdecimal():
        raise SystemExit('TELEGRAM_OWNER_ID must be numeric.')
    owner = int(owner_raw) if owner_raw else None

    def send(method,payload=None):
        return bot.request(token,method,payload)

    class Handler(BaseHTTPRequestHandler):
        def reply(self,status,body=b'',content_type='text/plain; charset=utf-8'):
            self.send_response(status)
            self.send_header('Content-Type',content_type)
            self.send_header('Content-Length',str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def log_message(self,fmt,*args):
            pass
        def do_GET(self):
            if self.path in ('/','/healthz'):
                self.reply(200,b'Country directory service running.\n' if token else b'Service running. Bot token not configured.\n')
            elif self.path in ('/banner.png','/banner-abdullokh-davlatbek-v2.png'): self.reply(200,banner.png(),'image/png')
            else: self.reply(404)
        def receive_sms_test(self):
            if not token or not sms_test.ready(): return self.reply(503)
            if self.headers.get_content_type() != 'application/x-www-form-urlencoded': return self.reply(415)
            try:
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<=32768: return self.reply(400)
                status=sms_test.inbound(self.rfile.read(n), self.headers.get('X-Twilio-Signature',''), base+sms_test.PATH, send)
            except (ValueError,TypeError):
                return self.reply(400)
            except bot.TelegramError:
                return self.reply(502)
            if status==200:
                return self.reply(200,b'<Response></Response>','application/xml; charset=utf-8')
            return self.reply(status)
        def do_POST(self):
            if self.path==sms_test.PATH: return self.receive_sms_test()
            if self.path!='/telegram': return self.reply(404)
            if not token: return self.reply(503)
            supplied=self.headers.get('X-Telegram-Bot-Api-Secret-Token','')
            if not hmac.compare_digest(supplied.encode(),secret.encode()):
                return self.reply(403)
            try:
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<=1048576: return self.reply(400)
                update=json.loads(self.rfile.read(n))
                if not isinstance(update,dict): return self.reply(400)
                bot.handle(update,send,owner)
            except (ValueError,KeyError,TypeError):
                return self.reply(400)
            except bot.TelegramError:
                return self.reply(502)
            except Exception as error:
                # Log only the exception class; no private update payload or credentials.
                print('Webhook processing failed: '+type(error).__name__,flush=True)
                return self.reply(503)
            self.reply(200,b'ok')

    server=ThreadingHTTPServer(('0.0.0.0',int(os.environ.get('PORT','8000'))),Handler)
    try:
        if token:
            if urlparse(base).scheme!='https' or not urlparse(base).netloc:
                raise SystemExit('Set PUBLIC_BASE_URL to your HTTPS service URL.')
            identity=send('getMe')
            bot.prepare_join_links(send,identity['id'])
            # Read-only diagnostics; do not create invoices or spend Stars at startup.
            print(sms_test.telnyx_status(),flush=True)
            print('Shop ledger: '+premium.store_health(),flush=True)
            try:
                balance=send('getMyStarBalance',{}).get('amount')
                print('Shop funding: '+str(balance if isinstance(balance,int) else 'unverified')+' Stars',flush=True)
            except bot.TelegramError:
                print('Shop funding: could not verify Stars balance',flush=True)
            try:
                desired_name='Abdullokh × Davlatbek'
                desired_description='Premium, Stars, sovg‘alar va SMM xizmatlari.'
                if send('getMyName',{}).get('name')!=desired_name:
                    send('setMyName',{'name':desired_name})
                if send('getMyShortDescription',{}).get('short_description')!=desired_description:
                    send('setMyShortDescription',{'short_description':desired_description})
            except bot.TelegramError as error:
                print('Brand update failed: '+str(error),flush=True)
            # Keep chat history intact; disable the private-chat topic interface.
            if identity.get('has_topics_enabled'):
                try:
                    send('setMySettings', {'has_topics_enabled': False})
                    print('Private-chat topic mode disabled.', flush=True)
                except bot.TelegramError as error:
                    print('Topic settings could not be changed: '+str(error), flush=True)
            try:
                commands = [
                    {'command':'start','description':'Asosiy menyu'},
                    {'command':'number','description':'Shaxsiy raqamlar'},
                    {'command':'orders','description':'Buyurtmalarim'},
                    {'command':'account','description':'Mening hisobim'},
                    {'command':'help','description':'Qo‘llanma'},
                    {'command':'premium','description':'Telegram Premium'},
                    {'command':'stars','description':'Telegram Stars'},
                    {'command':'gift','description':'Telegram Gift'},
                    {'command':'nft','description':'Kolleksion sovg‘alar'},
                    {'command':'business','description':'Business ulanishi'},
                    {'command':'mycollectibles','description':'Shaxsiy kolleksion sovg‘alar'},
                    {'command':'nftinfo','description':'NFT ma’lumoti'},
                    {'command':'paymentstatus','description':'To‘lov va Stars holati'},
                    {'command':'paysupport','description':'To‘lov yordami'},
                    {'command':'terms','description':'Xarid shartlari'},
                    {'command':'smm','description':'SMM xizmatlari'},
                    {'command':'channel','description':'Rasmiy kanal'},
                    {'command':'id','description':'Telegram ID'},
                ]
                send('setMyCommands', {'commands':commands})
                send('setMyCommands', {'commands':commands,'scope':{'type':'all_private_chats'}})
                print('Bot command menu updated.', flush=True)
            except bot.TelegramError as error:
                print('Command menu could not be updated: '+str(error), flush=True)
            send('setWebhook',{'url':base+'/telegram','secret_token':secret,'allowed_updates':['message','callback_query','pre_checkout_query','business_connection']})
            print('Webhook configured for @'+identity.get('username','bot'),flush=True)
        else:
            print('Waiting for a new TELEGRAM_BOT_TOKEN in environment.',flush=True)
        server.serve_forever()
    except bot.TelegramError as error:
        raise SystemExit(str(error)) from None
    finally:
        server.server_close()

if __name__=='__main__':
    main()
