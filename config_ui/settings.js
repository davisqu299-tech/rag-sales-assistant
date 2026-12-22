'use strict';
const page="rag", title="RAG 销售助手", next="上传文字型 PDF、TXT 或粘贴资料，说明业务范围，建库后提问并点击引用核对原文。",story="用示例手册体验一次追问，再定位到回答所依据的原文。";
const slots={"text":["chat","responses"],"vector":["embeddings"]},nav='book',intro='为手册问答选择文本模型和检索方式。';
const $=id=>document.getElementById(id);
const shape={
book:'<path d="M3 5c3-1 6-.6 9 1.4C15 4.4 18 4 21 5v14c-3-1-6-.6-9 1.4C9 18.4 6 18 3 19zM12 6.4v14"/>',
send:'<path d="M21 3 3 10l8 3 3 8zM11 13 21 3"/>',
video:'<rect x="3" y="4.5" width="18" height="15" rx="3"/><path d="m10 9 5 3-5 3z"/>',
reset:'<path d="M3 11a9 9 0 1 1 2.5 7M3 4v7h7"/>',
test:'<path d="M13 3h5a3 3 0 0 1 3 3v3M11 21H6a3 3 0 0 1-3-3v-3M4 12h5l2.5-6 2.5 12 2.5-6H21"/>',
spark:'<path d="M10 4c.4 6 2 8 8 9-6 .6-7.4 2.6-8 8-.7-5.4-2.2-7.5-8-8 6-.8 7.2-2.9 8-9ZM19 2v6M16 5h6"/>',
quote:'<path d="M5 4h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2h-8l-6 3v-3a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2Z"/><path d="M7.5 9h9m-9 4H13"/>',
layers:'<path d="m2 7 10-5 10 5-10 5Zm0 5 10 5 10-5M2 17l10 5 10-5"/>',
cloud:'<path d="M6 18.5a4.4 4.4 0 0 1-.8-8.7 6.8 6.8 0 0 1 13.5.2 4.3 4.3 0 0 1-.5 8.5Z"/>',
chip:'<rect x="5" y="5" width="14" height="14" rx="2.5"/><path d="M9 9h6v6H9zM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3"/>',
chev:'<path d="m6 9 6 6 6-6"/>',
eye:'<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>',
hidden:'<path d="m3 3 18 18M5.5 6.5A18 18 0 0 0 2 12s3.5 7 10 7c2 0 3.6-.5 5-1M10 5.2c.6-.1 1.4-.2 2-.2 6.5 0 10 7 10 7a15 15 0 0 1-2.1 3M10 10a3 3 0 0 0 4 4"/>',
lock:'<rect x="4.8" y="10" width="14.4" height="11" rx="2"/><path d="M8 10V7a4 4 0 1 1 8 0v3m-4 5v2"/>',
check:'<path d="m4.5 12.5 5 5 10-11"/>',
save:'<path d="M5 3h11l5 5v11c0 1-1 2-2 2H5c-1 0-2-1-2-2V5c0-1 1-2 2-2ZM7 3v6h9V3M7 21v-7h10v7"/>',
info:'<circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-9v.2"/>',
shield:'<path d="M12 2 4 5v6c0 5 3 8 8 11 5-3 8-6 8-11V5Z"/><path d="m8.5 11.5 2.5 2.7 4.8-5"/>',
edit:'<path d="M14 5H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-9"/><path d="m10 14 1-4 7-7a2.12 2.12 0 0 1 3 3l-7 7z"/>',
file:'<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zm0 0v6h6m-12 5h8m-8 4h6"/>',
data:'<ellipse cx="12" cy="5.5" rx="8" ry="3.5"/><path d="M4 5.5v13c0 4.6 16 4.6 16 0v-13M4 12c0 4.6 16 4.6 16 0"/>',
inbox:'<path d="M3 6c0-1 .8-2 2-2h14c1.2 0 2 1 2 2v12c0 1-.8 2-2 2H5a2 2 0 0 1-2-2ZM4 6l8 6 8-6"/>',
link:'<path d="m9 15 6-6M9 8 5 12a5 5 0 1 0 7 7l3-3m0 0m0 0M9 8l3-3a5 5 0 1 1 7 7l-3 3"/>',
film:'<rect x="2.5" y="3.5" width="19" height="17" rx="2"/><path d="M7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4M7 12h10"/>',
list:'<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 8h8M8 12h8M8 16h4"/>',
bolt:'<path d="M13 2 4 14h7l-1 8 10-13h-8Z"/>'
};
const icon=(a,n=18)=>'<svg class="icon" viewBox="0 0 24 24" width="'+n+'" height="'+n+'" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+shape[a]+'</svg>';
function artwork(page){
let background='<defs><pattern width="10" height="10" id="points" patternUnits="userSpaceOnUse"><circle cx="2" cy="2" r=".8" fill="#66ac87" opacity=".38"/></pattern><linearGradient id="s" x1="0%" y1="0%" x2="100%" y2="70%"><stop stop-color="#74c89e"/><stop offset="1" stop-color="#1b7958"/></linearGradient><linearGradient id="t" x2="80%" y2="80%"><stop stop-color="white"/><stop offset="1" stop-color="#a0e0b9"/></linearGradient><linearGradient id="w" x2="100%"><stop stop-color="#7cb89a" stop-opacity="0"/><stop offset="1" stop-color="#4baa7b" stop-opacity=".65"/></linearGradient></defs><rect x="156" y="-10" width="195" height="166" fill="url(#points)"/>';
for(let j=0;j<16;j++) background+='<path d="M57 '+(86+4*j)+'C156 '+(194-j*4)+' 218 '+(52+j*5)+' 360 '+(49+j*6)+'" fill="none" stroke="url(#w)" stroke-width=".65"/>';
const glint=(x,y,r)=>'<path transform="translate('+x+' '+y+') scale('+r+')" fill="#25875f" stroke="none" d="M0 -8Q1 -1 7 0 1 1 0 8 -1 1 -7 0 -1 -1 0 -8"/>';
const shelf=(y,b)=>'<g transform="translate(0 '+y+')"><path d="M196 69 244 47 297 67V76L248 101 196 79Z" fill="url(#s)"/><path d="M196 69 248 92 297 67 244 46Z" fill="'+b+'"/><path d="M248 92V101L297 76V67Z" fill="#408a62"/><path d="M201 75 245 94" fill="none" stroke="#e3ffe8" stroke-width="2.7"/></g>';
const pictures={
rag:shelf(17,'#82cda1')+shelf(4,'#a0d9ba')+'<path d="M196 63 245 43 298 61 248 87Z" fill="#4c966d"/><path d="M248 84 197 62 197 56 243 39 296 57 296 61Z" fill="#d0f1d9"/><path d="M247 80Q225 63 198 58L198 49Q219 37 246 37L294 50Q263 59 247 80" fill="#f6fff7"/><path d="M247 80Q238 65 199 51L241 29Q279 38 290 49Z" fill="url(#t)"/><path d="M247 80Q263 63 297 54L287 46Q258 51 247 62L241 29" fill="#effff3"/><path d="M245 62 199 49M213 48l24-11m-18 14 22-9m-15 13 14-7m17 11 26-8m-26 13 17-6m-17 11 9-4" stroke="#519b75" fill="none"/><path d="m257 76 8-5v16l-4-1-4 5Z" fill="#0e6045"/>'+glint(208,28,1)+glint(293,90,.65)+glint(273,29,.62),
outreach:'<path d="M164 87C155 69 208 68 192 96S166 77 212 77L239 72" fill="none" stroke-dasharray="4 4"/><path d="m190 60 109-33-44 79-19-26Z" fill="url(#t)"/><path d="m228 74 71-47-44 79Z" fill="#7fc4a2"/><path d="m190 60 109-33-79 46Z" fill="#f5fff9"/><path d="m220 73 79-46-69 54-9 16Z" fill="url(#s)"/><path d="m230 81 10 9-19 7Z" fill="#165f46"/><path d="m230 81 69-54-44 79Z" fill="url(#t)"/>'+glint(212,34,.9)+glint(288,91,1)+glint(303,80,.55),
video:'<path d="m190 43 76-22L295 37V96L218 120 190 103Z" fill="#89c9a9" opacity=".4" stroke="none"/><rect x="0" y="0" width="82" height="65" rx="7" transform="matrix(1 -.28 0 1 195 42)" fill="#74b992"/><rect width="82" height="65" rx="7" transform="matrix(1 -.28 0 1 201 45)" fill="url(#s)"/><g transform="matrix(1 -.28 0 1 210 51)"><rect width="82" height="65" rx="7" fill="url(#t)"/><rect x="6" y="6" width="70" height="43" rx="4" fill="#edfff3"/><circle cx="41" cy="28" r="14" fill="#257550"/><path d="m38 22 9 6-9 6Z" stroke="#fff" fill="#fff"/><path d="M7 56H74" stroke="#539e75" stroke-width="2"/><circle cx="25" cy="56" r="3.3" fill="#e9fff0"/></g>'+glint(185,62,.9)+glint(296,21,.8)+glint(303,98,.64)
};
return '<svg aria-hidden="true" class="art" viewBox="0 0 330 138" preserveAspectRatio="xMaxYMid slice">'+background+'<g fill="none" stroke="#256b50" stroke-width="1.15" stroke-linejoin="round" stroke-linecap="round">'+pictures[page]+'</g></svg>';
}

