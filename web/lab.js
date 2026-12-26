'use strict';
const $ = q => document.querySelector(q);
const app = $('#app'), dialog = $('dialog');
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => '&#'+c.charCodeAt(0)+';');
const icon = n => '<svg aria-hidden="true"><use href="/icons.svg#'+n+'"/></svg>';
const btn = (action,i,label,cls='',tip=label) =>
  `<button type="button" class="${cls}" data-action="${action}" title="${tip}" aria-label="${tip}">${icon(i)}${label}</button>`;
const brand = '<div class="brand">'+icon('square-terminal')+'Codex Bundle</div>';
const names = {free:'未绑定',bound:'待下发',pending:'待领取',claimed:'已领取',expired:'已过期',revoked:'已撤回'};
let key = sessionStorage.getItem('admin') || '';
let data, tab='accounts', query='', filter='', timer;
const date = t => t ? new Date(t*1000).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}) : '暂无记录';
function toast(message) {
  if(dialog.open){
    dialog.querySelector('.error').textContent=message;
    return;
  }
  clearTimeout(timer);
  $('output').hidden=false;
  $('output').textContent=message;
  timer=setTimeout(()=> $('output').hidden=true,4000);
}
async function request(action, payload={}) {
  const res=await fetch('/api/'+action,{method:'POST',headers:{'Content-Type':'application/json',
    ...action==='redeem'?{}:{'X-Lab-Admin':key}},body:JSON.stringify(payload)});
  if (!res.ok) throw Error((await res.json()).error || '操作失败');
  return action==='redeem'?res.blob():res.json();
}
function gate(content) {
  app.innerHTML='<main class="gate">'+brand+'<section>'+content+'</section></main>';
}
function login() {
  gate(`<form><h1>管理台登录</h1><label>管理密钥<input type="password" required autofocus placeholder="输入本机管理密钥"></label>
    <p>密钥文件　<code>.work/lab/admin.key</code></p>
    <button class="primary">${icon('key-round')}进入管理台</button></form>`);
  $('form').onsubmit=async e=>{
    e.preventDefault();
    key=$('input').value.trim();
    try {await refresh();sessionStorage.setItem('admin',key)} catch(error){toast(error.message)}
  };
}
async function download(token) {
  const file=await request('redeem',{token});
  const link=document.createElement('a');
  link.href=URL.createObjectURL(file); link.download='LabCodex.zip';
  link.click();setTimeout(()=>URL.revokeObjectURL(link.href),30000);
}
function receive() {
  const token=location.hash.slice(1);
  history.replaceState(null,'','/receive');
  gate(`<h1>领取个人启动包</h1><p>Codex CLI　·　Windows / macOS / WSL</p>
    <button class="primary">${icon('download')}领取并下载</button>`);
  $('button').onclick=async e=>{
    e.target.closest('button').disabled=true;
    try {
      await download(token);
      gate('<h1>已领取</h1><p>LabCodex.zip 已开始下载。请按包内的使用说明启动。</p>');
    } catch (err) {gate('<h1>暂时无法领取</h1><p>'+esc(err.message)+'</p>')}
  };
}
async function refresh() {
  data=await request('overview');
  render();
}
function render() {
  const audit=tab==='history', items=data.items;
  const stats=[['账号总数','square-terminal',items.length],['已绑定人员','users',items.filter(x=>x.member).length],
    ['等待领取','send',items.filter(x=>x.phase==='pending').length],['已领取','circle-check',items.filter(x=>x.phase==='claimed').length]];
  app.innerHTML=`<header><div>${brand}<nav>${btn('accounts','users','账号管理',audit?'':'active')}${btn('history','history','操作记录',audit?'active':'')}</nav>
    <div class="right"><span>${icon('shield-check')}管理员</span>${btn('logout','log-out','','','退出登录')}</div></div></header>
  <main><div class="title"><h1>${audit?'操作记录':'账号管理'}</h1>${btn('refresh','refresh-cw','','','刷新列表')}
  ${audit?'':btn('add','plus','添加账号','primary')}</div>
  ${audit?'':'<div class="stats">'+stats.map(([label,i,n])=>`<div>${icon(i)}<span>${label}</span><strong>${n}</strong></div>`).join('')+'</div>'}
  <div class="tools"><label class="search">${icon('search')}<input type="search" aria-label="搜索" placeholder="搜索账号、姓名或学号" value="${esc(query)}"></label>
  <select aria-label="筛选"><option value="">${audit?'全部操作':'全部状态'}</option>
  ${Object.entries(audit?{'创建':'创建','绑定':'绑定','下发':'下发','领取':'领取','撤回':'撤回','解绑':'解绑'}:names).map(([k,v])=>`<option value="${k}" ${filter===k?'selected':''}>${v}</option>`).join('')}</select>
  <small>${audit?'最近 200 条':data.managed?'已接入设备管理':'启动包模式'} · ${data.publicUrl?'外部领取':'本地下载'}</small></div>
  <div class="scroll"><table><thead><tr>${(audit?['操作时间','操作','账号','姓名','学号 / 工号']:['账号','使用人员','启动方式','下发状态','最近更新','操作']).map(t=>'<th>'+t+'</th>').join('')}</tr></thead>
  <tbody></tbody></table></div><div id="empty"></div><footer></footer></main>`;
  $('input').oninput=e=>{query=e.target.value;rows()};
  $('select').onchange=e=>{filter=e.target.value;rows()};
  rows();
}
function rows() {
  const audit=tab==='history';
  const list=(audit?data.events:data.items).filter(r=>(!filter||filter===(audit?r.action:r.phase)) &&
    [r.profile,r.student,r.member].some(s=>s?.toLowerCase().includes(query.trim().toLowerCase())));
  $('tbody').innerHTML=list.map(r=>audit?
    `<tr><td>${date(r.stamp)}</td><td>${r.action}</td><td>${esc(r.profile)}</td><td>${esc(r.member)}</td><td>${esc(r.student)}</td></tr>`:
    `<tr data-profile="${esc(r.profile)}"><td><b>${esc(r.profile)}</b><small class="${r.ready?'':'warn'}">${r.missing?'目录缺失':r.ready?'有登录文件':'未登录'}</small></td>
      <td>${r.member?esc(r.member)+'<small>'+esc(r.student)+'</small>':'未分配'}</td>
      <td>${r.alias?icon('server')+esc(r.alias):r.member?icon('monitor')+'本机':'–'}</td>
      <td><span class="tag ${r.phase}">${names[r.phase]}</span></td><td>${date(r.updated)}</td><td>
      ${!r.member?(!r.ready?btn('add','key-round','登录指引','soft'):'')+btn('bind','user-plus','绑定','soft'):((r.ready?btn('issue','send',['pending','claimed'].includes(r.phase)?'重新下发':'一键下发','soft'):btn('add','key-round','登录指引','soft'))+
      (['bound','revoked'].includes(r.phase)?btn('unbind','unlink','','','解除绑定'):btn('revoke','undo-2','','','撤回下发')))}</td></tr>`).join('');
  $('#empty').innerHTML=list.length?'':`<div class="empty">${icon('inbox')}<h3>${query||filter?'无匹配结果':audit?'暂无操作记录':'当前仓库没有账号'}</h3>
    ${query||filter?btn('clear','refresh-cw','清除筛选'):audit?'':btn('add','plus','添加第一个账号','soft')}</div>`;
  $('footer').textContent='共 '+list.length+' 条';
}
function modal(title,content,confirm,submit) {
  dialog.innerHTML=`<form><div class="title"><h2>${esc(title)}</h2>${btn('close','x','','','关闭')}</div>${content}
  <div class="error" role="alert"></div>
  ${confirm?'<div class="bottom">'+btn('close','x','取消')+'<button class="primary">'+esc(confirm)+'</button></div>':''}</form>`;
  dialog.showModal();
  dialog.querySelector('form').onsubmit=async e=>{
    e.preventDefault();
    const button=e.submitter;
    if(button)button.disabled=true;
    try{await submit(Object.fromEntries(new FormData(e.target)))}catch(err){
      dialog.querySelector('.error').textContent=err.message;
    }finally{if(button)button.disabled=false}
  };
}
function issued(result) {
  const url=(data.publicUrl||location.origin)+'/receive#'+result.token;
  modal('启动包已生成',`<p>单次领取 · ${date(result.expires)} 失效</p>`+
    (data.publicUrl?`<input readonly aria-label="领取链接" value="${esc(url)}">${btn('copy','copy','复制领取链接','primary')}`:
      '<p>仅限本机下载，下载后请单独发送给对应学生。</p>')+
    btn('download','download',data.publicUrl?'代为领取':'下载启动包',data.publicUrl?'':'primary'),null);
  dialog.querySelector('[data-action=download]').onclick=async e=>{
    const b=e.target.closest('button');b.disabled=true;
    try{await download(result.token);dialog.close();await refresh()}catch(err){toast(err.message);b.disabled=false}
  };
}
document.addEventListener('click', async e=>{
  const b=e.target.closest('button[data-action]');
  if(!b)return;
  const a=b.dataset.action;
  const r=data?.items.find(x=>x.profile===b.closest('tr')?.dataset.profile);
  try{
    if(a==='close')return dialog.close();
    if(a==='copy'){await navigator.clipboard.writeText(dialog.querySelector('input,pre').value||dialog.querySelector('pre').textContent);return toast('已复制')}
    if(a==='logout'){sessionStorage.removeItem('admin');location.reload();return}
    if(a==='refresh'){await refresh();return toast('列表已更新')}
    if(['accounts','history','clear'].includes(a)){
      query=filter='';if(a!=='clear')tab=a;return refresh().catch(err=>toast(err.message));
    }
    if(a==='add'){
      const guide=name=>modal('账号登录',`<p>在仓库目录的终端运行，完成浏览器验证后刷新列表。</p><pre>./bin/codex-profile run ${esc(name)} -- login</pre>${btn('copy','copy','复制命令','primary')}`,null);
      if(r)return guide(r.profile);
      modal('添加账号','<label>账号代号<input name="profile" placeholder="research-01" maxlength="128" required autofocus></label>','创建账号',async form=>{
        await request('init',form);
        await refresh();
        guide(form.profile);
      });
      return;
    }
    if(!r)return;
    if(a==='bind')return modal('绑定人员 · '+r.profile,`<label>姓名<input name="member" maxlength="48" required autofocus></label>
      <label>学号 / 工号<input name="student" maxlength="48" required></label>
      <label>启动方式<select id="mode"><option>本机预配置</option><option>独立 SSH 环境</option></select></label>
      <label hidden id="alias">SSH 主机别名<input name="alias" placeholder="lab-01"></label>
      <p id="hint">需提前在学生电脑配置 .lab-codex。启动包不含登录凭据。</p>`,'确认绑定',async form=>{
        await request(a,{...form,profile:r.profile});dialog.close();await refresh();toast('绑定成功')
      });
    const payload={profile:r.profile,student:r.student};
    if(a==='issue'){
      b.disabled=true;
      const result=await request(a,payload);
      if(data.publicUrl)issued(result);
      else {
        await download(result.token);
        toast('启动包已下载，请单独发给对应学生');
      }
      await refresh();
    }
    if(['revoke','unbind'].includes(a)){
      const title=a==='revoke'?'撤回下发':'解除绑定';
      modal(title,`<p>${esc(r.profile)} · ${esc(r.member)}（${esc(r.student)}）</p><p>${a==='unbind'?'保留操作记录和原账号文件。':
        '待领取链接立即作废。'+(data.managed?'同时请求设备管理程序撤权。':'已下载的启动包、SSH 和 GPT 会话仍需另行回收。')}</p>`,title,
        async()=>{await request(a,payload);dialog.close();await refresh();toast('操作成功')});
    }
  }catch(err){toast(err.message)}finally{b.disabled=false}
});
dialog.addEventListener('change',e=>{
  if(e.target.id!=='mode')return;
  const ssh=e.target.selectedIndex===1;
  $('#alias').hidden=!ssh;
  $('#alias input').required=ssh;
  $('#alias input').disabled=!ssh;
  $('#hint').textContent=ssh?'仅限该学生的独立主机。不要使用存放所有账号的管理员环境。':'需提前在学生电脑配置 .lab-codex。启动包不含登录凭据。';
});
dialog.addEventListener('close',()=>dialog.replaceChildren());
if(location.pathname==='/receive')receive();
else if(key)refresh().catch(err=>{login();toast(err.message)});
else login();
