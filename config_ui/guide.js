{
'use strict';
const page="rag", title="RAG 销售助手", next="上传文字型 PDF、TXT 或粘贴资料，说明业务范围，建库后提问并点击引用核对原文。",story="用示例手册体验一次追问，再定位到回答所依据的原文。";

(()=>{
const k='guide-'+page;
const nav=document.createElement('div');
nav.className='ds-actions';
nav.innerHTML='<button type="button">使用指南</button><a href="/'+page+'/settings">模型设置 ↗</a>';
const pan=document.createElement('dialog');
pan.className='ds-help';
pan.innerHTML='<small>DAVIS STUDIO　 /　 本机独立版</small><h2>欢迎使用'+title+'</h2><p>'+story+'</p><button id="ds-sample">立即体验示例 <span>无需 API　→</span></button><a href="/'+page+'/settings">配置自己的模型 <span>前往设置　↗</span></a><details><summary>查看使用指南</summary><p>'+next+'</p><p>接口地址、模型 ID 和密钥由服务商提供。真实生成会向你配置的接口发送所需资料，可能产生费用。示例为演示数据。</p></details><button class="ds-skip">跳过，直接进入</button>';
document.body.append(nav,pan);
const hide=()=>{localStorage.setItem(k,'seen');pan.close()};
nav.querySelector('button').onclick=()=>pan.showModal();
pan.querySelector('.ds-skip').onclick=hide;
pan.onclose=()=>localStorage.setItem(k,'seen');
pan.querySelector('a').onclick=hide;
pan.querySelector('#ds-sample').onclick=async()=>{
 hide();
 if(page==='rag')await window.studioExample();
 if(page==='outreach'){
  const f=document.getElementById('setupForm');
  if(f){const fields=f.querySelectorAll('input');fields[0].value='Studio Sample';fields[1].value='Jamie';f.requestSubmit()}
 }
 if(page==='video')window.dispatchEvent(new Event('studio:sample'));
};
if(!localStorage.getItem(k))pan.showModal();
})();
}
