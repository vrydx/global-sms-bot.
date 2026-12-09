import time
"""HTTPS webhook entry point for the digital services shop."""
import hmac
import json
import os
import re
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, quote
from urllib.error import HTTPError
import bot
import banner
import premium
import shop_selftest
import ton_market
import stars_resale
import game_checkout
import tgtools
import threading

def hamyon_verify_once():
    """Operator-requested, short-lived unpaid diagnostic only; no delivery or card charge."""
    import urllib.request
    import urllib.error
    import urllib.parse
    from decimal import Decimal
    if os.getenv('HAMYON_PAYMENTS_ENABLED')!='0':
        return
    nonce=os.getenv('HAMYON_VERIFY_NONCE','')
    deadline=os.getenv('HAMYON_VERIFY_UNTIL','')
    if not re.fullmatch(r'[a-f0-9]{16}',nonce) or not deadline.isdecimal():
        return
    now=time.time()
    if not now<int(deadline)<=now+600:
        return
    shop=os.getenv('HAMYON_SHOP_ID','')
    key=os.getenv('HAMYON_SHOP_KEY','')
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',shop) or not key:
        print('HamyonAPI verification: credentials missing',flush=True)
        return
    # One request per verification nonce in this running instance; never retry creation.
    try:
        fd=os.open('/tmp/hamyon-verify-'+nonce,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        os.close(fd)
    except FileExistsError:
        return
    except OSError:
        print('HamyonAPI verification: one-shot guard unavailable',flush=True)
        return
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):
            return None
    opener=urllib.request.build_opener(NoRedirect())
    def call(path,payload=None):
        req=urllib.request.Request('https://hamyon-api.uz'+path,
            data=None if payload is None else json.dumps(payload).encode(),
            headers={'Accept':'application/json','Content-Type':'application/json'},
            method='GET' if payload is None else 'POST')
        try:
            with opener.open(req,timeout=6) as response:
                raw=response.read(65537)
        except urllib.error.HTTPError as error:
            raw=error.read(65537)
            if len(raw)>65536: raise ValueError('Response too large')
            try:
                data=json.loads(raw)
            except Exception:
                raise error
            if isinstance(data,dict):
                return data,error.code
            raise error
        if len(raw)>65536: raise ValueError('Response too large')
        data=json.loads(raw)
        if not isinstance(data,dict): raise ValueError('Response schema invalid')
        return data,200
    def classify(data):
        # Never print arbitrary provider messages, keys, IDs or card numbers.
        parts=[data.get(k) for k in ('error','message','detail','code','status')]
        value=' '.join(str(p)[:500] for p in parts if p is not None).lower()
        if re.search(r'invalid.{0,20}(key|shop)|shop.{0,20}(invalid|not found)|unauthor|wrong.{0,20}key|kalit|неверн.{0,20}ключ',value):
            return 'shop credentials rejected'
        if re.search(r'card|karta|session|sessiya|telegram|карта|карт|сессия',value):
            return 'card or Telegram session not ready'
        if re.search(r'subscri|tarif|limit|quota|obuna|inactive|faol|expired',value):
            return 'shop inactive or limit reached'
        if re.search(r'amount|summa|сумм',value):
            return 'test amount rejected'
        return 'provider did not confirm payment request'
    creds={'shop_id':shop,'shop_key':key}
    # A deliberately unpublished amount; no bank transfer or charge is initiated.
    amount=10137
    try:
        result,http=call('/payment/create',{**creds,'amount':amount,'order_id':'verification-'+nonce})
        data=result.get('data') if isinstance(result.get('data'),dict) else result
        pid=data.get('payment_id')
        if isinstance(pid,int) and not isinstance(pid,bool): pid=str(pid)
        if not isinstance(pid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',pid):
            print('HamyonAPI verification: HTTP '+str(http)+'; '+classify(result),flush=True)
            return
        if http!=200 or result.get('success') is False or result.get('ok') is False or data.get('status') in ('error','failed'):
            print('HamyonAPI verification: payment response ambiguous; no fulfillment attempted',flush=True)
        else:
            print('HamyonAPI verification: authenticated; unpaid diagnostic request created',flush=True)
        # Cancel immediately; do not expose the payment details or send payment instructions.
        try:
            cancelled,code=call('/payment/cancel',{**creds,'payment_id':pid})
            nested=cancelled.get('data') if isinstance(cancelled.get('data'),dict) else cancelled
            confirmed=nested.get('status') in ('cancel','cancelled','canceled')
            if not confirmed:
                state,code=call('/payment/status?'+urllib.parse.urlencode({'payment_id':pid}))
                state=state.get('data') if isinstance(state.get('data'),dict) else state
                confirmed=state.get('status') in ('cancel','cancelled','canceled')
            print('HamyonAPI verification: cancellation '+('confirmed' if confirmed else 'not confirmed; unpaid request expires per provider policy'),flush=True)
        except Exception as error:
            print('HamyonAPI verification: cancellation unconfirmed ('+type(error).__name__+'); no transfer requested',flush=True)
    except Exception as error:
        print('HamyonAPI verification: unavailable ('+type(error).__name__+'; HTTP '+str(getattr(error,'code','unknown'))+')',flush=True)


def main():
    # Isolated mocks only: this checks checkout logic without Telegram calls or spending.
    print(shop_selftest.run(),flush=True)
    print(game_checkout.selftest(),flush=True)
    print(tgtools.selftest(),flush=True)
    print(bot.ui_selftest(),flush=True)
    hamyon_verify_once()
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
            try:
                self.wfile.write(body)
            except (BrokenPipeError,ConnectionResetError):
                pass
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
                msg=update.get('message')
                if isinstance(msg,dict) and isinstance(msg.get('text'),str) and msg['text'].split(maxsplit=1)[:1]==['/start']:
                    print('Shop webhook: /start processed',flush=True)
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
            try:
                _,sticker_kind=bot.welcome_sticker_choice(send)
                print('Welcome sticker: '+sticker_kind,flush=True)
            except Exception:
                print('Welcome sticker: unavailable',flush=True)
            if str(identity.get('username','')).casefold()!='fhjjkobot':
                raise SystemExit('Unexpected bot identity; refusing to change webhook.')
            expected_webhook=base+'/telegram'
            try:
                previous=send('getWebhookInfo',{})
                current=previous.get('url','')
                if current==expected_webhook:
                    print('Webhook ownership: already points to this shop',flush=True)
                elif not current:
                    print('Webhook ownership: missing (may be polling elsewhere)',flush=True)
                else:
                    print('Webhook ownership: previously pointed elsewhere',flush=True)
                print('Webhook prior pending updates: '+str(previous.get('pending_update_count','unknown')),flush=True)
            except Exception as error:
                print('Webhook ownership check failed: '+type(error).__name__,flush=True)
            # This shop does not provide music, inline search or inline media.
            # Disable Telegram's inline mode and verify the resulting identity.
            try:
                if identity.get('supports_inline_queries') is True:
                    if send('setMySettings',{'supports_inline_queries':False}) is not True:
                        raise RuntimeError('Inline settings rejected')
                inline=send('getMe',{}).get('supports_inline_queries')
                print('Shop inline mode: '+('disabled' if inline is False or inline is None else 'still enabled'),flush=True)
            except Exception as error:
                print('Shop inline mode: could not disable ('+type(error).__name__+'); use BotFather',flush=True)
            bot.prepare_join_links(send,identity['id'])
            # Read-only diagnostics; do not create invoices or spend Stars at startup.
            print('Shop ledger: '+premium.store_health(),flush=True)
            try:
                print('Game ledger probe: '+str(premium.bridge('game_probe').get('ok') is True),flush=True)
            except Exception as error:
                print('Game ledger probe unavailable: '+type(error).__name__,flush=True)
            print(ton_market.health(),flush=True)
            print(stars_resale.health(),flush=True)
            print(tgtools.health(),flush=True)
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
                    games=bot.game_catalog(bot.yupay_get('/catalog',yupay_key))
                    print('Game-only catalog: '+str(len(games))+' brands and '+str(sum(len(entry[2]) for entry in games.values()))+' listings',flush=True)
                    for label,slug,items in sorted(games.values(),key=lambda entry:entry[1]):
                        if any(slug==prefix or slug.startswith(prefix+'-') for prefix in ('pubg','mobile-legends','mlbb','free-fire','garena-free-fire')):
                            print('Game catalog: '+slug+'; '+str(len(items))+' packages',flush=True)
                    print('Game catalog: Amazon excluded='+str(not any('amazon' in entry[1] for entry in games.values())),flush=True)
                    eligible=game_checkout.eligible(bot.yupay_get('/catalog',yupay_key))
                    print('Game checkout eligible packages: '+str(len(eligible)),flush=True)
                    if eligible:
                        costs=[bot.Decimal(item['expected_usd']) for item in eligible.values() if item['brand'].startswith('pubg-mobile')]
                        if costs: print('PUBG eligible minimum wholesale USD: '+str(min(costs)),flush=True)
                    # Safe authenticated order-status lookup: unique, never submitted ID. No charge.
                    # The provider requires percent-encoding of the merchant order ID in the URL.
                    try:
                        lookup_id='game:'+secrets.token_urlsafe(24)
                        game_checkout.api('/orders/'+quote(lookup_id,safe=''))
                        print('YuPay order-status probe: unexpected existing order; not submitted',flush=True)
                    except Exception as error:
                        status=getattr(error,'code',None)
                        reason='unknown'
                        if isinstance(error,HTTPError):
                            try:
                                raw=error.read(8193)
                                problem=json.loads(raw) if len(raw)<=8192 else None
                                code=problem.get('code') if isinstance(problem,dict) else None
                                if code in ('order_not_found','merchant_frozen','ip_not_allowed','invalid_credentials','missing_credentials','stale_timestamp','invalid_request'):
                                    reason=code
                            except (ValueError,TypeError,OSError):
                                pass
                            finally:
                                error.close()
                        verified=status==404 and reason=='order_not_found'
                        print('YuPay order-status probe: '+('verified (order_not_found)' if verified else 'unconfirmed HTTP '+str(status or 'unknown')+'; code='+reason),flush=True)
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
                    {'command':'tonwallet','description':'Tonkeeper ochiq hamyon balansi'},
                    {'command':'tokens','description':'TON tokenlari balansi'},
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
                    {'command':'gameorders','description':'Donat buyurtmalari'},
                ]
                send('setMyCommands', {'commands':commands})
                send('setMyCommands', {'commands':commands,'scope':{'type':'all_private_chats'}})
                print('Bot command menu updated.', flush=True)
            except bot.TelegramError as error:
                print('Command menu could not be updated: '+str(error), flush=True)
            configured=send('setWebhook',{'url':expected_webhook,'secret_token':secret,'drop_pending_updates':False,'allowed_updates':['message','callback_query','pre_checkout_query','business_connection']})
            actual=send('getWebhookInfo',{})
            if configured is not True or actual.get('url')!=expected_webhook:
                raise SystemExit('Webhook ownership not confirmed.')
            print('Webhook configured for @'+identity.get('username','bot'),flush=True)
            print('Webhook verification: exact shop URL confirmed; pending='+str(actual.get('pending_update_count','unknown')),flush=True)
            threading.Thread(target=game_checkout.worker,args=(send,),daemon=True,name='game-reconciliation').start()
            print('Game reconciliation worker started; purchases require authorization and funded order',flush=True)
        else:
            print('Waiting for a new TELEGRAM_BOT_TOKEN in environment.',flush=True)
        server.serve_forever()
    except bot.TelegramError as error:
        raise SystemExit(str(error)) from None
    finally:
        server.server_close()

if __name__=='__main__':
    main()
