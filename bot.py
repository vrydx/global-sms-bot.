"""Country directory for public SMS website links; never reads inboxes or OTPs."""
import json, os, re, secrets, urllib.request, urllib.error
import sms_test
COUNTRIES = dict(x.split(':',1) for x in '''ar:Argentina at:Austria au:Australia bd:Bangladesh be:Belgium br:Brazil ca:Canada ch:Switzerland cl:Chile cn:China co:Colombia cz:Czechia de:Germany dk:Denmark ee:Estonia eg:Egypt es:Spain fi:Finland fr:France gb:United_Kingdom ge:Georgia hk:Hong_Kong hr:Croatia id:Indonesia ie:Ireland il:Israel in:India ir:Iran it:Italy jp:Japan kr:South_Korea kz:Kazakhstan lt:Lithuania lv:Latvia mm:Myanmar mo:Macao mu:Mauritius mx:Mexico my:Malaysia ng:Nigeria nl:Netherlands no:Norway nz:New_Zealand pe:Peru ph:Philippines pk:Pakistan pl:Poland pr:Puerto_Rico pt:Portugal ro:Romania rs:Serbia ru:Russia se:Sweden sg:Singapore th:Thailand tl:Timor-Leste tr:Turkey tw:Taiwan ua:Ukraine us:United_States ve:Venezuela vn:Vietnam za:South_Africa'''.split())
COUNTRIES = {k:v.replace('_',' ') for k,v in COUNTRIES.items()}
SOURCES = {k: [] for k in COUNTRIES}

def add(label, template, codes, aliases=None):
    aliases = aliases or {}
    for code in codes.split():
        SOURCES[code].append((label, template.format(aliases.get(code, code))))

NAMES = {**{k:v.replace(' ','') for k,v in COUNTRIES.items()}, 'us':'US','gb':'UK','cz':'CzechRepublic','kr':'Korea'}
add('FreePhoneNum', 'https://freephonenum.com/{}', 'us gb ca be pr')
add('SMS24', 'https://sms24.me/en/countries/{}/', 'au at bd be ca cn dk ee fi fr ge de hk in id il it kz lv mx mm nl nz ng no ph pl pt pr ro ru kr es se th ua gb us vn')
add('Receive SMS CC', 'https://receive-sms.cc/{}-Phone-Number/', 'us ca gb cn ru es de fr ph hk pl ge in be nl au se pt il cz hr ee mm za ua mx it kz bd ng pr vn at ch lv id rs fi no ro dk mo jp kr tw cl lt my', {**NAMES,'ph':'PH'})
add('ReceiveSMS.cc', 'https://receivesms.cc/country/{}', 'gb de us pl ua nl fr at ca il in ru')
add('Online SMS', 'https://online-sms.org/{}', 'hr')
add('Get Free SMS Number', 'https://getfreesmsnumber.com/virtual-phone/{}', 'au be ca de ee es fr gb il nl pl pt se us')
add('Temporary Phone Number', 'https://temporary-phone-number.com/{}-Phone-Number/', 'gb us ru ca nl ee au ie fr de cn ph hk mm mo id jp my nz th', NAMES)
add('Receive SMS Online CC', 'https://receive-sms-online.cc/{}-Phone-Number/', 'us ca cn gb ru ph hk mm in bd mo jp nz', NAMES)
add('Receive SMS Free', 'https://receive-sms-free.cc/Free-{}-Phone-Number/', 'us gb ca ru nl ua in be at pl ro pt ee lv il au no ie fr de se cn ph es ch hr mx hk mm it dk kz cz za mo id jp kr rs ng my vn nz th', {**NAMES,'us':'USA'})
add('SMS Code Online', 'https://smscodeonline.com/virtual-phone/{}', 'at au bd be ca cn cz de dk ee es fi fr gb ge hk hr id il in it kr kz lt lv mm mo mx my ng nl no nz ph pl pr pt ro rs ru se th ua us vn')
add('Receive SMSS', 'https://receivesmss.net/numbers/{}', 'us gb se ua cz at pt ru be nl pl in ng es ge hr au it de mm hk ph cn mo ee th ca lv id il fr lt ro nz vn my ch no', {'gb':'uk'})
yun = dict(x.split(':') for x in 'us:meiguo gb:yingguo ca:jianada ru:eluosi ua:wukelan nl:helan be:bilishi pl:bolan ro:luomaniya ee:aishaniya at:aodili pt:putao mm:miandian lv:latuoweiya il:yiselie fr:faguo de:deguo se:ruidian cn:zhongguo ph:feilvbin es:xibanya ch:ruishi hr:keluodiya mx:moxige hk:hongkong it:yidali dk:danmai kz:hasakesitan mo:aomen id:yindunixiya jp:riben my:malaixiya vn:yuenan nz:xinxilan th:taiguo'.split())
add('Yunjiema', 'https://yunjiema.net/{}haoma/', ' '.join(yun), yun)
add('Free Receive SMS', 'https://www.freereceivesms.com/{}/', 'ar at au bd be br ca ch cn co cz de dk ee eg es fi fr gb hk hr id ie il in ir it jp kr kz lt lv mm mo mu mx my ng nl no nz pe ph pk pl pt ro rs ru se th tr tw ua us ve vn za')
add('SMS Online Cloud', 'https://www.smsonline.cloud/country/{}', 'at br ca cn hk in id jp ng ru sg kr tw gb us', {k:v.replace(' ','%20') for k,v in COUNTRIES.items()})
add('Quackr', 'https://quackr.io/temporary-numbers/{}', 'au at be br ca cn dk fi fr de in id il it kr mx nl no pk pl ru es se ch tl gb us', {**{k:v.lower().replace(' ','-') for k,v in COUNTRIES.items()},'kr':'korea'})
add('Temp Number', 'https://www.temp-number.com/countries/?country={}', 'gb us ca pl pr fr lt ee nl be au', {k:v.replace(' ','%20') for k,v in COUNTRIES.items()})
add('SMS Receive Free', 'https://www.smsreceivefree.com/country/{}', 'ca us', {'ca':'canada','us':'usa'})
ORDER = sorted(COUNTRIES,key=COUNTRIES.get)
PAGE_SIZE = 12
WARNING = 'Public SMS inboxes are shared and are not private. Do not send sensitive messages or account verification codes to them. This directory never reads or forwards real SMS or OTPs.'


