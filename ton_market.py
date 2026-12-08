"""Read-only catalogue of selected official Telegram gift NFT collections on TON.

No wallet keys, purchases, transfers, rental contracts or payment collection.
"""
import base64
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from decimal import Decimal

COLLECTIONS={
    'cat':('Scared Cat','ScaredCat','EQATuUGdvrjLvTWE5ppVFOVCqU2dlCLUnKTsu0n1JYm9la10'),
    'pepe':('Plush Pepe','PlushPepe','EQBG-g6ahkAUGWpefWbx-D_9sQ8oWbvy6puuq78U2c4NUDFS'),
    'bear':('Toy Bear','ToyBear','EQC1gud6QO8NdJjVrqr7qFBMO0oQsktkvzhmIRoMKo8vxiyL'),
    'watch':('Swiss Watch','SwissWatch','EQBI07PXew94YQz7GwN72nPNGF6htSTOJkuU4Kx_bjTZv32U'),
}
LIMIT=100
_cache={}
_lock=threading.Lock()
_last_request=0.0

def raw_address(value):
    if not isinstance(value,str): return ''
    if re.fullmatch(r'0:[0-9a-fA-F]{64}',value): return value.lower()
    if re.fullmatch(r'[A-Za-z0-9_-]{48}',value):
        try:
            raw=base64.urlsafe_b64decode(value)
            if len(raw)==36 and raw[1]==0: return '0:'+raw[2:34].hex()
        except ValueError: pass
    return ''

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

def request(path):
    global _last_request
    with _lock:
        now=time.monotonic()
        if now-_last_request<4.3:
            raise RuntimeError('TON API rate limited')
        _last_request=now
    headers={'Accept':'application/json','User-Agent':'DigitalCollectiblesCatalog/1.0'}
    key=os.getenv('TONAPI_KEY','').strip()
    if key: headers['Authorization']='Bearer '+key
    req=urllib.request.Request('https://tonapi.io/v2/'+path,headers=headers)
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=9) as r:
        body=r.read(6000001)
        if len(body)>6000000: raise RuntimeError('Catalog too large')
        return json.loads(body)

def wallet_address(value):
    """Validate public mainnet address, never accept private keys or mnemonics."""
    import binascii
    if not isinstance(value,str): return ''
    if re.fullmatch(r'0:[0-9a-fA-F]{64}',value): return value.lower()
    if not re.fullmatch(r'[A-Za-z0-9_-]{48}',value): return ''
    try:
        raw=base64.urlsafe_b64decode(value)
        if len(raw)!=36 or raw[0] not in (0x11,0x51) or raw[1]!=0: return ''
        if binascii.crc_hqx(raw[:34],0).to_bytes(2,'big')!=raw[34:]: return ''
        return '0:'+raw[2:34].hex()
    except (ValueError,TypeError): return ''

def wallet_balance(address):
    normalized=wallet_address(address)
    if not normalized: raise ValueError('Invalid public mainnet address')
    data=request('accounts/'+urllib.parse.quote(normalized,safe=':'))
    if not isinstance(data,dict) or wallet_address(data.get('address'))!=normalized:
        raise ValueError('Account response mismatch')
    balance=data.get('balance')
    if type(balance) is not int or not 0<=balance<10**24:
        raise ValueError('Invalid account balance')
    return Decimal(balance)/Decimal(10**9)

