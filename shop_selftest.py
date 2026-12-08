"""Local checkout regression tests. No Telegram or database calls are made."""
import os
from unittest.mock import patch
import premium

def run():
    env={'PREMIUM_SALES_ENABLED':'1','PREMIUM_DB_MODE':'durable',
         'SHOP_BRIDGE_URL':'https://example.invalid','SHOP_BRIDGE_KEY':'0'*64,
         'PREMIUM_SUPPORT_USERNAME':'dt_571','SHOP_MARKUP_PERCENT':'10',
         'SHOP_PILOT_ONLY':'1','SHOP_PILOT_USER_ID':'42'}
    calls=[]
    record={}
    receipts=set()
    balance=0
    delivery=True

    def fake_api(method,payload=None):
        calls.append((method,payload or {}))
        if method=='getMyStarBalance': return {'amount':balance}
        if method in ('giftPremiumSubscription','sendGift'): return delivery
        if method=='getAvailableGifts':
            return {'gifts':[{'id':'123','star_count':50,'upgrade_star_count':100,'sticker':{'emoji':'🎁'}}]}
        return True

    def fake_bridge(op,**p):
        if op=='create':
            record[p['id']]={**p,'state':'new','created':0}
            return {'ok':True}
        if op=='lookup':
            return {'row':record.get(p['id'])}
        if op=='reserve':
            r=record.get(p['id'])
            pay_first=bool(r and p.get('pay_first') and p['balance']<r['cost'])
            ok=bool(r and r['uid']==p['uid'] and r['price']==p['amount'] and p['currency']=='XTR' and (p['balance']>=r['cost'] or pay_first))
            if ok:
                r['state']='approved'
                r['pay_first']=pay_first
            return {'ok':ok}
        if op=='claim':
            if p['charge'] in receipts: return {'duplicate':True}
            receipts.add(p['charge'])
            r=record.get(p['id'])
            valid=bool(r and r['state']=='approved' and r['uid']==p['uid'] and r['price']==p['amount'] and p['currency']=='XTR')
            if valid: r['state']='delivering'
            return {'valid':valid,'row':r if valid else None}
        if op=='finish':
            record[p['id']]['state']=p['state']
            return {'ok':True}
        raise AssertionError('Unexpected test operation')

    with patch.dict(os.environ,env,clear=True),patch.object(premium,'bridge',fake_bridge):
        def require(condition):
            if not condition: raise AssertionError('Shop regression check failed')
        require(premium.prices()=={3:1100,6:1650,12:2750})
        premium.invoice(42,42,3,1100,fake_api)
        require(not record and not any(m=='sendInvoice' for m,_ in calls))
        balance=1000
        premium.invoice(43,43,3,1100,fake_api)
        require(not record)
        premium.invoice(42,42,3,1100,fake_api)
        require(len(record)==1)
        oid=next(iter(record))
        invoice=[p for m,p in calls if m=='sendInvoice'][-1]
        require(invoice['currency']=='XTR' and invoice['payload']==oid)
        q={'id':'test-q','from':{'id':42},'currency':'XTR','total_amount':1100,'invoice_payload':oid}
        balance=0
        premium.precheckout(q,fake_api)
        require(calls[-1][1]['ok'] is False)
        balance=1000
        premium.precheckout(q,fake_api)
        require(calls[-1][1]['ok'] is True)
        msg={'from':{'id':42},'chat':{'id':42,'type':'private'},'successful_payment':{'telegram_payment_charge_id':'test-only-1','invoice_payload':oid,'total_amount':1100,'currency':'XTR'}}
        premium.payment(msg,fake_api)
        premium.payment(msg,fake_api)
        require(record[oid]['state']=='fulfilled')
        require(sum(m=='giftPremiumSubscription' for m,_ in calls)==1)
        premium.gift_invoice(42,42,'123',True,165,fake_api)
        gid=next(k for k in record if k.startswith('gift:'))
        premium.precheckout({**q,'id':'test-g','invoice_payload':gid,'total_amount':165},fake_api)
        require(calls[-1][1]['ok'] is True)
        delivery=False
        premium.payment({**msg,'successful_payment':{**msg['successful_payment'],'invoice_payload':gid,'telegram_payment_charge_id':'test-only-2','total_amount':165}},fake_api)
        require(record[gid]['state']=='review')
        require(sum(m=='sendGift' for m,_ in calls)==1)
        os.environ['SHOP_PAY_FIRST']='1'
        balance=0
        premium.gift_invoice(42,42,'123',False,55,fake_api)
        first=[k for k,v in record.items() if v['kind']=='gift' and v['price']==55][-1]
        premium.precheckout({**q,'id':'test-first','invoice_payload':first,'total_amount':55},fake_api)
        require(calls[-1][1]['ok'] is True)
        premium.payment({**msg,'successful_payment':{**msg['successful_payment'],'invoice_payload':first,'telegram_payment_charge_id':'test-only-3','total_amount':55}},fake_api)
        require(record[first]['state']=='refunded')
        require(sum(m=='refundStarPayment' for m,_ in calls)==1)
        os.environ['PREMIUM_SALES_ENABLED']='0'
        count=len(record)
        premium.invoice(42,42,3,1100,fake_api)
        require(len(record)==count)
    # Provider storefront regression: test only with synthetic catalog fixtures.
    import bot
    from decimal import Decimal
    sku='00000000-0000-4000-8000-000000000001'
    other='00000000-0000-4000-8000-000000000002'
    missing='00000000-0000-4000-8000-000000000003'
    catalog={'brands':[{'slug':'telegram-stars','name':'Telegram Stars','products':[{'skus':[
        {'sku_id':sku,'name':'100 Stars','kind':'fixed','stock':1,'price_usd':'2.00'},
        {'sku_id':missing,'name':'Unavailable','kind':'fixed','stock':0,'price_usd':'2.00'}]}]},
        {'slug':'pubg-mobile','name':'PUBG Mobile','products':[{'skus':[
        {'sku_id':other,'name':'UC units','kind':'unit','stock':1,'unit_price_usd':'0.02','min_qty':60},
        {'sku_id':other,'name':'Duplicate','kind':'fixed','stock':1,'price_usd':'9.00'}]}]}]}
    parsed=bot.yupay_catalog(catalog)
    require(len(parsed)==2)
    require(sum(len(entry[2]) for entry in parsed.values())==2)
    require(next(entry[2][0][2] for entry in parsed.values() if entry[1]=='telegram-stars')==Decimal('2.00'))
    require(next(entry[2][0][2] for entry in parsed.values() if entry[1]=='pubg-mobile')==Decimal('1.20'))
    require(bot.yupay_catalog({'data':catalog})==parsed)
    require(bot.usd_sale_quote(Decimal('2.00'),10)==Decimal('2.20'))
    require(bot.uzs_display(Decimal('2.20'),Decimal('12500'))=='27 500 so‘m')
    require(bot.fragment_valid_username('@example_user')=='example_user')
    require(bot.fragment_valid_username('https://bad.example') is None)
    with patch.object(bot,'fragment_key',return_value=''),patch.object(bot,'fragment_api',side_effect=AssertionError('Unexpected provider call')):
        title,markup=bot.fragment_quote_page('stars',100,'@example_user')
        require('pul olinmaydi' in title)
        title,markup=bot.fragment_quote_page('stars',1,'@example_user')
        require('noto‘g‘ri' in title)
    # Game-only menu and wallet lookups, using mock responses only.
    import ton_market
    require(bot.game_brand('pubg-mobile') and bot.game_brand('mobile-legends-global') and bot.game_brand('free-fire-id'))
    require(not bot.game_brand('amazon') and not bot.game_brand('telegram-stars'))
    require(len(bot.game_catalog(catalog))==1)
    amazon={'slug':'amazon','name':'Amazon','products':[{'skus':[{'sku_id':missing,'name':'Voucher','kind':'fixed','stock':1,'price_usd':'10'}]}]}
    require(len(bot.game_catalog({'brands':catalog['brands']+[amazon]}))==1)
    addr='0:'+'ab'*32
    require(ton_market.wallet_address(addr)==addr)
    require(not ton_market.wallet_address('invalid'))
    with patch.object(ton_market,'request',return_value={'address':addr,'balance':175000}):
        require(ton_market.wallet_balance(addr)==Decimal('0.000175'))
    with patch.object(ton_market,'request',return_value={'balances':[{'balance':'1234000','jetton':{'address':addr,'symbol':'USDT','decimals':6,'verification':'whitelist'}}]}):
        require(ton_market.wallet_tokens(addr)==[('USDT','1.234',addr,True)])
    return 'PASS: simulated pricing, insufficient funds, pilot authorization, XTR checkout, duplicate receipt, failed Gift review and pay-first refund; provider catalog, stock filtering, duplicate SKU, UZS markup, safe Stars quotes, game-only filter and TON wallet/token parsing'

if __name__=='__main__':
    print(run())
