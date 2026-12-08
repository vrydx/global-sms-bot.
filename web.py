import time
"""HTTPS webhook entry point for the digital services shop."""
import hmac
import json
import os
import re
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
import bot
import banner
import premium
import shop_selftest
import ton_market
import stars_resale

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
                self.reply(200,b'Digital services shop running.\n' if token else b'Service running. Bot token not configured.\n')
            elif self.path in ('/banner.png','/banner-abdullokh-davlatbek-v2.png'): self.reply(200,banner.png(),'image/png')
            else: self.reply(404)
        def do_POST(self):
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
            print('Shop ledger: '+premium.store_health(),flush=True)
            print(ton_market.health(),flush=True)
            print(stars_resale.health(),flush=True)
            # Partner API startup probe: GET market quotes only; no trading or spending.
            partner_key=os.getenv('NFT_PROVIDER_API_KEY','').strip()
            if partner_key:
                try:
                    rate,items=bot._portals_quotes(partner_key)
                    print('Portals API: authenticated; read-only listing sample: '+str(len(items))+' eligible NFTs',flush=True)
                    try:
                        time.sleep(1.1)
                        wallet=bot._portals_private_read('/users/wallets/',partner_key)
                        deposit=bot.nft_decimal(wallet.get('balance'),bot.Decimal(0),bot.Decimal('100000000000'))
                        print('Portals readiness: GRAM deposit '+str(deposit),flush=True)
                    except Exception as error:
                        print('Portals readiness: unavailable ('+type(error).__name__+')',flush=True)
                except Exception as error:
                    print('Portals API: verification failed ('+type(error).__name__+'; HTTP '+str(getattr(error,'code','unknown'))+')',flush=True)
            else:
                print('Portals API: not configured',flush=True)
            # StarsAPI provider verification: documented pricing endpoint, no purchase.
            fragment_key=bot.fragment_key()
            if fragment_key:
                try:
                    result=bot.fragment_api('/premium/pricing',{'months':3},fragment_key)
                    if result.get('months')!=3 or not isinstance(result.get('total'),dict):
                        raise ValueError('Unexpected premium pricing response')
                    cost=bot.nft_decimal(result['total'].get('usd'),bot.Decimal('0.000001'),bot.Decimal(1000000))
                    print('StarsAPI: authenticated; Premium 3-month quote verified; USD '+str(cost),flush=True)
                    try:
                        star_quote=bot.fragment_api('/stars/pricing',{'amount':100},fragment_key)
                        if star_quote.get('amount')!=100 or not isinstance(star_quote.get('total'),dict):
                            raise ValueError('Unexpected Stars quote')
                        star_cost=bot.nft_decimal(star_quote['total'].get('usd'),bot.Decimal('0.000001'),bot.Decimal(1000000))
                        print('StarsAPI: 100 Stars quote verified; USD '+str(star_cost),flush=True)
                    except Exception as error:
                        print('StarsAPI Stars quote: verification failed ('+type(error).__name__+')',flush=True)
                    try:
                        capacity=bot.fragment_api('/wallet/calculate',None,fragment_key)
                        maximum=(capacity.get('stars') or {}).get('max_amount')
                        packages=(capacity.get('premium') or {}).get('packages')
                        gas=capacity.get('gas_ok')
                        if type(maximum) is not int or maximum<0 or not isinstance(packages,list) or type(gas) is not bool:
                            raise ValueError('Capacity schema invalid')
                        print('StarsAPI readiness: max_stars='+str(maximum)+'; gas_ok='+str(gas)+'; funded_premium_packages='+str(len(packages)),flush=True)
                    except Exception as error:
                        print('StarsAPI readiness: unavailable ('+type(error).__name__+')',flush=True)
                except Exception as error:
                    print('StarsAPI: verification failed ('+type(error).__name__+'; HTTP '+str(getattr(error,'code','unknown'))+')',flush=True)
            else:
                print('StarsAPI: not configured',flush=True)
            # YuPay: read-only authentication and UC catalog check.
            yupay_key=bot.yupay_key()
            if yupay_key:
                try:
                    profile=bot.yupay_get('/me',yupay_key)
                    print('YuPay: authenticated',flush=True)
                    try:
                        deposit=bot.nft_decimal(profile.get('balance_usd'),bot.Decimal(0),bot.Decimal('100000000000'))
                        status=profile.get('status')
                        print('YuPay readiness: USD deposit '+str(deposit)+'; active='+str(status=='active'),flush=True)
                    except Exception as error:
                        print('YuPay readiness: unavailable ('+type(error).__name__+')',flush=True)
                    catalog=bot.yupay_catalog(bot.yupay_get('/catalog',yupay_key))
                    print('YuPay: verified '+str(len(catalog))+' brands and '+str(sum(len(entry[2]) for entry in catalog.values()))+' eligible listings',flush=True)
                    telegram=[entry for entry in catalog.values() if 'telegram' in (entry[0]+' '+entry[1]).casefold()]
                    print('YuPay: Telegram catalog '+str(len(telegram))+' brands, '+str(sum(len(entry[2]) for entry in telegram))+' eligible listings',flush=True)
                except Exception as error:
                    reason=str(error) if type(error) is ValueError and str(error) in ('YUPAY_TOO_LARGE','YUPAY_INVALID_JSON','YUPAY_INVALID_OBJECT','YUPAY_BRANDS_MISSING') else type(error).__name__
                    print('YuPay: verification failed ('+reason+'; HTTP '+str(getattr(error,'code','unknown'))+')',flush=True)
            else:
                print('YuPay: not configured',flush=True)
            # Confirm official collectible preview metadata without sending a message
            # or using a personal account, payment, or application API credentials.
            try:
                preview_items=stars_resale.catalog()
                target=next((x for x in preview_items if x['name'].lower()=='scared cat'),None)
                if target is None and preview_items:
                    target=preview_items[0]
                sample=stars_resale.official_preview(target,send) if target else None
                print('Stars resale preview: '+('official Telegram sticker verified' if sample else 'official preview unavailable'),flush=True)
            except Exception as error:
                print('Stars resale preview check failed: '+type(error).__name__,flush=True)
            # Read-only, aggregate catalog health. Never send a gift in a startup probe.
            try:
                catalog= premium.gift_catalog(send,False)
                upgrade_prices=[premium.sale_price(item[0]+item[2]['upgrade_star_count'])
                                for item in catalog.values()
                                if isinstance(item[2].get('upgrade_star_count'),int)
                                and item[2]['upgrade_star_count']>0]
                print('Shop catalog: '+str(len(catalog))+' Gifts; '+str(len(upgrade_prices))+
                      ' upgradable; minimum upgrade-included price: '+
                      (str(min(upgrade_prices))+' Stars' if upgrade_prices else 'unavailable'),flush=True)
            except Exception as error:
                print('Shop catalog check failed: '+type(error).__name__,flush=True)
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
                    {'command':'fragment','description':'Fragment Market'},
                    {'command':'usernames','description':'Username Market'},
                    {'command':'numbers','description':'Collectible +888'},
                    {'command':'donat','description':'Barcha o‘yinlar — Donat Market'},
                    {'command':'profile','description':'Mening profilim'},
                    {'command':'wallet','description':'Hamyon va xaridlar'},
                    {'command':'deposit','description':'Admin depozitlari'},
                    {'command':'stars','description':'Rasmiy Stars olish'},
                    {'command':'orders','description':'Buyurtmalarim'},
                    {'command':'account','description':'Mening hisobim'},
                    {'command':'help','description':'Qo‘llanma'},
                    {'command':'premium','description':'Telegram Premium'},
                    {'command':'trader','description':'NFT Trader'},
                    {'command':'earn','description':'Earn GRAM / Staking'},
                    {'command':'gift','description':'Telegram Gift'},
                    {'command':'nft','description':'Kolleksion sovg‘alar'},
                    {'command':'business','description':'Business ulanishi'},
                    {'command':'mycollectibles','description':'Shaxsiy kolleksion sovg‘alar'},
                    {'command':'nftinfo','description':'NFT ma’lumoti'},
                    {'command':'pay','description':'To‘lovlar'},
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
