(()=>{
  const mode=el('topMode'),mgmt=el('topMgmt'),wan=el('topWan'),review=el('topReview');
  const form=el('topForm'),save=el('topSave'),ack=el('topConfirmed');
  const vm=el('topMvid'),vw=el('topWvid');
  let source,revision,example,checked='';
  const single=()=>['vlan','shared'].includes(mode.value);
  const names={wifi:'Wi-Fi',ethernet:'Ethernet',virtual:'Ảo',other:'Khác'};
  const help={
    wifi:'Ưu tiên Wi-Fi cho dashboard và SSH. Cổng Ethernet dành riêng cho PPPoE.',
    dual:'Chọn hai cổng Ethernet khác nhau. Có thể dùng USB-LAN làm WAN.',
    vlan:'Cùng cổng vật lý, hai VLAN riêng. Cần switch hoặc router hỗ trợ 802.1Q.',
    shared:'Một card cho hai vai trò. Cần modem hỗ trợ đồng thời mạng quản trị và PPPoE passthrough.'
  };
  function clear(){
    checked='';save.disabled=true;review.replaceChildren();
    if(single())wan.value=mgmt.value;
  }
  function selectOptions(select,items,selected){
    select.replaceChildren();
    for(const d of items)node(select,'option',d.name+' · '+names[d.kind]+(d.usb?' USB':'')+(d.up?'':' · Down')).value=d.name;
    if(!items.length)node(select,'option','Thiếu card phù hợp').value='';
    if(items.some(d=>d.name===selected))select.value=selected;
  }
  function updateFields(){
    el('topCidrField').hidden=el('topCidr').disabled=el('topAddress').value==='dhcp';
    el('topBridgeField').hidden=single();
    el('topServiceField').hidden=el('topService').disabled=single()||el('topBridge').value!=='host';
    el('topCidr').required=!el('topCidr').disabled;
    el('topService').required=!el('topService').disabled;
  }
  el('topAddress').onchange=el('topBridge').onchange=updateFields;
  function populate(plan){
    const ethernet=source.devices.filter(d=>d.kind==='ethernet');
    const admins=mode.value==='wifi'?source.devices.filter(d=>d.kind==='wifi'):ethernet;
    const active=admins.find(d=>d.name===source.ssh)||admins.find(d=>source.defaults.includes(d.name))||admins.find(d=>d.up);
    selectOptions(mgmt,admins,plan?.management||active?.name);
    const candidates=ethernet.filter(d=>d.name!==mgmt.value&&d.name!==source.ssh&&!source.defaults.includes(d.name));
    selectOptions(wan,ethernet,plan?.uplink||(candidates.find(d=>d.up)||candidates[0])?.name);
    wan.disabled=single();
    el('topTags').hidden=vm.disabled=vw.disabled=mode.value!=='vlan';
    vm.value=plan?.management_vlan??10;vw.value=plan?.wan_vlan??20;
    el('topAck').hidden=!single();ack.checked=!!plan?.confirmed;
    el('topAckText').textContent=mode.value==='vlan'?'Đã xác nhận hỗ trợ VLAN trunk':'Đã xác nhận PPPoE passthrough và quản trị cùng cổng';
    el('topHelp').textContent=help[mode.value];
    el('topBridge').value=plan?.bridge||'unknown';
    el('topService').value=plan?.service_vlan??'';
    el('topAddress').value=plan?.address_mode||'dhcp';
    el('topCidr').value=plan?.management_cidr||'';
    el('topConsole').checked=!!plan?.console_ready;
    updateFields();clear();
    if(!mgmt.value||!wan.value||(mode.value==='dual'&&ethernet.length<2))
      review.textContent='Không đủ card cho mô hình này. Chọn mô hình khác hoặc nhập lại báo cáo.';
  }
  function render(plan){
    source=plan.report;
    mode.value=plan.mode;
    el('topOrigin').textContent=source.source==='linux'?'Báo cáo Linux · '+new Date(source.captured*1000).toLocaleString('vi-VN'):'Card mẫu · Không phải trạng thái thiết bị thật';
    el('topHost').textContent='Dashboard đang mở: '+location.origin;
    el('topNics').replaceChildren();
    for(const d of source.devices){
      const row=node(el('topNics'),'tr','');
      const flags=[source.ssh===d.name?'SSH':'',source.defaults.includes(d.name)?'Default':''].filter(Boolean);
      for(const text of [d.name,names[d.kind]+(d.usb?' USB':''),d.driver||'—',d.up?'Up':'Down',d.speed||'—',flags.join(' · ')||'—'])node(row,'td',text);
    }
    populate(plan);
  }
  function display(result){
    review.replaceChildren();
    node(review,'p',result.errors.length?'Không hợp lệ':result.warnings.length?'Còn mục cần xác minh · chỉ lưu bản nháp':'Đã kiểm tra cấu hình · chưa thử đường mạng');
    node(review,'strong','Quản trị: '+result.management+'  /  PPPoE: '+result.uplink);
    for(const msg of result.errors)node(review,'p',msg,'text-danger');
    for(const msg of result.warnings)node(review,'p','Lưu ý: '+msg);
  }
  function values(){
    return {report:source,mode:mode.value,management:mgmt.value,uplink:wan.value,
      address_mode:el('topAddress').value,management_cidr:el('topCidr').disabled?'':el('topCidr').value.trim(),
      bridge:single()?'unknown':el('topBridge').value,service_vlan:el('topService').disabled?null:Number(el('topService').value),
      console_ready:el('topConsole').checked,
      confirmed:single()&&ack.checked,management_vlan:vm.disabled?null:Number(vm.value),wan_vlan:vw.disabled?null:Number(vw.value)};
  }
  async function load(){
    const d=await api('network');
    revision=d.revision;example=d.example;
    el('topUndo').disabled=!d.can_undo;
    render(d.plan);display(d.review);
  }
  window.loadTopology=load;
  mode.onchange=()=>populate();
  el('topBox').onclick=()=>{
    const lan=source.devices.filter(d=>d.kind==='ethernet');
    const usb=lan.find(d=>d.usb),builtin=lan.find(d=>!d.usb);
    if(!usb||!builtin){
      clear();review.textContent='Cần Ethernet tích hợp và USB-LAN. Hãy nhập lại báo cáo sau khi cắm đủ hai cổng.';return;
    }
    mode.value='dual';
    populate({management:usb.name,uplink:builtin.name,address_mode:'dhcp'});
  };
  form.oninput=clear;
  el('topExample').onclick=()=>render({report:example,mode:'wifi'});
  el('topFile').onchange=attempt(async e=>{
    const input=el('topFile'),file=input.files[0];input.value='';
    if(!file||file.size>65536)throw Error('Chọn JSON tối đa 64 KiB.');
    const report=JSON.parse(await file.text());
    const clean=await api('network/inventory','POST',report);
    render({report:clean,mode:'wifi'});
  });
  el('topCheck').onclick=attempt(async()=>{
    clear();
    if(!form.reportValidity())return;
    const plan=values(),text=JSON.stringify(plan);
    const result=await api('network/check','POST',plan);
    if(JSON.stringify(values())!==text)return;
    display(result);
    if(!result.errors.length){
      checked=text;save.disabled=false;
      node(review,'p','Hợp lệ để lưu trong lab.','fw-bold');
    }
  });
  form.onsubmit=attempt(async()=>{
    const plan=values();
    if(checked!==JSON.stringify(plan))throw Error('Kiểm tra cấu hình trước khi lưu.');
    save.disabled=true;
    await api('network','PUT',{revision,plan});
    await load();notify('Đã lưu cấu hình mạng mô phỏng.');
  });
  el('topUndo').onclick=attempt(async()=>{
    if(!confirm('Khôi phục cấu hình mạng mô phỏng trước lần lưu gần nhất?'))return;
    await api('network/undo?revision='+revision,'POST');
    await load();notify('Đã hoàn tác cấu hình mạng.');
  });
})();
