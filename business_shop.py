"""Owner-private, read-only Telegram Business balance and collectible inventory."""
import re
import time
import threading
from collections import OrderedDict

_connections=OrderedDict()
_lock=threading.Lock()
SETUP=('Telegram Business → Chatbots / Connected bots bo‘limida @fhjjkobot ni ulang. '
       'Hozir faqat sovg‘alar va Stars balansini ko‘rish ruxsati kerak. '
       'Pul yoki sovg‘a o‘tkazish ruxsatini hozircha bermang.')

def remember(connection):
    user_id=connection.get('user',{}).get('id')
    cid=connection.get('id')
    if not isinstance(user_id,int) or not isinstance(cid,str) or not cid:
        return
    with _lock:
        if connection.get('is_enabled') is True:
            _connections[user_id]=cid
            _connections.move_to_end(user_id)
        elif _connections.get(user_id)==cid:
            _connections.pop(user_id,None)
        while len(_connections)>256:
            _connections.popitem(last=False)

def connection_for(uid,send):
    with _lock:
        cid=_connections.get(uid)
    if not cid: return None
    current=send('getBusinessConnection',{'business_connection_id':cid})
    if current.get('is_enabled') is not True or current.get('user',{}).get('id')!=uid:
        return None
    return current

def status(uid,send):
    try:
        c=connection_for(uid,send)
        if not c:
            return '🔗 Telegram Business ulanmagan yoki qayta ulash kerak.\n\n'+SETUP
        rights=c.get('rights') or {}
        if not rights.get('can_view_gifts_and_stars'):
            return '🔗 Business ulangan, lekin Stars va Gift ko‘rish ruxsati berilmagan.\n\n'+SETUP
        balance=send('getBusinessAccountStarBalance',{'business_connection_id':c['id']}).get('amount')
        return ('✅ Telegram Business ulangan\n\nAkkauntingizdagi Stars: '+str(balance if isinstance(balance,int) else 'noma’lum')+
                '\n\n💎 /mycollectibles — o‘zingizga tegishli kolleksion sovg‘alar.'
                '\n🔒 Faqat ko‘rish rejimi. Pul va sovg‘a avtomatik o‘tkazilmaydi.')
    except Exception:
        return 'Business ulanishini tekshirib bo‘lmadi. Telegram sozlamalaridan tekshiring.'

def collectibles(uid,send):
    try:
        c=connection_for(uid,send)
        if not c or not (c.get('rights') or {}).get('can_view_gifts_and_stars'):
            return '💎 Kolleksion sovg‘alar\n\n'+SETUP,None
        data=send('getBusinessAccountGifts',{'business_connection_id':c['id'],'limit':50})
        rows=[]
        text=['💎 Sizning kolleksion sovg‘alaringiz (shaxsiy ko‘rish rejimi)']
        unique=[x for x in data.get('gifts',[]) if x.get('type')=='unique']
        for x in unique[:15]:
            gift=x.get('gift',{})
            name=gift.get('name','')
            title=str(gift.get('base_name') or name or 'Sovg‘a')[:70]
            number=gift.get('number')
            available=bool(x.get('can_be_transferred') and not gift.get('is_from_blockchain') and not gift.get('is_burned') and int(x.get('next_transfer_date',0) or 0)<=time.time())
            fee=x.get('transfer_star_count')
            text.append(f'{title} #{number} — '+('o‘tkazish mumkin, komissiya '+str(fee)+' ⭐' if available and isinstance(fee,int) else 'o‘tkazish tasdiqlanmagan'))
            if re.fullmatch(r'[A-Za-z0-9-]{1,100}',name):
                rows.append([{'text':f'💎 {title} #{number}'[:60],'url':'https://t.me/nft/'+name}])
        if not unique: text.append('Birinchi sahifada kolleksion sovg‘a topilmadi.')
        if data.get('next_offset') or len(unique)>15: text.append('Bu faqat birinchi ro‘yxat; hammasi ko‘rsatilmagan.')
        text.append('Sotish yoki avtomatik o‘tkazish faol emas.')
        return '\n\n'.join(text),({'inline_keyboard':rows} if rows else None)
    except Exception:
        return 'Kolleksion sovg‘alar ro‘yxatini olish imkoni bo‘lmadi.',None

def unique_info(raw,send):
    name=raw.strip().removeprefix('https://t.me/nft/')
    if not re.fullmatch(r'[A-Za-z0-9-]{1,100}',name):
        return 'Foydalanish: /nftinfo SovgaNomi-123\nYoki rasmiy t.me/nft/ havolasini kiriting.',None
    try:
        gift=send('getUniqueGift',{'name':name})
        title=str(gift.get('base_name') or name)[:100]
        number=gift.get('number')
        text=(f'💎 {title} #{number}\n'
              f'Model: {gift.get("model",{}).get("name","—")}\n'
              f'Fon: {gift.get("backdrop",{}).get("name","—")}\n'
              'Bu ma’lumot katalogi. Narx, egalik va sotuv mavjudligi tasdiqlanmagan.')
        actual=gift.get('name','')
        rows=[[{'text':'NFT sahifasini ochish','url':'https://t.me/nft/'+actual}]] if re.fullmatch(r'[A-Za-z0-9-]{1,100}',actual) else []
        return text,({'inline_keyboard':rows} if rows else None)
    except Exception:
        return 'Bunday kolleksion sovg‘ani topib bo‘lmadi.',None
