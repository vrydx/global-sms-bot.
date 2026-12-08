import postgres from "npm:postgres@3.4.7";

const sql=postgres(Deno.env.get("SUPABASE_DB_URL")!, {
  max: 1, prepare: false, connect_timeout: 4, idle_timeout: 10,
});
const json=(data:unknown,status=200)=>Response.json(data,{status,headers:{"Cache-Control":"no-store"}});
const integer=(x:unknown,min=0,max=Number.MAX_SAFE_INTEGER)=>typeof x==="number" && Number.isSafeInteger(x) && x>=min && x<=max;
const str=(x:unknown,max=128)=>typeof x==="string" && x.length>0 && x.length<=max;
const payload=(x:unknown)=>typeof x==="string" && /^(premium|gift):[A-Za-z0-9_-]{20,60}$/.test(x);
const normalize=(row:any)=>row ? {...row,uid:Number(row.uid),created:Number(row.created)} : null;

Deno.serve(async(req)=>{
  if(req.method!=="POST") return json({error:"method"},405);
  const token=req.headers.get("x-shop-key")||"";
  if(!/^[a-f0-9]{64}$/.test(token)) return json({error:"unauthorized"},401);
  try {
    const digest=Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(token))),x=>x.toString(16).padStart(2,"0")).join("");
    const [auth]=await sql.unsafe("select key_hash from shop_private.bridge_auth where id=true");
    if(!auth || typeof auth.key_hash!=="string" || auth.key_hash.length!==64) return json({error:"unauthorized"},401);
    let diff=0;
    for(let i=0;i<64;i++) diff|=digest.charCodeAt(i)^auth.key_hash.charCodeAt(i);
    if(diff!==0) return json({error:"unauthorized"},401);
    const raw=await req.text();
    if(raw.length>4096) return json({error:"size"},413);
    const b=JSON.parse(raw);
    if(!b || typeof b!=="object") return json({error:"invalid"},400);
    if(b.op==="probe"){
      const [p]=await sql.unsafe("insert into shop_private.bridge_probe (id,checked_at) values (true,now()) on conflict (id) do update set checked_at=excluded.checked_at returning checked_at");
      await sql.unsafe("select id from shop_private.orders limit 1");
      await sql.unsafe("select charge from shop_private.receipts limit 1");
      return json({ok:true,checked_at:p.checked_at});
    }
    if(!integer(b.uid,1)) return json({error:"uid"},400);
    if(b.op==="orders"){
      const rows=await sql.unsafe("select months,price,state,kind,upgrade from shop_private.orders where uid=$1 order by created desc limit 10",[b.uid]);
      return json({rows});
    }
    if(!payload(b.id)) return json({error:"id"},400);
    if(b.op==="lookup"){
      const [row]=await sql.unsafe("select * from shop_private.orders where id=$1 and uid=$2",[b.id,b.uid]);
      return json({row:normalize(row)});
    }
    if(b.op==="create"||b.op==="request"){
      const premium=b.kind==="premium";
      const gift=b.kind==="gift";
      if((!premium&&!gift)|| !integer(b.price,1,100000)||!integer(b.cost,1,b.price)||
          (premium&&(![3,6,12].includes(b.months)||b.upgrade!==0||b.gift_id!==null||!b.id.startsWith("premium:")))||
          (gift&&(b.months!==0||![0,1].includes(b.upgrade)||typeof b.gift_id!=="string"||!/^\d{1,24}$/.test(b.gift_id)||!b.id.startsWith("gift:"))))
        return json({error:"order"},400);
      if(b.op==="request"){
        const out=await sql.begin(async(tx)=>{
          await tx.unsafe("set local lock_timeout='2000ms'");
          await tx.unsafe("select pg_advisory_xact_lock(176491572)");
          const [existing]=await tx.unsafe("select id from shop_private.orders where uid=$1 and state='requested' and kind=$2 and months=$3 and gift_id is not distinct from $4 and upgrade=$5 order by created desc limit 1",[b.uid,b.kind,b.months,b.gift_id,b.upgrade]);
          if(existing) return {ok:true,existing:true,id:existing.id};
          const [count]=await tx.unsafe("select count(*) as total from shop_private.orders where uid=$1 and state='requested' and created >= extract(epoch from now())::bigint-86400",[b.uid]);
          if(Number(count.total)>=10) return {ok:false,limit:true};
          const rows=await tx.unsafe("insert into shop_private.orders (id,uid,months,price,cost,created,state,kind,gift_id,upgrade) values ($1,$2,$3,$4,$5,extract(epoch from now())::bigint,'requested',$6,$7,$8) returning id",[b.id,b.uid,b.months,b.price,b.cost,b.kind,b.gift_id,b.upgrade]);
          return {ok:rows.length===1,id:b.id};
        });
        return json(out);
      }
      const rows=await sql.unsafe("insert into shop_private.orders (id,uid,months,price,cost,created,state,kind,gift_id,upgrade) values ($1,$2,$3,$4,$5,extract(epoch from now())::bigint,'new',$6,$7,$8) on conflict (id) do nothing returning id",[b.id,b.uid,b.months,b.price,b.cost,b.kind,b.gift_id,b.upgrade]);
      return json({ok:rows.length===1});
    }
    if(b.op==="reserve"){
      if(!integer(b.amount,1,100000)||!integer(b.balance)||!str(b.query_id)||b.currency!=="XTR") return json({ok:false});
      const ok=await sql.begin(async(tx)=>{
        await tx.unsafe("set local lock_timeout='2000ms'");
        await tx.unsafe("select pg_advisory_xact_lock(176491572)");
        const [r]=await tx.unsafe("select *, extract(epoch from now())::bigint as now_epoch from shop_private.orders where id=$1 and uid=$2",[b.id,b.uid]);
        if(!r||r.price!==b.amount) return false;
        if(r.state==="approved"&&r.query_id===b.query_id) return true;
        if(r.state!=="new"||Number(r.now_epoch)-Number(r.created)>1800) return false;
        const [res]=await tx.unsafe("select coalesce(sum(cost),0) as total from shop_private.orders where state in ('approved','delivering','review')");
        // Serialize orders financed by their own incoming payment.
        const [active]=await tx.unsafe("select count(*) as total from shop_private.orders where pay_first and state in ('approved','delivering','review')");
        if(Number(active.total)>0) return false;
        const payFirst=b.balance<Number(res.total)+r.cost;
        if(payFirst){
          if(b.pay_first!==true||r.price<r.cost||Number(res.total)!==0) return false;
          const [failed]=await tx.unsafe("select count(*) as total from shop_private.orders where pay_first and state in ('refunded','review')");
          if(Number(failed.total)>0) return false;
          // One real small Gift must succeed before enabling higher value checkouts.
          const [verified]=await tx.unsafe("select count(*) as total from shop_private.orders where pay_first and kind='gift' and upgrade=0 and cost<=50 and price<=55 and state='fulfilled'");
          if(Number(verified.total)===0&&(r.kind!=="gift"||r.upgrade!==0||r.cost>50||r.price>55)) return false;
        }
        if(r.kind==="gift"){
          if(b.gift_cost!==r.cost||!integer(b.gift_limit,1)) return false;
          const [count]=await tx.unsafe("select count(*) as total from shop_private.orders where kind='gift' and gift_id=$1 and state in ('approved','delivering','review')",[r.gift_id]);
          if(Number(count.total)>=b.gift_limit) return false;
        } else if(r.kind!=="premium") return false;
        await tx.unsafe("update shop_private.orders set state='approved',query_id=$1,pay_first=$3 where id=$2",[b.query_id,b.id,payFirst]);
        return true;
      });
      return json({ok});
    }
    if(b.op==="claim"){
      if(!integer(b.amount,1,100000)||!str(b.charge,256)||b.currency!=="XTR") return json({error:"receipt"},400);
      const out=await sql.begin(async(tx)=>{
        await tx.unsafe("set local lock_timeout='2000ms'");
        await tx.unsafe("select pg_advisory_xact_lock(176491572)");
        const [prior]=await tx.unsafe("select state from shop_private.receipts where charge=$1",[b.charge]);
        if(prior) return {duplicate:true};
        const [r]=await tx.unsafe("select * from shop_private.orders where id=$1",[b.id]);
        const valid=!!r&&r.state==="approved"&&Number(r.uid)===b.uid&&r.price===b.amount;
        const state=valid?"delivering":"review";
        await tx.unsafe("insert into shop_private.receipts (charge,uid,payload,amount,state) values ($1,$2,$3,$4,$5)",[b.charge,b.uid,b.id,b.amount,state]);
        if(valid) await tx.unsafe("update shop_private.orders set state='delivering',charge=$1 where id=$2",[b.charge,b.id]);
        return {duplicate:false,valid,row:valid?normalize(r):null};
      });
      return json(out);
    }
    if(b.op==="finish"){
      if(!str(b.charge,256)||!["fulfilled","review","refunded"].includes(b.state)) return json({error:"finish"},400);
      const ok=await sql.begin(async(tx)=>{
        await tx.unsafe("set local lock_timeout='2000ms'");
        await tx.unsafe("select pg_advisory_xact_lock(176491572)");
        const rows=await tx.unsafe("update shop_private.orders set state=$1 where id=$2 and uid=$3 and charge=$4 and state='delivering' returning id",[b.state,b.id,b.uid,b.charge]);
        if(rows.length!==1) return false;
        const receipts=await tx.unsafe("update shop_private.receipts set state=$1 where charge=$2 and uid=$3 and payload=$4 and state='delivering' returning charge",[b.state,b.charge,b.uid,b.id]);
        if(receipts.length!==1) throw Error("receipt mismatch");
        return true;
      });
      return json({ok});
    }
    return json({error:"operation"},400);
  } catch(_error) {
    return json({error:"unavailable"},503);
  }
});
