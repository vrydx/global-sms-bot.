"""TGTools read-only adapter. Never purchases, transfers or requests deposits."""
import json
import os
import re
import socket
import ssl
import http.client
import ipaddress
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import urllib.error
import urllib.request
from decimal import Decimal, InvalidOperation

HOST='api.tg-tools.site'  # Current API host shown in the merchant's TGTools bot.
ROOT='https://'+HOST
_dns_lock=threading.Lock()
_dns_cache=None
ROUTES={'/api/wallet','/api/purchase/prices','/api/marketplace/collections?offset=0&limit=8'}
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def configured():
    return bool(re.fullmatch(r'tgt_[A-Za-z0-9_-]{16,256}',os.getenv('TGTOOLS_API_KEY','').strip()))

class DNSUnavailable(RuntimeError):
    pass

def public_addresses(data):
    if not isinstance(data,dict) or type(data.get('Status')) is not int:
        return 'invalid response',set()
    if data['Status']==3:
        return 'NXDOMAIN',set()
    if data['Status']!=0:
        return 'DNS status '+str(data['Status']),set()
    answers=data.get('Answer',[])
    if not isinstance(answers,list):
        return 'invalid answer',set()
    result=set()
    for row in answers:
        if not isinstance(row,dict) or row.get('type')!=1:
            continue
        try:
            addr=ipaddress.IPv4Address(row.get('data',''))
            if addr.is_global and not addr.is_multicast and not addr.is_reserved:
                result.add(str(addr))
        except (ValueError,TypeError):
            continue
    return ('A record found' if result else 'no public A record'),result

def dns_query(url):
    # Only public DNS queries; never attach the TGTools credential.
    try:
        req=urllib.request.Request(url,headers={'Accept':'application/dns-json'},method='GET')
        with urllib.request.build_opener(NoRedirect()).open(req,timeout=2.5) as response:
            raw=response.read(64001)
        if len(raw)>64000:
            return 'oversized response',set()
        return public_addresses(json.loads(raw))
    except Exception:
        return 'resolver unreachable',set()

def resolve_public():
    global _dns_cache
    with _dns_lock:
        now=time.monotonic()
        if _dns_cache and now<_dns_cache[0]:
            address,diagnosis=_dns_cache[1:]
        else:
            urls=['https://dns.google/resolve?name='+HOST+'&type=A',
                  'https://cloudflare-dns.com/dns-query?name='+HOST+'&type=A']
            with ThreadPoolExecutor(max_workers=2) as pool:
                (ga,gi),(ca,ci)=list(pool.map(dns_query,urls))
            shared=gi & ci
            address=sorted(shared)[0] if shared else None
            diagnosis='Google: '+ga+'; Cloudflare: '+ca
            if gi and ci and not shared:
                diagnosis+='; no matching public address'
            _dns_cache=(time.monotonic()+30,address,diagnosis)
        if not address:
            raise DNSUnavailable(diagnosis)
        return address

class VerifiedHTTPS(http.client.HTTPSConnection):
    def __init__(self,address):
        self.address=address
        super().__init__(HOST,443,timeout=4,context=ssl.create_default_context())
    def connect(self):
        # Keep the official hostname for SNI and certificate verification.
        raw=socket.create_connection((self.address,443),timeout=self.timeout)
        try:
            self.sock=self._context.wrap_socket(raw,server_hostname=HOST)
        except BaseException:
            raw.close()
            raise

def fallback_read(path,headers):
    address=resolve_public()
    conn=VerifiedHTTPS(address)
    try:
        conn.request('GET',path,headers=headers)
        with conn.getresponse() as response:
            if response.status!=200:
                raise urllib.error.HTTPError(ROOT+path,response.status,'Provider response',{},None)
            raw=response.read(500001)
        return raw
    finally:
        conn.close()

