let viewer=false, admin=false, config;
const notify=msg=>el('notice').textContent=msg;
function attempt(fn){
  return async event=>{
    event?.preventDefault();
    notify('');
    try{await fn()}catch(e){notify(e.message)}
  };
}
async function boot(){
  const s=await api('session');
  if(!s.name){
    el('login').hidden=false;
    el('hint').textContent='Tên 3–32 ký tự (chữ Latin, số, dấu chấm, gạch ngang hoặc dưới). Mật khẩu tối thiểu 12 ký tự.';
    if(s.setup){el("tokenLabel").hidden=false;
      el('welcome').textContent='Thiết lập quản trị viên';
      el('enter').textContent='Tạo tài khoản và đăng nhập';
      el('password').autocomplete='new-password';
    }
    return;
  }
  viewer=s.role==='viewer';
  admin=s.role==='admin';
  document.querySelectorAll('.admin,#add').forEach(n=>n.hidden=!admin);
  document.querySelectorAll('.operate').forEach(n=>n.hidden=viewer);
  el('identity').textContent=s.name+' · Đăng xuất';
  el('workspace').hidden=false;
  await refresh();
}
el('signin').onsubmit=attempt(async()=>{
  await api('login','POST',{name:el('name').value,password:el('password').value});
  location.reload();
});
el('identity').onclick=attempt(async()=>{await api('logout','POST');location.reload()});
async function accounts(){
  await sessionList();
  const list=await api('users');
  el('accountList').replaceChildren();
  for(const u of list){
    const row=node(el('accountList'),'div',u.name+' · '+u.role,'bar');
    node(row,'button','Xóa').onclick=attempt(async()=>{
      if(confirm('Xóa tài khoản '+u.name+'?')){
        await api('users/'+encodeURIComponent(u.name),'DELETE');await accounts();
      }
    });
  }
}
el('userForm').onsubmit=attempt(async()=>{
  await api('users','POST',{name:el('newName').value,password:el('newPass').value,role:el('role').value});
  el('userForm').reset();await accounts();
});
function render(){
  const s=config.settings;
  el('title').value=s.title;el('interval').value=s.interval;el('ipv6').checked=s.ipv6;
  el('lines').replaceChildren();
  for(const line of config.lines){
    const p=line.profile;
    const block=node(el('lines'),'fieldset','');
    node(block,'h2','WAN #'+line.wan.wan_id+' · '+line.label);
    const grid=node(block,'div','','grid');
    function field(obj,key,text,type='text',placeholder=''){
      const label=node(grid,'label',text);
      const f=node(label,type==='select'?'select':'input','');
      if(type==='select'){
        for(const v of ['IPv4','IPv6','Dual'])node(f,'option',v).disabled=!s.ipv6&&v!=='IPv4';
      }else{f.type=type;f.placeholder=placeholder}
      f.value=obj[key]??'';
      f.oninput=()=>obj[key]=type==='number'?Number(f.value):f.value||(['ipv4','prefix'].includes(key)?null:'');
      return f;
    }
    field(line,'label','Tên WAN').required=true;

    for(const ep of line.wan.endpoints)field(ep,'port',ep.protocol.toUpperCase()+' IPv4','number').required=true;
    field(p,'family','Chế độ IP','select');
    field(p,'ipv4','IPv4 mẫu','text','192.0.2.1');
    field(p,'prefix','Prefix IPv6 mẫu','text','2001:db8:1::/56');
    field(p,'subnet','Chỉ số subnet /64','number');
    policyFields(grid,p,s,field);
    const status=node(block,'small','');
    function preview(){
      const len=Number(p.prefix?.split('/')[1]);
      status.textContent=!p.prefix?'NO_PD · Chưa có prefix mô phỏng':len>=48&&len<=64?
        (2**(64-len))+' subnet /64 lý thuyết · chỉ số 0–'+(2**(64-len)-1):'Kiểm tra độ dài prefix';
    }
    grid.addEventListener('input',preview);preview();
  }
}
for(const button of document.querySelectorAll('[data-tab]')){
  button.onclick=attempt(async()=>{
    const tab=button.dataset.tab;
    await openPanel(tab);
    if(tab==='accounts')await accounts();
    if(['network','system'].includes(tab)){config=await api('backup');render()}
    for(const b of document.querySelectorAll('[data-tab]')){
      b.classList.toggle('active',b===button);el(b.dataset.tab).hidden=b!==button;
    }
    if(tab==='home')await refresh();
  });
}
el('preferences').onsubmit=el('profiles').onsubmit=attempt(async()=>{
  config.settings={...config.settings,title:el('title').value,interval:Number(el('interval').value),ipv6:el('ipv6').checked};
  await api('config','PUT',config);await refresh();notify('Đã lưu cấu hình mô phỏng.');
});
el('download').onclick=attempt(async()=>{
  const data=await api('backup');
  const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
  const a=document.createElement('a');a.href=url;a.download='multiwan-demo.json';a.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
});
el('restore').onclick=attempt(async()=>{
  const file=el('file').files[0];
  if(!file||file.size>128000)throw Error('Chọn JSON tối đa 128 KB.');
  const data=JSON.parse(await file.text());
  if(await previewRestore(data)){
    await api('config?restore=true','PUT',data);await refresh();await archives();notify('Đã khôi phục cấu hình.');
  }
});

el('changePass').onclick=()=>el('passModal').showModal();
el('closePass').onclick=()=>el('passModal').close();
el('passForm').onsubmit=async e=>{
  e.preventDefault();
  try{
    await api('password','POST',{current:el('oldPass').value,replacement:el('replacement').value});
    location.reload();
  }catch(err){el('passError').textContent=err.message}
};
el('csv').onclick=attempt(async()=>{
  const data=await api('backup');
  const rows=['wan_id,protocol,port,family,example_ipv4,example_prefix,subnet_or_source,enabled'];
  for(const {wan,profile:p,enabled} of data.lines){
    for(const e of wan.endpoints){
      rows.push([wan.wan_id,e.protocol,e.port,'IPv4',p.ipv4,'','',enabled&&p.family!=='IPv6'&&(e.protocol==='http'?p.http_enabled:p.socks_enabled)].join(','));
    }
  }
  const view=await api('overview');
  view.wans.forEach((w,i)=>{
    for(const e of view.v6_endpoints[i])rows.push([w.id,e.protocol,e.port,'IPv6','',e.network,e.source,w.state==='ONLINE'].join(','));
  });
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([rows.join('\r\n')],{type:'text/csv'}));
  a.download='multiwan-simulation.csv';a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),1000);
});