const slotName={text: page==='outreach'?'邀约文案生成':page==='video'?'文字方案与分镜':'文本生成',vector:'向量检索',video:'视频文件分析',link:'公开视频链接'};
const protocols={chat:'Chat Completions',responses:'Responses',embeddings:'Embeddings',frames:'抽帧 · 多图 Chat',video:'整段 MP4 · Chat video_url',files:'文件上传 + Responses 视频工具',gemini:'Gemini generateContent'};
const descriptions={
 text:page==='rag'?'从手册提取问答并作答。示例回放不使用模型。':page==='outreach'?'生成个性化英文文案。只有点击预览才会生成，条款由程序锁定。':'从画面依据生成分镜，改稿时复用已有证据。',
 vector:'把手册与问题转换为向量，按含义找原文。例如“买了不满意能退吗”可匹配“售后及退款政策”。Windows 完整版内置 BGE，源码版首次运行自动准备，向量计算无需密钥。云端检索会上传文本并可能收费。更换向量模型后需重建索引，旧资料及问答保留。使用本机 BGE 时，文本服务仍会收到相关片段。',
 video:'整段模式上传视频。抽帧模式仅发送采样图片，不能识别音频或所有连续动作。模型需支持所选输入。',
 link:'只提交受支持的公开 YouTube 链接。请核对服务商文档，普通聊天模型不能直接读取网页。'
};
const helpText={base:'从服务商文档复制 API 根地址，包含版本路径，例如 https://api.example.com/v1。不要追加 /chat/completions。地址改变时须重新输入密钥。',model:'填写控制台中当前账号有权调用的完整模型标识。显示名称与实际 ID 可能不同。',key:'从服务商控制台获取访问密钥。接口通过密钥认证及计费。只有本机 HTTP 服务可以留空。',protocol:'请选择服务商文档规定的请求格式。即使连接成功，不支持的输入类型或输出格式仍会导致任务失败。'};
let token, local, original, dirty=false, verified={}, current;
const tip=(msg)=>'<span class="tooltip"><button type="button" aria-label="查看说明" class="info">ⓘ</button><span role="tooltip">'+msg+'</span></span>';
$('product').hidden=false;$('product').textContent=title;
$('intro').textContent=intro;
$('hero').innerHTML=artwork(page)+'<div><span class="eyeline">Davis Studio</span><h2>'+title+'</h2><p>本机独立版</p></div>';
$('reset').textContent='恢复默认';$('sample').textContent='← 返回产品';
$('save').textContent='保存配置';$('test').textContent='检查配置';
$('safety').textContent='保存仅写入本机，不请求模型。';
$('help').innerHTML='<h3>下一步</h3><p>'+next+'</p><p>密钥由 Windows 当前用户加密。请只填写可信地址，真实任务可能向其发送业务资料。测试使用内置样例。</p>';
function report(msg,bad=false){
 const el=$('report');el.hidden=false;el.className='report'+(bad?' bad':''); el.textContent=msg; el.scrollIntoView({block:'nearest'});
}
function draw(doc){
 $('body').replaceChildren();
 for(const [s,opts] of Object.entries(slots)){
  const c=doc[s],section=document.createElement('section');
  const field=(n,label,hint,type='text')=>'<div class="field"><div class="label"><label for="'+s+n+'">'+label+'</label>'+tip(helpText[n]||hint)+'</div><div class="entry"><input autocomplete="off" spellcheck="false" id="'+s+n+'" type="'+type+'" placeholder="'+hint+'">'+(type==='password'?'<button class="soft" id="'+s+'eye">显示</button>':'')+'</div></div>';
  section.innerHTML='<div class="sec"><i>'+icon(nav,18)+'</i><h2>'+slotName[s]+'</h2>'+tip(descriptions[s])+'</div>'+
   '<div class="modes"><label><input name="'+s+'" type="radio" id="'+s+'off">'+(s==='vector'?'本地 BGE · 推荐':s==='text'&&page==='outreach'?'本地规则':s==='text'?'仅示例回放':'关闭')+'</label><label><input name="'+s+'" type="radio" id="'+s+'on">'+(s==='vector'?'云端向量 API':s==='text'&&page==='outreach'?'AI 生成':'自定义接口')+'</label></div>'+
   (s==='vector'?'<div id="local-panel"><strong>bge-small-zh-v1.5　·　512 维　·　CPU</strong><p class="hint">在本机查找相关原文，无需向量 API 密钥。</p><p id="bge" role="status"></p><progress id="progress" max="100" hidden></progress><div class="buttons"><button id="install" class="btn">开始准备</button><button id="cancel" class="btn" hidden>取消下载</button><button id="check" class="btn">运行自检</button><button id="import" class="btn">导入本地模型</button><input id="pick" type="file" accept=".zip,.onnx,.json" multiple hidden></div><details><summary>查看解决方法</summary><p>重试会保留已下载的组件。下载受限时，可查看 <a href="https://github.com/davisqu299-tech/rag-sales-assistant/releases" target="_blank" rel="noopener">发布页 ↗</a> 是否已提供 BGE 资源包。可导入指定 ZIP，或同时选中 model.onnx 和 tokenizer.json。仅接受本项目固定版本，导入不会上传文件。源码版仍需在首次使用时联网获取推理依赖。</p><p>若运行组件加载失败，请检查磁盘空间和 Windows x64 运行库，或切换为云端向量 API。你仍可查看历史和体验示例。</p></details></div>':'')+
   '<div id="'+s+'config">'+(s!=='text'?'<label class="reuse"><input type="checkbox" id="'+s+'reuse"> 复用文字服务的地址及密钥</label>':'')+
   field('base','接口地址 Base URL','https://api.example.com/v1')+
   field('model','模型 ID','填写实际模型标识')+
   field('key','API Key',c.hasKey?'已加密保存 '+(c.tail?'••••'+c.tail:''):'仅保存到本机','password')+
   '<label class="reuse"><input type="checkbox" id="'+s+'clear"> 清除已保存的密钥</label>'+
   '<details '+(s==='video'?'open':'')+'><summary>高级设置</summary><div class="grid"><div><div class="label">接口协议 '+tip(helpText.protocol)+'</div><div class="entry"><select aria-label="接口协议" id="'+s+'protocol">'+opts.map(o=>'<option value="'+o+'">'+protocols[o]+'</option>').join('')+'</select></div></div>'+field('timeout','超时秒数','5 – 300','number')+'</div></details>'+
   '<div class="buttons tests"><button class="btn" data-op="connect">测试连接</button><button class="btn" data-op="call">最小调用</button><button class="btn" data-op="business">业务样例测试</button></div></div><p class="hint" id="'+s+'note"></p>';
  $('body').append(section);
  for(const f of ['model','base','timeout','protocol']) $(s+f).value=c[f];
  $(s+(c.enabled?'on':'off')).checked=true;
  if(s!=='text')$(s+'reuse').checked=c.reuse;
  if(s==='vector') wireLocal();
  $(s+'eye').onclick=()=>{const k=$(s+'key');k.type=k.type==='text'?'password':'text';$(s+'eye').textContent=k.type==='text'?'隐藏':'显示'};
  section.querySelectorAll('[data-op]').forEach(b=>b.onclick=()=>run(b.dataset.op,s));
 }
 update();
}
function read(){
 const doc={};
 for(const s in slots){
   const c=doc[s]={enabled:$(s+'on').checked,clear:$(s+'clear').checked,reuse:!!$(s+'reuse')?.checked};
   for(const f of ['base','model','key','protocol','timeout']) c[f]=$(s+f).value.trim();
 }
 return doc;
}
function update(){
 const doc=read();
 $('cap').replaceChildren();
 for(const [s,c] of Object.entries(doc)){
  $(s+'config').hidden=!c.enabled;
  if(s==='vector') $('local-panel').hidden=c.enabled;
  for(const n of ['base','key'])$(s+n).closest('.field').hidden=c.reuse;
  const a=c.reuse?doc.text:c,prev=original[c.reuse?'text':s];
  const ready=(a.key||(!a.clear&&prev.base===a.base&&prev.hasKey)||a.base.startsWith('http://'))&&c.model&&a.base;
  const line=document.createElement('div');line.className='line';
  const passed=c.enabled ? !dirty&&verified[s] : s==='vector'&&current?.ready;
  line.innerHTML=slotName[s]+'<span class="badge '+(passed?'':'wait')+'">'+(c.enabled?(ready?(!dirty&&verified[s]?'业务测试通过':'待验证'):'待补全'):s==='vector'?(current?.ready?'本地已就绪':current?.busy?'准备中':'待准备'):'未启用')+'</span>';
  $('cap').append(line);
  $(s+'note').textContent=c.enabled&&a.base!==prev.base&&prev.hasKey?'接口地址已更改，请重新输入密钥。':s==='vector'?'变更向量接口后需重新建库，历史记录保留。':descriptions[s];
 }
}
async function run(op,slot){
 const consent=!!op&&!['save','check','local'].includes(op);
 if(consent&&!confirm('本次测试可能产生少量 API 费用，将使用内置测试样例，不会发送你的业务资料。是否继续？'))return;

 const request=op?{method:'POST',headers:{'Content-Type':'application/json','X-Studio':token},body:JSON.stringify({doc:read(),op,slot,consent})}:{};
 document.querySelectorAll('button').forEach(b=>b.disabled=true);
 try{
  if(op)report('正在处理…');
  const res=await fetch('api/settings',request),data=await res.json();
  if(!res.ok)throw Error(data.error||'请求失败，请刷新重试。');
  if(data.token)token=data.token;
  if(data.local)local=data.local;
  if(data.doc){original=data.doc;verified=data.verified;dirty=false;draw(original)}
  if(!op && !original.text.enabled && location.hash==='#text'){
    $('texton').checked=true;
    update();
    $('textbase').focus();
  }

  if(data.message)report(data.message);
 }catch(e){report(e.message,true)}
 finally{
   document.querySelectorAll('button').forEach(b=>b.disabled=false);
   window.dispatchEvent(new Event('model-change'));
 }
}
$('body').oninput=()=>{dirty=true;if($('next-link'))$('next-link').hidden=true;update()};
$('sample').onclick=()=>location.assign('./');
$('test').onclick=()=>run('check');
$('save').onclick=()=>run('save');
$('reset').onclick=()=>{if(confirm('恢复默认设置并标记清除所有密钥？点击保存后生效。')){
 const d=structuredClone(original);
 for(const s in d)Object.assign(d[s],{enabled:false,key:'',model:'',base:'',hasKey:false,reuse:false,timeout:60,protocol:slots[s][0]});
 draw(d);for(const s in d)$(s+'clear').checked=true;dirty=true;if($('next-link'))$('next-link').hidden=true;update();
}};
window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue=''}});
run();