def read(path,authenticated=False):
    if path not in ROUTES or (path!='/api/purchase/prices' and not configured()):
        raise ValueError('TGTools route or configuration unavailable')
    headers={'Accept':'application/json','User-Agent':'DigitalMarketReadOnly/1.0'}
    if (path!='/api/purchase/prices' or authenticated) and configured():
        headers['X-Api-Key']=os.environ['TGTOOLS_API_KEY'].strip()
    req=urllib.request.Request(ROOT+path,headers=headers,method='GET')
    try:
        with urllib.request.build_opener(NoRedirect()).open(req,timeout=4) as response:
            raw=response.read(500001)
    except urllib.error.URLError as error:
        if not isinstance(error.reason,socket.gaierror):
            raise
        raw=fallback_read(path,headers)
    if len(raw)>500000:
        raise ValueError('Response too large')
    data=json.loads(raw,parse_float=Decimal)
    if not isinstance(data,dict):
        raise ValueError('Unexpected response')
    return data

def amount(value):
    if type(value) is bool or not isinstance(value,(int,str,Decimal)):
        raise ValueError('Invalid amount')
    try:
        n=Decimal(value)
    except InvalidOperation:
        raise ValueError('Invalid amount') from None
    if not n.is_finite() or not 0<=n<=Decimal('1000000000'):
        raise ValueError('Invalid amount')
    return n

class ResponseSchemaError(ValueError):
    pass

def schema_keys(raw,depth=0):
    # Diagnostic field names only: never log response values, credentials,
    # wallet addresses, deposit memos, or any free-form error text.
    if not isinstance(raw,dict) or depth>2:
        return ''
    fields=[]
    for key,value in list(raw.items())[:24]:
        if not isinstance(key,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,31}',key):
            continue
        if re.search(r'key|token|secret|address|memo|password|authorization',key,re.I):
            continue
        child=schema_keys(value,depth+1)
        fields.append(key+('('+child+')' if child else ''))
    return ','.join(fields)[:400]

def response_objects(raw):
    if not isinstance(raw,dict):
        raise ResponseSchemaError('expected object')
    if raw.get('success') is False or raw.get('ok') is False:
        raise ResponseSchemaError('provider rejected request; fields '+schema_keys(raw))
    yield raw
    for name in ('data','result'):
        nested=raw.get(name)
        if isinstance(nested,dict):
            if nested.get('success') is False or nested.get('ok') is False:
                raise ResponseSchemaError('provider rejected request; fields '+schema_keys(raw))
            yield nested

def field_amount(raw,keys):
    found=[amount(raw[k]) for k in keys if k in raw]
    if not found:
        return None
    if any(n!=found[0] for n in found):
        raise ResponseSchemaError('conflicting amount fields')
    return found[0]

def parse_wallet(raw):
    for obj in response_objects(raw):
        # Explicit TON field names or the documented legacy balance field.
        value=field_amount(obj,('balance','balanceTon','balance_ton','walletBalance','walletBalanceTon','availableBalanceTon','available_balance_ton'))
        if value is not None:
            currency=obj.get('currency','TON')
            if not isinstance(currency,str) or currency.upper()!='TON':
                raise ResponseSchemaError('unsupported wallet currency')
            return value
    raise ResponseSchemaError('wallet fields: '+schema_keys(raw))

def wallet():
    return parse_wallet(read('/api/wallet'))

PRICE_PRODUCTS=('stars_price','premium_3m','premium_6m','premium_12m')

def price_aliases(product,currency):
    suffix=currency.upper()
    if product=='stars_price':
        return (product+'_'+currency,'starsPrice'+suffix.title(),'starsPrice'+suffix)
    months=product.split('_')[1][:-1]
    return (product+'_'+currency,'premium'+months+'m'+suffix.title(),'premium'+months+'M'+suffix.title(),'premium'+months+'M'+suffix)

