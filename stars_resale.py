"""Public, read-only Stars resale floor catalogue (StarPrice).
A collection floor is not an individual offer or our own stock.
"""
import datetime
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import premium

ROOT='https://starprice.net'
SOURCE=ROOT+'/gifts'
MAX_AGE=24*3600
_lock=threading.Lock()
_cache=None
_cache_time=0.0

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def safe_image(url):
    if not isinstance(url,str) or len(url)>1500:
        return ''
    u=urllib.parse.urlsplit(url)
    if u.scheme=='https' and u.netloc=='starprice.net' and u.path.startswith('/uploads/gifts/'):
        return url
    return ''

def parse_offer(row):
    offers=row.get('offers')
    candidates=list(offers) if isinstance(offers,list) else []
    if isinstance(offers,dict):
        # Only explicitly labeled source data; never reinterpret TON as Stars.
        if isinstance(offers.get('telegram'),dict):
            candidates.append(offers['telegram'])
    for key in ('floor','telegram','telegram_floor'):
        if isinstance(row.get(key),dict): candidates.append(row[key])
    prices=[]
    now=time.time()
    for o in candidates:
        if not isinstance(o,dict) or o.get('market')!='telegram' or o.get('currency')!='STARS':
            continue
        price=o.get('price')
        if isinstance(price,bool) or not isinstance(price,(int,float)) or not 0<price<=100000000 or price!=int(price):
            continue
        date=o.get('updated_at')
        if not isinstance(date,str): continue
        try:
            dt=datetime.datetime.fromisoformat(date.replace('Z','+00:00'))
            if dt.tzinfo is None or not -300<=now-dt.timestamp()<=MAX_AGE: continue
        except (ValueError,OverflowError): continue
        prices.append((int(price),date))
    return min(prices,default=None)

def parse(data):
    if isinstance(data,list): raw=data
    elif isinstance(data,dict):
        raw=next((data[k] for k in ('gifts','collections','items','data') if isinstance(data.get(k),list)),None)
    else: raw=None
    if raw is None: raise ValueError('Unknown StarPrice collection schema')
    result={}
    for row in raw:
        if not isinstance(row,dict): continue
        slug=row.get('slug','')
        name=row.get('name','')
        if not isinstance(slug,str) or not re.fullmatch(r'[a-z0-9-]{1,48}',slug): continue
        if not isinstance(name,str) or not name or len(name)>100: continue
        offer=parse_offer(row)
        if offer is None: continue
        result[slug]={'slug':slug,'name':name,'price':offer[0],'updated_at':offer[1],
                      'image':safe_image(row.get('image'))}
    return sorted(result.values(),key=lambda x:(x['price'],x['name']))

def catalog():
    global _cache,_cache_time
    with _lock:
        if _cache is not None and time.monotonic()-_cache_time<300:
            return _cache
        req=urllib.request.Request(ROOT+'/api/v1/gifts',headers={'Accept':'application/json','User-Agent':'AbdullokhDavlatbekGiftCatalog/1.0'})
        with urllib.request.build_opener(NoRedirect()).open(req,timeout=10) as resp:
            body=resp.read(4000001)
            if len(body)>4000000: raise ValueError('Response too large')
        result=parse(json.loads(body))
        _cache=result
        _cache_time=time.monotonic()
        return result

def back():
    return {'text':'⬅️ Gift va NFT','callback_data':'gift'}

