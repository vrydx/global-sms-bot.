"""TGTools read-only adapter. Never purchases, transfers or requests deposits."""
import json
import os
import re
import urllib.error
import urllib.request
from decimal import Decimal, InvalidOperation

ROOT='https://api.tg-tools.shop'
ROUTES={'/api/wallet','/api/purchase/prices','/api/marketplace/collections?offset=0&limit=8'}
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def configured():
    return bool(re.fullmatch(r'tgt_[A-Za-z0-9_-]{16,256}',os.getenv('TGTOOLS_API_KEY','').strip()))

def read(path):
    if path not in ROUTES or not configured():
        raise ValueError('TGTools route or configuration unavailable')
    req=urllib.request.Request(ROOT+path,headers={'X-Api-Key':os.environ['TGTOOLS_API_KEY'].strip(),'Accept':'application/json','User-Agent':'DigitalMarketReadOnly/1.0'},method='GET')
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=4) as response:
        raw=response.read(500001)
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

def wallet():
    return amount(read('/api/wallet')['balance'])

def prices():
    raw=read('/api/purchase/prices')
    out={k:amount(raw[k]) for k in ('stars_price_ton','premium_3m_ton','premium_6m_ton','premium_12m_ton')}
    if any(v<=0 for v in out.values()):
        raise ValueError('Invalid price')
    return out

def collections():
    data=read('/api/marketplace/collections?offset=0&limit=8')
    if not isinstance(data.get('items'),list):
        raise ValueError('Invalid collection response')
    names=[]
    for item in data['items'][:8]:
        if isinstance(item,dict) and isinstance(item.get('name'),str) and isinstance(item.get('address'),str) and item['name'].strip():
            names.append(' '.join(item['name'].split())[:90])
    return names

def health():
    if not configured():
        return 'TGTools: not configured'
    try:
        balance=wallet()
    except urllib.error.HTTPError as e:
        return 'TGTools authentication: HTTP '+str(e.code)
    except Exception as e:
        return 'TGTools wallet probe unavailable: '+type(e).__name__
    lines=['TGTools: authenticated; TON balance '+format(balance,'f')]
    try:
        p=prices()
        lines.append('TGTools prices: verified; 100 Stars '+format(p['stars_price_ton']*100,'f')+' TON; 3m Premium '+format(p['premium_3m_ton'],'f')+' TON')
    except Exception as e:
        lines.append('TGTools prices unavailable: '+type(e).__name__)
    try:
        lines.append('TGTools NFT catalog: verified; '+str(len(collections()))+' collections; purchases disabled')
    except Exception as e:
        lines.append('TGTools catalog unavailable: '+type(e).__name__)
    return '\n'.join(lines)

def page():
    import bot
    lines=['TGTools • Jonli narxlar']
    if not configured():
        lines.append('API ulanmagan.')
    else:
        try:
            p=prices()
            lines.extend([str(n)+' Stars: '+format(p['stars_price_ton']*n,'f')+' TON (hisoblangan)' for n in (50,100,500,1000)])
            lines.extend([str(n)+' oy Premium: '+format(p['premium_'+str(n)+'m_ton'],'f')+' TON' for n in (3,6,12)])
        except Exception:
            lines.append('Jonli narxlar tasdiqlanmadi.')
    lines.append('Bu provayder narxlari, sotuv uchun yakuniy hisob emas. Bot orqali TGTools xaridi hali ochilmagan; pul olinmaydi.')
    return bot.screen('\n\n'.join(lines),[[{'text':'NFT kolleksiyalari','callback_data':'tgt_nft'}],[{'text':'TGTools rasmiy sayt','url':'https://tg-tools.shop/' }],[{'text':'Orqaga','callback_data':'fragment'}]])

def nft_page():
    import bot
    lines=['TGTools • NFT kolleksiyalari']
    try:
        names=collections()
        lines.extend(names or ['Kolleksiya topilmadi.'])
    except Exception:
        lines.append('Katalog hozir tasdiqlanmadi.')
    lines.append('API avtomatik xaridi uchun 500 TON jami depozit tarixi talab qilinadi. NFT TON hamyoniga yuboriladi. Bot bu bo‘limda pul olmaydi.')
    return bot.screen('\n\n'.join(lines),[[{'text':'TGTools rasmiy sayt','url':'https://tg-tools.shop/' }],[{'text':'Orqaga','callback_data':'nft'}]])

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
    return 'PASS: TGTools read-only wallet, prices, NFT collection and blocked purchase route'