def price_status(raw):
    # Keep each product independent. Unavailable or zero never becomes a quote.
    best={}
    problems=[]
    for obj in response_objects(raw):
        candidate={}
        for product in PRICE_PRODUCTS:
            for currency in ('ton','usd'):
                key=product+'_'+currency
                aliases=price_aliases(product,currency)
                present=[k for k in aliases if k in obj]
                if not present:
                    continue
                try:
                    value=field_amount(obj,aliases)
                    if value is not None and value>0:
                        candidate[key]=value
                    else:
                        problems.append(key+': zero/unavailable')
                except (ValueError,TypeError):
                    kinds=','.join(sorted({type(obj[k]).__name__ for k in present}))
                    problems.append(key+': invalid '+kinds)
        # Don't combine contradictory objects or currencies into an invented quote.
        if (len({k.rsplit('_',1)[0] for k in candidate}),len(candidate))>(len({k.rsplit('_',1)[0] for k in best}),len(best)):
            best=candidate
    return best,('; '.join(problems[:8]) or 'fields '+schema_keys(raw))

def parse_prices(raw):
    prices,diagnosis=price_status(raw)
    if not prices:
        raise ResponseSchemaError(diagnosis+'; fields '+schema_keys(raw))
    return prices

def coverage(p):
    return len({k.rsplit('_',1)[0] for k in p})

def prices():
    public={}
    errors=[]
    try:
        public=parse_prices(read('/api/purchase/prices'))
        if coverage(public)==len(PRICE_PRODUCTS):
            return public
    except Exception as error:
        errors.append('public: '+error_label(error))
    if configured():
        try:
            private=parse_prices(read('/api/purchase/prices',authenticated=True))
            if coverage(private)>=coverage(public):
                return private
        except Exception as error:
            errors.append('authenticated: '+error_label(error))
    if public:
        return public
    raise ResponseSchemaError('; '.join(errors) or 'No verified prices')

def display_price(p,product,multiplier=1):
    return ' / '.join(format(p[product+'_'+currency]*multiplier,'f')+' '+currency.upper() for currency in ('ton','usd') if product+'_'+currency in p)

def collections():
    data=read('/api/marketplace/collections?offset=0&limit=8')
    if not isinstance(data.get('items'),list):
        raise ValueError('Invalid collection response')
    names=[]
    for item in data['items'][:8]:
        if isinstance(item,dict) and isinstance(item.get('name'),str) and isinstance(item.get('address'),str) and item['name'].strip():
            names.append(' '.join(item['name'].split())[:90])
    return names

def error_label(error):
    if isinstance(error,ResponseSchemaError):
        return str(error)
    if isinstance(error,DNSUnavailable):
        return 'DNS unavailable ('+str(error)+')'
    if isinstance(error,ssl.SSLError):
        return 'TLS verification failed'
    if isinstance(error,urllib.error.HTTPError):
        return 'HTTP '+str(error.code)
    if isinstance(error,urllib.error.URLError):
        reason=error.reason
        if isinstance(reason,socket.gaierror):
            return 'DNS lookup failed'
        if isinstance(reason,ssl.SSLError):
            return 'TLS verification failed'
        if isinstance(reason,TimeoutError):
            return 'connection timeout'
        if isinstance(reason,ConnectionRefusedError):
            return 'connection refused'
        return 'network connection unavailable'
    return type(error).__name__

def health():
    if not configured():
        return 'TGTools: not configured'
    lines=[]
    try:
        balance=wallet()
        lines.append('TGTools: authenticated; TON balance '+format(balance,'f'))
    except Exception as e:
        lines.append('TGTools wallet probe unavailable: '+error_label(e))
    try:
        p=prices()
        lines.append('TGTools prices: '+('verified' if coverage(p)==len(PRICE_PRODUCTS) else 'partially verified')+'; '+str(coverage(p))+'/4 products; '+'; '.join(label+' '+(display_price(p,key,multiplier) or 'unavailable') for label,key,multiplier in [('100 Stars','stars_price',100),('3m Premium','premium_3m',1),('6m Premium','premium_6m',1),('12m Premium','premium_12m',1)]))
    except Exception as e:
        lines.append('TGTools prices unavailable: '+error_label(e))
    try:
        lines.append('TGTools NFT catalog: verified; '+str(len(collections()))+' collections; purchases disabled')
    except Exception as e:
        lines.append('TGTools catalog unavailable: '+error_label(e))
    return '\n'.join(lines)