function wireLocal(){
  $('bge').textContent=local;
  $('install').onclick=()=>task('install');
  $('cancel').onclick=()=>task('cancel');
  $('check').onclick=()=>task('check');
  $('import').onclick=()=>$('pick').click();
  $('pick').onchange=()=>{
    const files=Array.from($('pick').files);
    $('pick').value='';
    const weights=files.find(f=>f.name==='model.onnx');
    const tokenizer=files.find(f=>f.name==='tokenizer.json');
    if(files.length===1 && /\.zip$/i.test(files[0].name)) task('import',files[0]);
    else if(files.length===2 && weights && tokenizer) task('import',new Blob([weights,tokenizer]),weights.size);
    else report('请选择一个模型资源 ZIP，或同时选中 model.onnx 和 tokenizer.json。',true);
  };
}
async function task(op,body,split){
  const headers={'X-Studio':token};
  if(body){
    if(body.size>112*1024*1024)return report('文件超过 112 MiB，请选择 BGE 模型资源包。',true);
    headers['Content-Type']='application/octet-stream';
    if(split)headers['X-Onnx-Length']=String(split);
  }
  if(current?.state==='runtime') headers['X-Repair']='1';
  try {
    const res=await fetch('api/local-model/'+op,{method:'POST',headers,body});
    const result=await res.json();
    if(!res.ok)throw Error(result.error);
    $('report').hidden=true;
    window.dispatchEvent(new Event('model-change'));
  } catch(e){report(e.message,true)}
}
window.showLocalModel=d=>{
  current=d;
  showHealth(d);
  if(!$('bge'))return;
  verified=d.verified;
  const cloud=d.state==='cloud';
  $('bge').textContent=cloud?'保存本地 BGE 选项后即可开始准备。':d.detail;
  $('progress').hidden=!d.busy;
  if(d.progress==null)$('progress').removeAttribute('value');
  else $('progress').value=d.progress;
  $('cancel').hidden=!d.busy;
  for(const key of ['install','check','import']) $(key).disabled=d.busy||cloud;
  $('install').classList.toggle('secondary',!!d.ready);
  $('check').classList.toggle('recommended',!!d.ready);
  $('install').textContent=d.state==='runtime'?'修复运行环境':d.state==='ready'?'修复模型':d.state==='missing'?'开始准备':'重新下载';
  update();
  if(!$('next-link')){
    const link=document.createElement('a');
    link.id='next-link';link.href='./#upload';
    $('help').append(link);
  }
  const usable=!dirty&&d.verified.text&&(cloud?d.verified.vector:d.ready);
  $('next-link').hidden=!usable;
  $('next-link').textContent='已保存并通过测试 · 上传第一份业务资料 →';
};