def page(send,index=0):
    try: items=catalog()
    except Exception:
        return ('⭐ Resale katalogi\n\nNarxlar manbasiga ulanib bo‘lmadi. To‘lov olinmaydi.',{'inline_keyboard':[[{'text':'🔄 Qayta urinish','callback_data':'resale:0'}],[back()]]})
    size=12
    pages=max(1,(len(items)+size-1)//size)
    index=max(0,min(index,pages-1))
    rows=[[{'text':f"💎 {x['name']} — {x['price']:,}+ ⭐",'callback_data':'resalecard:'+x['slug']}] for x in items[index*size:(index+1)*size]]
    nav=[]
    if index: nav.append({'text':'◀️','callback_data':f'resale:{index-1}'})
    nav.append({'text':f'{index+1}/{pages}','callback_data':'noop'})
    if index+1<pages: nav.append({'text':'▶️','callback_data':f'resale:{index+1}'})
    rows.extend([nav,[{'text':'🔗 Narxlar manbasi — StarPrice','url':SOURCE}],[back()]])
    return (f'💎 Stars RESALE — {len(items)} kolleksiya\n\nTelegram bozoridagi boshlang‘ich narxlar (StarPrice ma’lumoti). Bu alohida NFTning aniq sotuv narxi emas. Sotib olishni Telegramning rasmiy Gift oynasida bajaring. Bot bu kolleksiyalar uchun to‘lov olmaydi.' if items else 'Hozir manbada yangilangan Stars narxlari tasdiqlanmadi.',{'inline_keyboard':rows})

def official_preview(item,send):
    # A genuine example from the collection, not a listing or a price quote.
    base=re.sub(r'[^A-Za-z0-9]','',item['name'])
    if not re.fullmatch(r'[A-Za-z0-9]{1,80}',base): return None
    for number in (1,10):
        try:
            gift=send('getUniqueGift',{'name':f'{base}-{number}'})
            if re.sub(r'[^a-z0-9]','',str(gift.get('base_name','')).lower())!=base.lower(): continue
            name=gift.get('name','')
            if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9-]{1,100}',name): continue
            sticker=(gift.get('model') or {}).get('sticker',{}).get('file_id')
            if sticker:
                return sticker,name,gift.get('number',number)
        except Exception: pass
    return None

def request_button(item):
    contact = premium.support()
    if not contact:
        return None
    draft = ('Salom! '+item['name']+' NFT kolleksiyasidan xarid qilmoqchiman. '
             'Iltimos, aniq NFT havolasi, mavjudligi va yakuniy narxini tasdiqlang. '
             'Hozircha to‘lov qilmaganman.')
    url='https://t.me/'+contact[1:]+'?'+urllib.parse.urlencode({'text':draft},quote_via=urllib.parse.quote)
    return {'text':'📩 Bepul xarid so‘rovi','url':url}


def card(chat_id,send,slug):
    try:
        item=next((x for x in catalog() if x['slug']==slug),None)
    except Exception: item=None
    if not item:
        send('sendMessage',{'chat_id':chat_id,'text':'Kolleksiya narxi tasdiqlanmadi.','reply_markup':{'inline_keyboard':[[{'text':'⬅️ Resale','callback_data':'resale:0'}]]}})
        return
    text=f"💎 {item['name']}\n\n⭐ {item['price']:,}+ Stars\nTelegramdagi boshlang‘ich narx (StarPrice).\nYangilangan: {item['updated_at'][:16].replace('T',' ')} UTC.\n\nBu katalog, bot zaxirasi emas. Yakuniy narxni Telegram Gift → Collectibles oynasida tekshiring."
    rows=[[{'text':'🔎 Kolleksiya va modellar','url':ROOT+'/gifts/'+slug}],
          [{'text':'🛒 Starsga xarid qilish yo‘riqnomasi','callback_data':'resalebuy'}],
          [{'text':'⬅️ Stars RESALE','callback_data':'resale:0'}],[back()]]
    request=request_button(item)
    if request:
        rows.insert(0,[request])
        text+='\n\nXarid so‘rovini sotuvchiga yuborishingiz mumkin. Bu bepul, avtomatik xarid yoki to‘lov emas.'
    markup={'inline_keyboard':rows}
    if item['image']:
        try:
            send('sendPhoto',{'chat_id':chat_id,'photo':item['image'],'caption':text,'reply_markup':markup})
            return
        except Exception: pass
    preview=official_preview(item,send)
    if preview:
        file_id,name,number=preview
        try:
            send('sendSticker',{'chat_id':chat_id,'sticker':file_id,'disable_notification':True})
            text+='\n\nRasm: kolleksiyadagi #'+str(number)+' namuna. Bu aynan sotuvdagi NFT emas.'
            rows.insert(0,[{'text':'🎨 Namuna NFTni Telegramda ko‘rish','url':'https://t.me/nft/'+name}])
        except Exception: pass
    send('sendMessage',{'chat_id':chat_id,'text':text,'reply_markup':markup})

def health():
    try:
        data=catalog()
        return f'Stars resale catalog: {len(data)} fresh collection floors; {sum(bool(x["image"]) for x in data)} images'
    except urllib.error.HTTPError as e:
        return 'Stars resale catalog unavailable: HTTP '+str(e.code)
    except Exception as e:
        return 'Stars resale catalog unavailable: '+type(e).__name__