def page():
    import bot
    lines=['TGTools • Jonli narxlar']
    if not configured():
        lines.append('API ulanmagan.')
    else:
        try:
            p=prices()
            lines.extend([str(n)+' Stars: '+(display_price(p,'stars_price',n) or 'narx tasdiqlanmadi') for n in (50,100,500,1000)])
            lines.extend([str(n)+' oy Premium: '+(display_price(p,'premium_'+str(n)+'m') or 'narx tasdiqlanmadi') for n in (3,6,12)])
        except Exception:
            lines.append('Jonli narxlar tasdiqlanmadi. StarsAPI katalogidan foydalaning.')
    lines.append('Bu provayder narxlari, sotuv uchun yakuniy hisob emas. Bot orqali TGTools xaridi hali ochilmagan; pul olinmaydi.')
    return bot.screen('\n\n'.join(lines),[[{'text':'⭐ StarsAPI narxlari','callback_data':'fragment_stars'}],[{'text':'NFT kolleksiyalari','callback_data':'tgt_nft'}],[{'text':'Orqaga','callback_data':'fragment'}]])

def nft_page():
    import bot
    lines=['TGTools • NFT kolleksiyalari']
    try:
        names=collections()
        lines.extend(names or ['Kolleksiya topilmadi.'])
    except Exception:
        lines.append('Katalog hozir tasdiqlanmadi.')
    lines.append('NFT avtomatik xaridi hozir faollashtirilmagan. Bot bu bo‘limda pul olmaydi.')
    return bot.screen('\n\n'.join(lines),[[{'text':'💎 Telegram Resale NFT','callback_data':'resale:0'}],[{'text':'💎 TON NFT katalogi','callback_data':'tonmarket'}],[{'text':'Orqaga','callback_data':'nft'}]])

def wallet_page(uid,owner):
    import bot
    if bot.role_for(uid,owner)=='user':
        return bot.screen('🔒 TGTools hamyoni faqat tasdiqlangan admin uchun.')
    try:
        msg='TGTools hamyoni: '+format(wallet(),'f')+' TON\nFaqat balans tekshiruvi.'
    except Exception as error:
        msg='TGTools balansi tasdiqlanmadi: '+error_label(error)
    return bot.screen(msg,[[{'text':'Yangilash','callback_data':'tgt_wallet'}],[{'text':'Orqaga','callback_data':'admin'}]])

