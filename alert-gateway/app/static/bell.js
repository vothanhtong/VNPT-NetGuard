// Chuông thông báo dùng chung cho NOC Dashboard và trang phiếu: mountBell(phần tử rỗng)
function mountBell(root){
  if(root.dataset.on) return; root.dataset.on=1;
  if(!document.getElementById("bell-css")){
    const st=document.createElement("style"); st.id="bell-css";
    st.textContent=`.bell{position:relative}.bell>button{position:relative}
    .bell .n{position:absolute;top:-6px;right:-6px;min-width:20px;height:20px;padding:0 5px;border-radius:10px;background:var(--crit);color:#fff;font:700 12px/20px var(--font-mono);text-align:center}
    .bell .box{position:absolute;right:0;top:calc(100% + 8px);width:min(380px,92vw);max-height:70vh;overflow:auto;background:var(--card);border:1px solid var(--line-strong);border-radius:12px;box-shadow:0 16px 40px rgba(0,0,0,.5);z-index:1200;white-space:normal}
    .bell .bh{display:flex;justify-content:space-between;align-items:center;padding:10px 14px;border-bottom:1px solid var(--line);font-weight:700}
    .bell .bh button{background:none;border:0;color:#93C5FD;font-size:13px}
    .bell .it{display:block;width:100%;text-align:left;background:none;border:0;border-bottom:1px solid var(--line);color:var(--fg-2);padding:10px 14px;font-size:14px;line-height:1.4}
    .bell .it:hover{background:var(--card-2)}.bell .it.new{color:var(--fg);box-shadow:inset 3px 0 0 var(--accent)}
    .bell .it small{display:block;color:var(--muted-fg);font-size:12px}
    @media (max-width:560px){.bell .box{position:fixed;left:4vw;right:4vw;top:64px;width:auto}}`;
    document.head.append(st);
  }
  const el=(tag,cls,text)=>{ const e=document.createElement(tag); if(cls) e.className=cls; if(text!=null) e.textContent=text; return e; };
  const btn=el("button","btn"), n=el("span","n"), box=el("div","box"); box.hidden=true; n.hidden=true;
  btn.type="button"; btn.setAttribute("aria-expanded","false");
  btn.innerHTML=`<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/></svg>`;
  btn.append(n); root.append(btn,box);
  const post=body=>fetch("/api/notifications/read",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
  let last="";
  async function load(){
    let d; try{ const r=await fetch("/api/notifications"); if(!r.ok) return; d=await r.json(); }catch{ return; }
    n.hidden=!d.unread; n.textContent=d.unread>99?"99+":d.unread;
    btn.setAttribute("aria-label",d.unread?`Thông báo, ${d.unread} tin chưa đọc`:"Thông báo");
    const sig=JSON.stringify(d); if(sig===last) return; last=sig;
    const head=el("div","bh"); head.append(el("span","","Thông báo"));
    if(d.unread){ const all=el("button","","Đánh dấu đã đọc hết"); all.onclick=async()=>{ await post({}); load(); }; head.append(all); }
    box.replaceChildren(head,...d.items.map(i=>{
      const b=el("button","it"+(i.read_at?"":" new"),i.text);
      b.append(el("small","",new Date(i.created_at*1000).toLocaleString("vi-VN",{hour12:false})));
      b.onclick=async()=>{ if(!i.read_at) await post({id:i.id}).catch(()=>{}); if(i.wo_id) location.href="/phieu?id="+i.wo_id; else load(); };
      return b; }));
    if(!d.items.length) box.append(el("div","empty","Chưa có thông báo"));
  }
  const show=on=>{ box.hidden=!on; btn.setAttribute("aria-expanded",on); };
  btn.onclick=()=>{ show(box.hidden); if(!box.hidden) load(); };
  document.addEventListener("click",e=>{ if(!root.contains(e.target)) show(false); });
  document.addEventListener("keydown",e=>{ if(e.key==="Escape") show(false); });
  load(); setInterval(load,10000);
}