const healthLabels={
  pending:'等待检查', checking:'正在检查', missing:'尚未安装', cached:'已有缓存',
  downloading:'正在下载',installing:'安装中',verifying:'校验中', testing:'自检中',
  reused:'已复用',ready:'正常',failed:'未通过',skipped:'已跳过',cancelled:'已取消'
};
function showHealth(d){
  const labels={python:'Python '+d.versions.python,sqlite:'SQLite',pdf:'PDF 解析',database:'本地数据库',
                vectorRuntime:'向量推理组件',bge:'本地 BGE',tokenizer:'分词文件',dimensions:'向量维度',semanticSearch:'语义检索'};
  const list=$('health-list');
  list.replaceChildren();
  for(const [key,name] of Object.entries(labels)){
    const row=document.createElement('div'), term=document.createElement('dt'), value=document.createElement('dd');
    const state=d.components[key];
    term.textContent=name;
    value.textContent=state==='ready' && key==='dimensions'?'512 维':state==='ready' && key==='semanticSearch'?'通过':
        !d.busy && state==='pending'?'未执行':healthLabels[state] || '未知';
    value.className=['ready','reused'].includes(state)?'passed':state==='skipped'?'':'pending';
    row.append(term,value);
    list.append(row);
  }
  $('last-check').textContent=d.busy?'正在更新检测结果…':'最近检查　'+(d.lastCheck?.slice(11,19)||'尚未完成');
  $('recheck').disabled=d.busy;
  $('recheck').textContent=d.busy?'正在检查…':'重新检查运行环境';
  const m=d.models;
  $('text-config').textContent=m.textInvalid?'待修复':!m.textConfigured?'未配置（可选）':m.textVerified?'已验证':'已保存，待验证';
  $('vector-config').textContent=m.vectorMode==='local'?'本地 BGE':!m.vectorConfigured?'云端 · 待修复':m.vectorVerified?'云端 · 已验证':'云端 · 待验证';
}
$('go-text').onclick=()=>{
  if(!$('texton'))return;
  $('texton').focus();
  $('texton').scrollIntoView({block:'center'});
};
