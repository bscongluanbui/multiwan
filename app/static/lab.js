const chosen=new Set();
let masked=false, chartTimer;
function filtered(wans){
  const q=el('search').value.trim().toLowerCase();
  const key=el('sort').value;
  return wans.filter(w=>String(w.id).includes(q)||w.label.toLowerCase().includes(q))
    .sort((a,b)=>key==='name'?a.label.localeCompare(b.label):key==='state'?a.state.localeCompare(b.state):a.id-b.id);
}
function download(text,name){
  const link=document.createElement('a');
  link.href=URL.createObjectURL(new Blob([text],{type:'text/plain;charset=utf-8'}));
  link.download=name;link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1000);
}
el('search').oninput=el('sort').onchange=refresh;
el('mask').onclick=()=>{masked=!masked;refresh()};
document.body.classList.toggle('dark',localStorage.mwTheme==='dark');
el('theme').onclick=()=>localStorage.mwTheme=document.body.classList.toggle('dark')?'dark':'light';
for(const [id,action] of [['bulk','start'],['halt','stop']]){
  el(id).onclick=attempt(async()=>{
    if(!chosen.size)return notify('Hãy chọn WAN.');
    if(!confirm(verbs[action]+' '+chosen.size+' WAN mô phỏng?'))return;
    for(const wid of [...chosen]){
      await api('jobs','POST',{wan_id:wid,action,request_id:crypto.randomUUID()});
      chosen.delete(wid);
    }
    await refresh();
  });
}
function drawPool(wans,profiles,leases){
  for(const id of chosen)if(!wans.some(w=>w.id===id))chosen.delete(id);
  el('alloc').replaceChildren();
  wans.forEach((w,i)=>{
    const item=leases[i],p=profiles[i],tr=node(el('alloc'),'tr','');
    const until=p.valid_until?new Date(p.valid_until*1000).toLocaleString('vi-VN'):'—';
    for(const value of [w.label,item.state,item.capacity,masked?'•••':item.network,masked?'•••':item.source,until])
      node(tr,'td',value??'—');
  });
}
function policyFields(grid,p,settings,field){
  for(const [key,title] of [['http_enabled','Bật HTTP IPv4'],['socks_enabled','Bật SOCKS5 IPv4']]){
    const label=node(grid,'label',title+' ');
    const check=node(label,'input','');check.type='checkbox';check.checked=p[key];
    check.onchange=()=>p[key]=check.checked;
  }
  for(const kind of ['ppp','proxy']){
    const select=node(node(grid,'label',kind==='ppp'?'Hồ sơ PPPoE':'Hồ sơ Proxy'),'select','');
    node(select,'option','Chưa gán').value='';
    for(const a of settings.accounts)if(a.kind===kind)node(select,'option',a.alias);
    select.value=p[kind+'_ref'];select.onchange=()=>p[kind+'_ref']=select.value;
  }
  field(p,'lan','LAN được phép · CIDR');
  field(p,'max_connections','Giới hạn kết nối','number');
  for(const [key,title] of [['preferred_until','Ưu tiên đến'],['valid_until','Hết hạn lúc']]){
    const f=node(node(grid,'label',title+' (giờ máy)'),'input','');f.type='datetime-local';
    const d=new Date(p[key]*1000);
    if(p[key])f.value=new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16);
    f.onchange=()=>p[key]=f.value?Date.parse(f.value)/1000:0;
  }
}
async function policies(){
  const data=await api('backup'),stored=await api('secret');
  el('mainPPP').checked=!data.settings.primary_ppp;
  credentialLabels();
  el('refs').replaceChildren();el('endpoints').replaceChildren();
  for(const a of data.settings.accounts){
    const ref=a.kind+'.'+a.alias;
    const main=a.kind==='ppp'&&data.settings.primary_ppp===a.alias;
    const row=node(el('refs'),'div',ref+(main?' · PPPoE chính':'')+' · '+a.limit+' WAN · '+(stored.includes(ref)?'Đã lưu mật khẩu':'Chưa có mật khẩu'),'bar');
    if(a.kind==='ppp'&&!stored.includes('user:'+ref))node(row,'small','Chưa nhập tên đăng nhập');
    node(row,'button','Sửa').onclick=attempt(async()=>{
      const login=await api('secret/'+ref);
      el('kind').value=a.kind;credentialLabels();
      el('secret').value='';el('pppUsername').value=login.username;
      el('mainPPP').checked=main;el('alias').value=a.alias;el('lineLimit').value=a.limit;
      el('pppUsername').focus();
    });
    node(row,'button','Xóa').onclick=attempt(async()=>{
      if(!confirm('Xóa '+ref+' và mật khẩu mẫu?'))return;
      const current=await api('backup');
      if(main)current.settings.primary_ppp='';
      current.settings.accounts=current.settings.accounts.filter(x=>x.alias!==a.alias||x.kind!==a.kind);
      await api('config','PUT',current);await policies();
    });
  }
  const text=[];
  for(const line of data.lines){
    for(const e of line.wan.endpoints){
      const p=line.profile,enabled=p.family!=='IPv6'&&(e.protocol==='http'?p.http_enabled:p.socks_enabled);
      const value='WAN '+line.wan.wan_id+' · '+e.protocol+' :'+e.port+' · IPv4'+' · '+(enabled?'Bật':'Tắt');
      const row=node(el('endpoints'),'div',value,'bar');
      node(row,'button','Sao chép').onclick=attempt(async()=>{await navigator.clipboard.writeText(value);notify('Đã sao chép.')});
      text.push(value);
    }
  }
  const view=await api('overview');
  view.wans.forEach((w,i)=>{
    for(const e of view.v6_endpoints[i]){
      const value='WAN '+w.id+' · IPv6 '+e.protocol+' :'+e.port+' · '+e.source;
      node(el('endpoints'),'div',value);text.push(value);
    }
  });
  el('txt').onclick=()=>download(text.join('\r\n'),'multiwan-demo.txt');
}
function credentialLabels(){
  const ppp=el('kind').value==='ppp';
  el('mainLabel').hidden=!ppp;
  el('loginLabel').textContent=ppp?'Tên đăng nhập PPPoE':'Tên đăng nhập Proxy (tùy chọn)';
  el('passwordLabel').textContent=ppp?'Mật khẩu PPPoE mẫu':'Mật khẩu Proxy mẫu';
  el('pppUsername').required=ppp;
}
el('kind').onchange=()=>{
  credentialLabels();el('pppUsername').value='';el('secret').value='';
};
el('credential').onsubmit=attempt(async()=>{
  const current=await api('backup');
  const a={kind:el('kind').value,alias:el('alias').value,limit:Number(el('lineLimit').value)};
  const list=current.settings.accounts;
  const old=list.find(x=>x.kind===a.kind&&x.alias===a.alias);
  if(old)old.limit=a.limit;else list.push(a);
  if(a.kind==='ppp'){
    const previous=current.settings.primary_ppp;
    if(el('mainPPP').checked){
      current.settings.primary_ppp=a.alias;
      for(const x of current.lines)if(!x.profile.ppp_ref||x.profile.ppp_ref===previous)x.profile.ppp_ref=a.alias;
    }else if(previous===a.alias)current.settings.primary_ppp='';
  }
  const username=el('pppUsername').value.trim();
  if(a.kind==='ppp'&&(!username||/\s/.test(username)))throw Error('Nhập tên đăng nhập PPPoE không có khoảng trắng.');
  const credentials={username:username||null,secret:el('secret').value||null};
  if(username||credentials.secret)await api('account','PUT',{config:current,ref:a.kind+'.'+a.alias,credentials});
  else await api('config','PUT',current);
  el('credential').reset();await policies();notify('Đã lưu hồ sơ.');
});
async function sessionList(){
  el('sessions').replaceChildren();
  for(const s of await api('sessions')){
    const row=node(el('sessions'),'div',s.name+' · '+Math.ceil(s.seconds/60)+' phút '+(s.current?' · Hiện tại':''),'bar');
    if(!s.current)node(row,'button','Thu hồi').onclick=attempt(async()=>{await api('sessions/'+s.id,'DELETE');await sessionList()});
  }
}
async function previewRestore(data){
  const current=await api('backup');
  const diff=await api('preview','POST',data);
  return confirm('Thêm '+diff.added+', xóa '+diff.removed+', sửa '+diff.changed+'. Khôi phục '+data.lines.length+' WAN thay cho '+current.lines.length+' WAN, '+(data.settings.accounts?.length||0)+' hồ sơ? Tự lưu cấu hình cũ. Xóa mật khẩu mẫu, tác vụ và lưu lượng. Giữ người dùng.');
}
async function archives(){
  el('archives').replaceChildren();
  for(const a of await api('archives')){
    const row=node(el('archives'),'div',new Date(a.ts*1000).toLocaleString('vi-VN')+' · '+a.reason+' · SHA256 '+a.digest.slice(0,12),'bar');
    node(row,'button','Tải JSON').onclick=attempt(async()=>download(JSON.stringify(await api('archives/'+a.id)),'backup-'+a.id+'.json'));
    node(row,'button','Khôi phục').onclick=attempt(async()=>{
      const d=await api('archives/'+a.id);
      if(await previewRestore(d)){await api('config?restore=true','PUT',d);await refresh();await archives();notify('Đã khôi phục.') }
    });
  }
}
el('archive').onclick=attempt(async()=>{await api('archives','POST');await archives()});
async function logs(){
  const list=await api('audit?level='+el('level').value+'&wid='+Number(el('logWan').value)+'&hours='+Number(el('logHours').value));
  el('history').replaceChildren();
  for(const item of list){
    const row=node(el('history'),'tr','');
    for(const v of [new Date(item.ts*1000).toLocaleString('vi-VN'),item.level,item.actor,item.action,item.target??'—'])node(row,'td',v);
  }
  el('diag').onclick=attempt(async()=>download(JSON.stringify({system:await api('monitor'),events:list.map(({actor,...rest})=>rest)},null,2),'diagnostics.json'));
}
el('reloadLogs').onclick=attempt(logs);
async function monitor(){
  const data=await api('monitor?wid='+el('metricWan').value+'&hours='+el('hours').value);
  el('meters').replaceChildren();el('transport').textContent=data.transport;
  for(const value of ['CPU '+data.cpu+'%','RAM '+data.memory+'%','Đĩa '+data.disk+'%','Nhiệt '+(data.temperature===null?'N/A':data.temperature+' °C'),'Uptime '+data.uptime+' s'])node(el('meters'),'article',value);
  const c=el('chart'),ctx=c.getContext('2d');
  ctx.clearRect(0,0,c.width,c.height);
  const points=data.series,peak=Math.max(1,...points.map(v=>Math.max(v.rx,v.tx)));
  for(const [field,color] of [['rx','#10a794'],['tx','#ef9944']]){
    ctx.beginPath();ctx.strokeStyle=color;ctx.lineWidth=3;
    points.forEach((v,i)=>ctx.lineTo(points.length>1?i*915/(points.length-1):5,201-190*v[field]/peak));
    if(points.length===1)ctx.lineTo(40,201-190*points[0][field]/peak);
    ctx.stroke();
  }
  const total=k=>(points.reduce((n,v)=>n+v[k],0)/1e6).toFixed(2);
  el('summary').textContent='RX (xanh) '+total('rx')+' MB · TX (cam) '+total('tx')+' MB · '+points.length+' phút có mẫu';
}
el('hours').onchange=el('metricWan').onchange=attempt(monitor);
async function openPanel(tab){
  clearInterval(chartTimer);
  planned=false;
  if(tab==='pool'){await loadPool();await refresh()}
  if(tab==='monitor'){
    el('metricWan').length=1;
    for(const w of (await api('overview')).wans)node(el('metricWan'),'option',w.label).value=w.id;
    await monitor();chartTimer=setInterval(attempt(monitor),5000);
  }
  if(tab==='topology')await window.loadTopology();
  if(tab==='logs')await logs();
  if(tab==='copies')await archives();
  if(tab==='policies')await policies();
}
window.addEventListener('DOMContentLoaded',attempt(boot));