SERVICES = {
    'google': ('Google / Gmail', 'https://support.google.com/accounts/'),
    'instagram': ('Instagram', 'https://help.instagram.com/'),
    'facebook': ('Facebook', 'https://www.facebook.com/help/'),
    'tiktok': ('TikTok', 'https://support.tiktok.com/'),
    'whatsapp': ('WhatsApp', 'https://faq.whatsapp.com/'),
    'telegram': ('Telegram', 'https://telegram.org/faq'),
    'snapchat': ('Snapchat', 'https://help.snapchat.com/'),
    'x': ('X / Twitter', 'https://help.x.com/'),
}

def services_menu():
    rows = [
        [{'text': 'My private SMS number', 'callback_data': 'private_sms'}],
        [{'text': 'OTP tests', 'callback_data': 'otp_tests'}],
        [{'text': 'Telegram and account tools', 'callback_data': 'account_help'}],
    ]
    return ('Main menu\n\nDemo codes are for testing only. Private SMS transport test: '+('configured' if sms_test.ready() else 'not configured')+'.', {'inline_keyboard': rows})

def otp_tests():
    rows = [[{'text':'Free demo code','callback_data':'demo_otp'}],
            [{'text':'Private SMS transport test','callback_data':'private_test'}],
            [{'text':'Back','callback_data':'services'}]]
    return ('OTP tests\n\nGenerate a simulated code, or test real SMS delivery to your own number. Test codes cannot verify social-media accounts.', {'inline_keyboard':rows})

def account_help():
    buttons = [{'text': name, 'callback_data': 'help:'+key} for key,(name,url) in SERVICES.items()]
    rows = [buttons[i:i+2] for i in range(0,len(buttons),2)]
    rows.append([{'text': 'Back', 'callback_data': 'services'}])
    return ('Account help\n\nOfficial account support for each platform.', {'inline_keyboard': rows})

def platform_help(key):
    name,url = SERVICES[key]
    return (name+' - account support\n\nUse the platform\'s official verification and recovery process with a number you control. The bot does not obtain third-party login codes.', {'inline_keyboard': [[{'text': 'Official help', 'url': url}], [{'text': 'Back', 'callback_data': 'account_help'}]]})

class NoTempRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def temp_account_view(chat_id, user_id, page=0):
    """Read-only list of private rentals already assigned to the configured owner."""
    rows = [[{'text':'Back','callback_data':'private_sms'}]]
    title = 'My Temp Number account'
    owner = os.environ.get('TELEGRAM_OWNER_ID','').strip()
    if not owner.isascii() or not owner.isdecimal() or int(owner)<=0:
        return (title+'\n\nOwner access is not configured. Set TELEGRAM_OWNER_ID in Render first.', {'inline_keyboard':rows})
    if chat_id != int(owner) or user_id != int(owner):
        return (title+'\n\nOnly the configured owner may view this account.', {'inline_keyboard':rows})
    key = os.environ.get('TEMP_NUMBER_API_KEY','').strip()
    if not key:
        rows.insert(0,[{'text':'Temp Number account dashboard','url':'https://temp-number.com/'}])
        return (title+'\n\nNot connected. Configure your own REST API key securely in Render. This feature only lists existing private rentals; it does not buy numbers or access messages.', {'inline_keyboard':rows})
    try:
        req=urllib.request.Request('https://api.temp-number.com/v1/numbers',headers={'Authorization':'Bearer '+key,'Accept':'application/json'},method='GET')
        with urllib.request.build_opener(NoTempRedirect()).open(req,timeout=10) as res:
            data=res.read(1048577)
        if len(data)>1048576: raise ValueError('Response too large')
        body=json.loads(data)
        items=body.get('data') if isinstance(body,dict) else None
        if not isinstance(items,list): raise ValueError('Invalid response')
    except urllib.error.HTTPError as error:
        return (title+'\n\nProvider request failed (HTTP '+str(error.code)+'). Check your account settings and API key.', {'inline_keyboard':rows})
    except (OSError,ValueError,TypeError):
        return (title+'\n\nProvider unavailable or returned unexpected data. Try again later.', {'inline_keyboard':rows})
    records=[]
    for item in items:
        if not isinstance(item,dict): continue
        number=item.get('phone_number')
        if not isinstance(number,str) or not re.fullmatch(r'\+[1-9]\d{6,14}',number): continue
        country=item.get('country_code')
        country=country.lower() if isinstance(country,str) and re.fullmatch(r'[A-Za-z]{2}',country) else ''
        status=item.get('status')
        status=status if status in ('active','expired','cancelled','refunded') else 'unknown'
        records.append((COUNTRIES.get(country,country.upper() or 'Unknown country'),number,status))
    records.sort()
    size=12
    pages=max(1,(len(records)+size-1)//size)
    page=min(max(0,page),pages-1)
    lines=[title,'',f'{len(records)} private rentals on your account. Page {page+1}/{pages}.']
    last=None
    for country,number,status in records[page*size:(page+1)*size]:
        if country!=last:
            lines+=['',country]
            last=country
        lines.append(number+' | '+status)
    if not records: lines+=['','No private rentals were returned.']
    nav=[]
    if page: nav.append({'text':'Previous','callback_data':f'temp_account:{page-1}'})
    if page+1<pages: nav.append({'text':'Next','callback_data':f'temp_account:{page+1}'})
    if nav: rows.insert(0,nav)
    rows.insert(0,[{'text':'Refresh my rentals','callback_data':f'temp_account:{page}'}])
    lines+=['','Account list only. No purchases or SMS access.']
    return ('\n'.join(lines),{'inline_keyboard':rows})

def private_sms_setup(chat_id=None, user_id=None):
    cfg = sms_test.config()
    rows = []
    if not cfg:
        text = 'My private SMS number\n\nNo number is connected. Configure a dedicated number in your own Twilio account and the Render environment. No purchase will be made by this bot.'
        rows.append([{'text':'Twilio account console','url':'https://console.twilio.com/'}])
    elif cfg[0] != chat_id or cfg[0] != user_id:
        text = 'My private SMS number\n\nOnly the configured Telegram owner can view this number.'
    else:
        text = 'My private SMS number\n\nConfigured number: '+cfg[4]+'\nProvider: Twilio\nDelivery status: not verified until an SMS transport test succeeds.'
        rows.append([{'text':'Start private SMS test','callback_data':'private_test'}])
    rows.append([{'text':'My Temp Number account','callback_data':'temp_account:0'}])
    rows.append([{'text':'Back','callback_data':'services'}])
    return (text, {'inline_keyboard':rows})

def flag(code):
    return ''.join(chr(127397+ord(c)) for c in code.upper())

def menu(page=0):
    pages=(len(ORDER)+PAGE_SIZE-1)//PAGE_SIZE
    page=max(0,min(page,pages-1))
    codes=ORDER[page*PAGE_SIZE:(page+1)*PAGE_SIZE]
    buttons=[{'text':flag(k)+' '+COUNTRIES[k],'callback_data':'country:'+k} for k in codes]
    rows=[buttons[i:i+2] for i in range(0,len(buttons),2)]
    nav=[]
    if page: nav.append({'text':'< Previous','callback_data':f'page:{page-1}'})
    if page+1<pages: nav.append({'text':'Next >','callback_data':f'page:{page+1}'})
    if nav: rows.append(nav)
    rows.append([{'text':'Main menu','callback_data':'services'}])
    return f'Country directory | {len(ORDER)} countries and territories\nPage {page+1}/{pages}\nChoose a country or type its name.\n\n'+WARNING, {'inline_keyboard':rows}

def country_view(code):
    items=SOURCES[code]
    buttons=[[{'text':name,'url':url}] for name,url in items]
    buttons.append([{'text':'< All countries','callback_data':f'page:{ORDER.index(code)//PAGE_SIZE}'}])
    return f'{flag(code)} {COUNTRIES[code]}\n{len(items)} directory links (not live-verified).\n\n'+WARNING, {'inline_keyboard':buttons}

def demo_otp():
    code = f'{secrets.randbelow(1000000):06d}'
    return f'DEMO ONLY - not a real SMS\n\nExample OTP: {code}\n\nGenerated locally for testing. This code cannot verify any account.'

def match_country(text):
    t=text.strip().lower()
    t={'uk':'gb','usa':'us','united states of america':'us','czech republic':'cz','korea':'kr','macau':'mo'}.get(t,t)
    return next((k for k,v in COUNTRIES.items() if t in (k,v.lower())),None)

class TelegramError(Exception):
    pass

def request(token, method, payload=None):
    req=urllib.request.Request('https://api.telegram.org/bot'+token+'/'+method,data=json.dumps(payload or {}).encode(),headers={'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(req,timeout=25) as res: result=json.load(res)
    except urllib.error.HTTPError as e:
        raise TelegramError(f'Telegram returned HTTP {e.code} for {method}') from None
    except (OSError,ValueError):
        raise TelegramError(f'Connection or response error during {method}') from None
    if not result.get('ok'): raise TelegramError(f'Telegram rejected {method}')
    return result['result']

def handle(update, send, owner=None):
    callback=update.get('callback_query')
    if callback:
        send('answerCallbackQuery',{'callback_query_id':callback['id']})
        msg=callback.get('message',{})
        chat=msg.get('chat',{})
        if chat.get('type')!='private' or (owner and callback.get('from',{}).get('id')!=owner): return
        value=callback.get('data','')
        if value == 'private_test':
            sms_test.start(chat['id'],callback.get('from',{}).get('id'),send)
            return
        if value == 'demo_otp':
            send('sendMessage', {'chat_id':chat['id'], 'text':demo_otp()})
            return
        if value == 'services': text,markup=services_menu()
        elif value == 'account_help': text,markup=account_help()
        elif value == 'private_sms': text,markup=private_sms_setup(chat['id'],callback.get('from',{}).get('id'))
        elif value == 'otp_tests': text,markup=otp_tests()
        elif re.fullmatch(r'temp_account:\d{1,5}',value):
            text,markup=temp_account_view(chat['id'],callback.get('from',{}).get('id'),int(value.split(':',1)[1]))
        elif value.startswith('help:') and value[5:] in SERVICES: text,markup=platform_help(value[5:])
        elif value.startswith('country:') and value[8:] in COUNTRIES: text,markup=country_view(value[8:])
        elif re.fullmatch(r'page:\d{1,3}',value): text,markup=menu(int(value[5:]))
        else: return
        send('editMessageText',{'chat_id':chat['id'],'message_id':msg['message_id'],'text':text,'reply_markup':markup})
        return
    msg=update.get('message',{})
    chat=msg.get('chat',{})
    if chat.get('type')!='private' or not isinstance(msg.get('text'),str): return
    text=msg['text'].strip()
    if text=='/id':
        send('sendMessage',{'chat_id':chat['id'],'text':f"Your Telegram user ID: {msg.get('from',{}).get('id',chat['id'])}"})
        return
    if owner and msg.get('from',{}).get('id')!=owner: return
    if text and text.split(maxsplit=1)[0].split('@',1)[0].lower() == '/testotp':
        send('sendMessage', {'chat_id':chat['id'], 'text':demo_otp()})
        return
    command = text.split(maxsplit=1)[0].split('@',1)[0].lower() if text else ''
    if command == '/smstest':
        sms_test.start(chat['id'],msg.get('from',{}).get('id'),send)
        return
    if command in ('/services','/start','/new','/menu'):
        text,markup=services_menu()
    elif command == '/countries':
        text,markup=menu()
    elif command == '/help':
        text,markup=account_help()
    elif command in ('/private','/number'):
        text,markup=private_sms_setup(chat['id'],msg.get('from',{}).get('id'))
    elif command == '/otp':
        text,markup=otp_tests()
    elif command == '/mynumbers':
        text,markup=temp_account_view(chat['id'],msg.get('from',{}).get('id'))
    else:
        code=match_country(text)
        text,markup=country_view(code) if code else services_menu()
    send('sendMessage',{'chat_id':chat['id'],'text':text,'reply_markup':markup})