def wallet_page(address=''):
    rows=[[{'text':'⬅️ Hamyon va xaridlar','callback_data':'customer_wallet'}]]
    title='💎 Tonkeeper • TonAPI\n━━━━━━━━━━━━━━━━\n'
    if not address:
        return title+'Ochiq hamyon balansini tekshirish uchun Tonkeeper → Receive / Add Funds orqali GRAM (TON) manzilini nusxalang.\n\n/tonwallet MANZIL\n\nFaqat ochiq manzil yuboring. Maxfiy 12/24 so‘z, parol va kalit kerak emas. Balans tekshiruvi egalik isboti yoki pul o‘tkazish emas.',{'inline_keyboard':rows}
    normalized=wallet_address(address)
    if not normalized:
        return title+'Mainnet ochiq manzili noto‘g‘ri. Tonkeeper’dan to‘liq GRAM (TON) manzilini nusxalang. Maxfiy kalit yubormang.',{'inline_keyboard':rows}
    try:
        balance=wallet_balance(normalized)
        text=title+'GRAM (TON) balansi: '+format(balance,'f')+'\n\nOchiq blokcheyn ma’lumoti. Bu bot yoki provayder depoziti emas. Pul yechilmaydi va manzil saqlanmaydi.'
        rows.insert(0,[{'text':'🔎 Tonviewer’da tekshirish','url':'https://tonviewer.com/'+normalized}])
    except Exception:
        text=title+'TonAPI hozir balansni tasdiqlamadi. Birozdan keyin shu buyruqni qayta yuboring. Soxta balans ko‘rsatilmaydi.'
    return text,{'inline_keyboard':rows}

def wallet_tokens(address):
    normalized=wallet_address(address)
    if not normalized: raise ValueError('Invalid public mainnet address')
    data=request('accounts/'+urllib.parse.quote(normalized,safe=':')+'/jettons')
    balances=data.get('balances') if isinstance(data,dict) else None
    if not isinstance(balances,list): raise ValueError('Invalid token balances')
    tokens=[]
    for item in balances:
        if not isinstance(item,dict): continue
        jetton=item.get('jetton')
        if not isinstance(jetton,dict): continue
        contract=wallet_address(jetton.get('address'))
        quantity=item.get('balance')
        decimals=jetton.get('decimals')
        if not contract or not isinstance(quantity,str) or not re.fullmatch(r'[0-9]{1,80}',quantity): continue
        if type(decimals) is not int or not 0<=decimals<=30 or int(quantity)==0: continue
        symbol=jetton.get('symbol','')
        if not isinstance(symbol,str) or not re.fullmatch(r'[A-Za-z0-9 ._-]{1,20}',symbol): symbol='Token'
        # Exact string arithmetic, including large integer balances.
        digits=quantity.zfill(decimals+1)
        amount=(digits[:-decimals]+'.'+digits[-decimals:]).rstrip('0').rstrip('.') if decimals else digits
        verified=jetton.get('verification')=='whitelist'
        tokens.append((symbol,amount,contract,verified))
    return tokens

def tokens_page(address=''):
    back=[[{'text':'⬅️ Hamyon','callback_data':'customer_wallet'}]]
    title='🪙 Tonkeeper tokenlari\n━━━━━━━━━━━━━━━━\n'
    if not address:
        return title+'Ochiq TON mainnet manzilini /tokens MANZIL shaklida yuboring.\nFaqat balans ko‘riladi. Tokenlar sotilmaydi va o‘tkazilmaydi.',{'inline_keyboard':back}
    normalized=wallet_address(address)
    if not normalized:
        return title+'Ochiq TON manzili noto‘g‘ri. Maxfiy kalit yubormang.',{'inline_keyboard':back}
    try:
        items=wallet_tokens(normalized)
        lines=[title, 'Musbat balansli tokenlar: '+str(len(items))]
        for symbol,amount,contract,verified in items[:20]:
            lines.append(symbol+': '+amount+' ('+('API tasdiqlagan' if verified else 'tasdiqlanmagan')+')')
            lines.append('Kontrakt: '+contract)
        if not items: lines.append('Musbat balansli token topilmadi.')
        if len(items)>20: lines.append('Qolgan tokenlarni Tonviewer orqali ko‘ring.')
        lines.append('Token nomi yoki balansi qiymat va likvidlikni kafolatlamaydi. Bu ochiq ma’lumot, bot depoziti emas.')
        back.insert(0,[{'text':'🔎 Tonviewer','url':'https://tonviewer.com/'+normalized}])
        return '\n'.join(lines),{'inline_keyboard':back}
    except Exception:
        return title+'Token balansi tasdiqlanmadi. Soxta ma’lumot ko‘rsatilmaydi.',{'inline_keyboard':back}

