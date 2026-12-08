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
    return 'PASS: simulated pricing, insufficient funds, pilot authorization, XTR checkout, duplicate receipt, failed Gift review and pay-first refund'

if __name__=='__main__':
    print(run())