def selftest():
    from unittest.mock import patch
    with patch.dict(os.environ,{'TGTOOLS_API_KEY':'tgt_test_only_0123456789'}),patch(__name__+'.read',side_effect=[{'balance':0},{'stars_price_ton':Decimal('.01'),'premium_3m_ton':8,'premium_6m_ton':14,'premium_12m_ton':24},{'items':[{'address':'0:test','name':'Gift'}]}]):
        h=health()
        assert 'authenticated; TON balance 0' in h and '100 Stars 1.00 TON' in h and '1 collections' in h
    try:
        read('/api/purchase/stars')
        raise AssertionError('Write route permitted')
    except ValueError:
        pass
    assert error_label(urllib.error.URLError(socket.gaierror(-2,'test'))) == 'DNS lookup failed'
    with patch.dict(os.environ,{'TGTOOLS_API_KEY':'tgt_test_only_0123456789'}),patch(__name__+'.read',side_effect=[urllib.error.URLError(socket.gaierror(-2,'test')),{'stars_price_ton':Decimal('.01'),'premium_3m_ton':8,'premium_6m_ton':14,'premium_12m_ton':24},{'items':[]}]):
        h=health()
        assert 'DNS lookup failed' in h and 'prices: verified' in h and 'catalog: verified' in h
    assert public_addresses({'Status':3})==('NXDOMAIN',set())
    assert public_addresses({'Status':0,'Answer':[{'type':1,'data':'127.0.0.1'},{'type':1,'data':'10.1.2.3'}]})[1]==set()
    with patch(__name__+'._dns_cache',None),patch(__name__+'.dns_query',return_value=('A record found',{'8.8.8.8'})):
        assert resolve_public()=='8.8.8.8'
    with patch(__name__+'._dns_cache',None),patch(__name__+'.dns_query',return_value=('NXDOMAIN',set())):
        try:
            resolve_public()
        except DNSUnavailable as error:
            assert 'NXDOMAIN' in str(error)
        else:
            raise AssertionError('Unresolved DNS accepted')
    with patch.dict(os.environ,{'TGTOOLS_API_KEY':'tgt_test_only_0123456789'}),patch('urllib.request.build_opener') as opener,patch(__name__+'.fallback_read',return_value=b'{"balance":0}') as fallback:
        opener.return_value.open.side_effect=urllib.error.URLError(socket.gaierror(-2,'test'))
        assert wallet()==0
        fallback.assert_called_once()
        assert fallback.call_args.args[0]=='/api/wallet'
    with patch.dict(os.environ,{'TGTOOLS_API_KEY':'tgt_test_only_0123456789'}),patch('urllib.request.build_opener') as opener:
        response=opener.return_value.open.return_value.__enter__.return_value
        response.headers.get_content_type.return_value='application/json'
        response.read.return_value=b'{"stars_price_ton":0.01,"premium_3m_ton":8,"premium_6m_ton":14,"premium_12m_ton":24}'
        assert prices()['stars_price_ton']==Decimal('.01')
        req=opener.return_value.open.call_args.args[0]
        assert req.full_url=='https://api.tg-tools.site/api/purchase/prices' and not req.has_header('X-api-key') and not req.has_header('Authorization')
        response.read.return_value=b'{"balance":0}'
        assert wallet()==0
        req=opener.return_value.open.call_args.args[0]
        assert req.full_url=='https://api.tg-tools.site/api/wallet' and req.has_header('X-api-key')
    assert parse_wallet({'data':{'balanceTon':'0.0000','currency':'TON'}})==0
    assert parse_prices({'result':{'starsPriceTon':'0.01','premium3mTon':8,'premium6mTon':14,'premium12mTon':24}})['premium_3m_ton']==8
    for bad in ({'balanceTon':5,'currency':'USD'},{'success':False,'balance':0},{'unknown':'secret_value','depositAddress':'SECRET'}):
        try:
            parse_wallet(bad)
        except ResponseSchemaError as error:
            assert 'SECRET' not in str(error) and 'secret_value' not in str(error)
        else:
            raise AssertionError('Unverified wallet response accepted')
    assert parse_prices({'stars_price_ton':'0.01','premium_3m_ton':0,'premium_6m_ton':None,'premium_12m_ton':'invalid'})=={'stars_price_ton':Decimal('.01')}
    assert display_price(parse_prices({'stars_price_usd':'0.0157'}),'stars_price',100)=='1.5700 USD'
    try:
        parse_prices({'stars_price_ton':0,'premium_3m_ton':None})
    except ResponseSchemaError as error:
        assert 'zero/unavailable' in str(error) and 'invalid NoneType' in str(error)
    else:
        raise AssertionError('Unavailable prices accepted')
    with patch.dict(os.environ,{'TGTOOLS_API_KEY':'tgt_test_only_0123456789'}),patch(__name__+'.read',side_effect=[{'stars_price_ton':0},{'stars_price_usd':'0.0157','premium_3m_usd':'12.53','premium_6m_usd':'16.72','premium_12m_usd':'30.32'}]) as read_mock:
        assert coverage(prices())==4
        assert read_mock.call_args.kwargs=={'authenticated':True}
    return 'PASS: TGTools .site host, TLS, independent positive TON/USD prices, authenticated read fallback, safe schema diagnostics; no purchases'
