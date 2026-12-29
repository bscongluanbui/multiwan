const el=id=>document.getElementById(id);
const verbs={start:'Bật',stop:'Tắt',reconnect:'Kết nối lại',delete:'Xóa'};
const states={queued:'Chờ xử lý',running:'Đang chạy',succeeded:'Thành công',failed:'Thất bại'};
let timer,revision=0;
async function api(path,method='GET',data){
  const res=await fetch('/api/v1/'+path,{method,headers:{'Content-Type':'application/json','X-MultiWAN':'demo','X-Setup':path==='login'?el('setupToken').value.trim():''},body:JSON.stringify(data)});
  if(res.status===401 && path!=='login'){location.reload();throw Error('Hết phiên')}
  const value=await res.json();
  if(!res.ok) throw Error(typeof value.detail==='string'?value.detail:'Kiểm tra lại dữ liệu.');
  return value;
}
function node(parent,tag,text,cls=''){
  const n=document.createElement(tag);n.textContent=text;n.className=cls;parent.append(n);return n;
}
async function change(path,method,data){
  el('error').textContent='';
  try{await api(path,method,data)}catch(e){el('error').textContent=e.message}
  await refresh();
}
async function refresh(){
  const version=++revision;
  clearTimeout(timer);
  let delay=5000;
  try{
    const {wans,jobs,settings,profiles,leases,down,v6_endpoints}=await api('overview');
    if(version!==revision)return;
    delay=settings.interval*1000;
    document.querySelector('header b').lastChild.textContent=settings.title;
    const count=wans.filter(w=>w.state==='ONLINE').length;
    el('online').textContent=count+' / '+wans.length;
    el('proxy').textContent=wans.reduce((n,w,i)=>n+(w.state==='ONLINE'?(profiles[i].family==='IPv6'?0:Number(profiles[i].http_enabled)+Number(profiles[i].socks_enabled))+v6_endpoints[i].length:0),0);
    drawPool(wans,profiles,leases);drawRanges(wans,v6_endpoints);
    el('total').textContent=wans.length+' / '+limit;
    el('add').disabled=wans.length>=limit;
    el('rows').replaceChildren();
    if(!wans.length)node(node(el('rows'),'tr',''),'td','Chưa có WAN. Chọn “Thêm WAN” để bắt đầu.','text-center').colSpan=5;
    for(const w of filtered(wans)){
      const row=node(el('rows'),'tr',''),on=w.state==='ONLINE';
      const name=node(row,'td',w.label);
      const p=profiles[wans.indexOf(w)];
      name.tabIndex=0;
      name.style.cursor='pointer';
      const detail=()=>{
        const i=wans.indexOf(w);
        el('detailTitle').textContent=w.label+' · WAN #'+w.id;
        el('detailBody').textContent=[w.state,p.family,masked?'•••':p.ipv4||'IPv4 chưa gán',
          leases[i].state,masked?'•••':leases[i].source||'IPv6 chưa gán',
          'HTTP IPv4 '+(p.family!=='IPv6'&&p.http_enabled?w.http:'tắt'),'SOCKS5 IPv4 '+(p.family!=='IPv6'&&p.socks_enabled?w.socks:'tắt'),
          'IPv6: '+(v6_endpoints[i].map(e=>e.protocol+' '+e.port).join(', ')||'—'),
          'Giới hạn '+p.max_connections+' kết nối'].join(' · ');
        el('details').showModal();
      };
      name.onclick=e=>{if(e.target.tagName!=='INPUT')detail()};
      name.onkeydown=e=>{if(e.key==='Enter')detail()};
      node(name,'small',masked?p.family:[p.ppp_ref,p.family,p.ipv4,p.prefix].filter(Boolean).join(' · '));
      if(!viewer){
        const cb=document.createElement('input');cb.type='checkbox';cb.checked=chosen.has(w.id);
        cb.onchange=()=>cb.checked?chosen.add(w.id):chosen.delete(w.id);name.prepend(cb);
      }
      node(node(row,'td',''),'span',w.busy?'Đang xử lý':on?'● Trực tuyến':w.state==='DISABLED'?'Đã tắt':'Cần kiểm tra',on?'pill on':'pill');
      for(const [proto,port] of [['http',p.family!=='IPv6'&&p.http_enabled?w.http:'—'],['socks5',p.family!=='IPv6'&&p.socks_enabled?w.socks:'—']]){
        const cell=node(row,'td',''),group=v6_endpoints[wans.indexOf(w)].filter(e=>e.protocol===proto);
        node(cell,'code',port);
        node(cell,'small',group.length?group[0].port+(group.length>1?'–'+group.at(-1).port:''):'—');
      }
      const actions=node(row,'td','');
      if(viewer){actions.textContent='Chỉ xem';continue}
      if(w.busy)delay=400;
      const broken=down.includes(w.id);
      const fault=node(actions,'button',broken?'Phục hồi':'Mất link');
      fault.disabled=!!w.busy;
      fault.onclick=()=>change('fault','POST',{wan_id:w.id,down:!broken});
      for(const action of (on?['reconnect','stop']:w.state==='DISABLED'?(admin?['start','delete']:['start']):['stop'])){
        const btn=node(actions,'button',verbs[action],'ms-2');
        btn.disabled=!!w.busy;
        btn.onclick=()=>{
          if(action==='delete'&&!confirm('Xóa '+w.label+'?'))return;
          actions.querySelectorAll('button').forEach(b=>b.disabled=true);
          if(action==='delete')change('wans/'+w.id,'DELETE');
          else change('jobs','POST',{wan_id:w.id,action,request_id:crypto.randomUUID()});
        };
      }
    }
    el('jobs').replaceChildren();
    for(const j of jobs){
      const item=node(el('jobs'),'div',verbs[j.action]+' · WAN #'+j.target_id);
      node(item,'small','#'+j.id+' · '+states[j.status]);
      if(j.trace)item.title=JSON.parse(j.trace).join(' → ');
      if(!viewer&&j.status==='queued')node(item,'button','Hủy').onclick=()=>change('cancel','POST',{request_id:j.request_id});
    }
    el('stamp').textContent='Cập nhật '+new Date().toLocaleTimeString('vi-VN');
  }catch(e){el('stamp').textContent='Mất kết nối · Đang thử lại'}
  finally{if(version===revision)timer=setTimeout(refresh,delay)}
}
el('add').onclick=()=>el('modal').showModal();
el('cancel').onclick=()=>el('modal').close();
el('form').onsubmit=e=>{
  e.preventDefault();
  const label=el('label').value.trim();

  el('modal').close();e.target.reset();change('wans','POST',{label});
};