def photo_url(item):
    for p in sorted(item.get('previews') or [],key=lambda x: 0 if x.get('resolution')=='500x500' else 1):
        url=p.get('url','')
        if not isinstance(url,str) or len(url)>1800: continue
        u=urllib.parse.urlsplit(url)
        if u.scheme=='https' and u.hostname in ('cache.tonapi.io','i.getgems.io','nft.fragment.com','cdn.fragment.com') and not u.username and not u.password:
            return url
    return ''

def sale_price(item):
    sale=item.get('sale') or {}
    market=sale.get('market') or {}
    if market.get('is_scam') is True: return None
    p=sale.get('price') or {}
    val=p.get('value')
    if p.get('token_name') not in ('TON','GRAM') or isinstance(val,bool) or not re.fullmatch(r'[0-9]{1,24}',str(val)):
        return None
    return Decimal(str(val))/Decimal(1000000000) if int(val)>0 else None

def catalog(key,batch=0):
    if key not in COLLECTIONS or not 0<=batch<=20: raise ValueError('Unknown collection')
    ck=(key,batch)
    with _lock:
        cached=_cache.get(ck)
        if cached and time.monotonic()-cached[0]<90: return cached[1]
    title,slug,addr=COLLECTIONS[key]
    data=request('nfts/collections/'+addr+'/items?'+urllib.parse.urlencode({'limit':LIMIT,'offset':batch*LIMIT}))
    raw=data.get('nft_items')
    if not isinstance(raw,list): raise RuntimeError('Unexpected TON API response')
    items=[]
    for x in raw:
        if not isinstance(x,dict): continue
        if raw_address((x.get('collection') or {}).get('address'))!=raw_address(addr): continue
        item_addr=raw_address(x.get('address'))
        name=(x.get('metadata') or {}).get('name','')
        if not item_addr or not isinstance(name,str): continue
        match=re.fullmatch(re.escape(title)+r'\s*#\s*(\d{1,12})',name,flags=re.IGNORECASE)
        if not match: continue
        num=match[1]
        price=sale_price(x)
        if price is None: continue
        items.append({'address':item_addr,'name':title+' #'+num,'slug':slug+'-'+num,
                      'photo':photo_url(x),'price':price})
    items.sort(key=lambda x:(x['price'] is None,x['price'] if x['price'] is not None else Decimal(0)))
    result=(items,len(raw)>=LIMIT)
    with _lock:
        if len(_cache)>=64: _cache.pop(next(iter(_cache)))
        _cache[ck]=(time.monotonic(),result)
    return result

def menu():
    rows=[[{'text':'💎 '+v[0],'callback_data':'toncat:'+k+':0:0'}] for k,v in COLLECTIONS.items()]
    rows.extend([[{'text':'🎁 Barcha Stars Giftlar','callback_data':'gpage:0:0'}],
                 [{'text':'💎 NFTga yangilanadigan Gift','callback_data':'gpage:1:0'}],
                 [{'text':'📋 NFT ijarasi','callback_data':'tonrent'}],
                 [{'text':'⬅️ Asosiy menyu','callback_data':'services'}]])
    return ('💎 TON NFT MARKET\n\nSotuv narxi indekslangan TON kolleksion NFTlar. Faqat tanlangan kolleksiyalar. Stars narxi emas. NFT bizning zaxiramizda emas; xaridni rasmiy sahifada tekshiring. Bot TON NFT uchun to‘lov olmaydi.',{'inline_keyboard':rows})

def rent():
    return ('📋 NFT ijarasi\n\nIjaraga berish uchun egasining ruxsati, aniq NFT va tekshirilgan ijara shartnomasi kerak. Hozir botga ijara provayderi ulanmagan. Pul yoki hamyon kalitlarini yubormang.',{'inline_keyboard':[[{'text':'⬅️ NFT katalogi','callback_data':'nft'}]]})

