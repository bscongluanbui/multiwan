let planned=false;
function drawRanges(wans,ranges,preview=false){
  if(planned&&!preview)return;
  el('rangeTitle').textContent=preview?'Xem trước · chưa lưu':'Cổng IPv6 đã lưu';
  el('v6rows').replaceChildren();
  wans.forEach((w,i)=>{
    for(const ep of ranges[i]){
      const tr=node(el('v6rows'),'tr','');
      for(const v of [w.label,ep.protocol.toUpperCase(),ep.port,masked?'•••':ep.source,masked?'•••':ep.network])node(tr,'td',v);
    }
  });
  if(!el('v6rows').children.length)node(node(el('v6rows'),'tr',''),'td','Chưa có cổng IPv6 khả dụng.').colSpan=5;
}
function hint(){
  const port=Number(el('v6port').value),count=Number(el('v6count').value);
  const both=el('v6protocol').value==='both', socks=Number(el('v6socks').value);
  el('v6socksField').hidden=el('v6socks').disabled=!both;
  el('v6portLabel').textContent=both?'Port HTTP IPv6 đầu tiên':'Port IPv6 bắt đầu';
  const len=Number(el('v6prefix').value.split('/')[1]);
  const room=len>=48&&len<=64?2**(64-len)-Number(el('v6index').value):0;
  const subnet=el('v6layout').value==='subnet';
  el('v6hint').textContent=(subnet?count+' subnet /64':'1 subnet /64')+' · '+count*(both?2:1)+' endpoint IPv6 · '+(both?'HTTP ':'')+port+' – '+(port+count-1)+(both?' · SOCKS5 '+socks+' – '+(socks+count-1):'')+(subnet?' · Còn '+Math.max(0,room)+' /64 từ chỉ số đầu':'');
  if(subnet&&room<count)el('v6hint').textContent+=' · Không đủ /64';
}
function selectLine(){
  const x=poolConfig.lines.find(x=>x.wan.wan_id===Number(el('v6wan').value));
  if(!x)return;
  const p=x.profile, plan=p.v6;
  el('v6prefix').value=p.prefix||'2001:db8:'+((x.wan.wan_id-1)%65535+1).toString(16)+'::/56';
  el('v6index').value=p.subnet;
  el('v6layout').value=plan.count?plan.layout:'subnet';
  el('v6protocol').value=plan.count?plan.protocol:'both';
  el('v6socks').value=plan.count&&plan.protocol==='both'?plan.socks_port:35001+64*poolConfig.lines.indexOf(x);
  el('v6count').value=plan.count||1;
  el('v6port').value=plan.count?plan.port:33001+64*poolConfig.lines.indexOf(x);
  el('v6clear').disabled=!plan.count;
  hint();
}
let poolConfig;
async function loadPool(){
  planned=false;
  if(!admin)return;
  poolConfig=await api('backup');
  const select=el('v6wan'),old=select.value;
  select.replaceChildren();
  for(const x of poolConfig.lines)node(select,'option',x.label).value=x.wan.wan_id;
  if([...select.options].some(o=>o.value===old))select.value=old;
  selectLine();
}
el('v6wan').onchange=selectLine;
el('v6form').oninput=()=>{hint();if(planned){planned=false;refresh()}};
async function applyPool(mode){
  if(mode!=='clear'&&!el('v6form').reportValidity())return;
  const data=await api('backup');
  const line=data.lines.find(x=>x.wan.wan_id===Number(el('v6wan').value));
  if(!line)throw Error('Hãy tạo hoặc chọn WAN trước.');
  const p=line.profile;
  if(mode==='clear'){
    if(!confirm('Xóa dải cổng IPv6 của '+line.label+'?'))return;
    p.v6.count=0;
  }else{
    p.v6={socks_port:el('v6socks').disabled?35001:Number(el('v6socks').value),count:Number(el('v6count').value),port:Number(el('v6port').value),
      layout:el('v6layout').value,protocol:el('v6protocol').value};
    p.prefix=el('v6prefix').value.trim();
    p.subnet=Number(el('v6index').value);
    if(p.family==='IPv4')p.family='Dual';
    data.settings.ipv6=true;
  }
  if(mode==='preview'){
    const rows=await api('ipv6/preview','POST',data);
    planned=true;drawRanges([line],[rows[line.wan.wan_id]],true);return;
  }
  await api('config','PUT',data);
  await loadPool();await refresh();notify(mode==='clear'?'Đã xóa dải IPv6.':'Đã lưu dải IPv6 mô phỏng.');
}
el('v6form').onsubmit=attempt(()=>applyPool('save'));
el('v6preview').onclick=attempt(()=>applyPool('preview'));
el('v6clear').onclick=attempt(()=>applyPool('clear'));