def card(chat_id,send,key,batch=0,page=0):
    back={'text':'⬅️ NFT kolleksiyalari','callback_data':'nft'}
    if key not in COLLECTIONS: return
    title,_,addr=COLLECTIONS[key]
    retry={'text':'🔄 Yangilash','callback_data':f'toncat:{key}:{batch}:{page}'}
    try:
        items,more=catalog(key,batch)
    except Exception:
        send('sendMessage',{'chat_id':chat_id,'text':'TON API hozir javob bermadi. Qayta urinib ko‘ring. Narxlar o‘ylab topilmaydi.',
             'reply_markup':{'inline_keyboard':[[retry],[back]]}})
        return
    if not items:
        rows=[]
        if more and batch<20: rows.append([{'text':'▶️ Keyingi qism','callback_data':f'toncat:{key}:{batch+1}:0'}])
        rows.extend([[retry],[back]])
        send('sendMessage',{'chat_id':chat_id,'text':title+' — ushbu qismda TON narxi ko‘rsatilgan sotuv topilmadi.',
             'reply_markup':{'inline_keyboard':rows}})
        return
    page=max(0,min(page,len(items)-1))
    item=items[page]
    price=item['price']
    text='💎 '+item['name']+'\n'
    text+=('Bozor narxi: '+format(price,'f').rstrip('0').rstrip('.')+' TON (API ma’lumoti; auksion yoki o‘zgargan narx bo‘lishi mumkin).' if price is not None else 'Narx: faol sotuv tasdiqlanmagan.')
    # Format integer prices without dropping trailing zeroes.
    if price is not None:
        val=format(price,'f')
        if '.' in val: val=val.rstrip('0').rstrip('.')
        text='💎 '+item['name']+'\nBozor narxi: '+val+' TON (API ma’lumoti; narx o‘zgarishi mumkin).'
    text+='\n\nBu NFT botga tegishli emas. Narxni va haqiqiy sotuvni rasmiy bozorda tekshiring. Bot ichida to‘lov olinmaydi.'
    rows=[[{'text':'🔎 Telegramda NFTni ochish','url':'https://t.me/nft/'+item['slug']}],
          [{'text':'🔗 TON blokcheynida tekshirish','url':'https://tonviewer.com/'+item['address']}]]
    nav=[]
    if page: nav.append({'text':'◀️','callback_data':f'toncat:{key}:{batch}:{page-1}'})
    nav.append({'text':f'{page+1}/{len(items)}','callback_data':'noop'})
    if page+1<len(items): nav.append({'text':'▶️','callback_data':f'toncat:{key}:{batch}:{page+1}'})
    rows.append(nav)
    next_batch=[]
    if batch: next_batch.append({'text':'⏮ Oldingi qism','callback_data':f'toncat:{key}:{batch-1}:0'})
    if more and batch<20: next_batch.append({'text':'Keyingi qism ⏭','callback_data':f'toncat:{key}:{batch+1}:0'})
    if next_batch: rows.append(next_batch)
    rows.extend([[retry],[back]])
    markup={'inline_keyboard':rows}
    if item['photo']:
        try:
            send('sendPhoto',{'chat_id':chat_id,'photo':item['photo'],'caption':text,'reply_markup':markup,'disable_notification':True})
            return
        except Exception: pass
    try:
        gift=send('getUniqueGift',{'name':item['slug']})
        sticker=(gift.get('model') or {}).get('sticker',{}).get('file_id')
        if sticker and gift.get('name')==item['slug']:
            send('sendSticker',{'chat_id':chat_id,'sticker':sticker,'disable_notification':True})
    except Exception: pass
    send('sendMessage',{'chat_id':chat_id,'text':text,'reply_markup':markup})

def health():
    try:
        items,more=catalog('cat')
        return 'TON NFT catalog: Scared Cat; '+str(len(items))+' verified collection items; '+str(sum(x['price'] is not None for x in items))+' indexed prices (first page)'
    except Exception as e:
        return 'TON NFT catalog unavailable: '+type(e).__name__
