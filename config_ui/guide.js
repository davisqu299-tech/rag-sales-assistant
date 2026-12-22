(() => {
  'use strict';
  const id = key => document.getElementById(key);
  const settings = location.pathname === '/rag/settings';
  const home = '/rag/';
  const header = document.querySelector('header');
  header.classList.add('studio-head');
  const inner = header.firstElementChild;
  inner.classList.add('studio-bar');
  const nav = settings ? document.createElement('nav') : document.querySelector('main nav');
  if (settings) {
    nav.innerHTML = '<a href="./#knowledge">知识库</a><a href="./#chat">销售问答</a>';
    inner.querySelector('.env').remove();
  } else inner.querySelector('.environment').remove();
  nav.id = 'studio-nav';
  nav.insertAdjacentHTML('beforeend', '<a id="models" href="/rag/settings">模型设置</a><button id="show-guide">使用指南</button>');
  inner.append(nav);
  inner.insertAdjacentHTML('beforeend', '<a id="model-status" href="/rag/settings#runtime"><i></i><span id="environment" role="status">正在检查运行环境</span></a><button id="nav-toggle" aria-controls="studio-nav" aria-expanded="false" aria-label="展开菜单">☰</button>');
  if (settings) {
    id('models').setAttribute('aria-current','page');
    id('sample').onclick = () => location.assign(home + (sessionStorage.getItem('rag-return') || '#knowledge'));
  } else {
    const remember = () => sessionStorage.setItem('rag-return',location.hash === '#chat' ? '#chat' : '#knowledge');
    remember();
    addEventListener('hashchange', remember);
  }
  const menu = open => {
    id('nav-toggle').setAttribute('aria-expanded',String(open));
    nav.classList.toggle('open',open);
  };
  id('nav-toggle').onclick = () => menu(!nav.classList.contains('open'));
  nav.addEventListener('click', () => menu(false));
  const panel = document.createElement('dialog');
  panel.className = 'ds-welcome';
  panel.setAttribute('aria-labelledby','welcome-title');
  panel.innerHTML = `
    <div class="welcome-top"><span>DAVIS STUDIO　 /　销售知识库</span><button id="ds-close" aria-label="关闭">×</button></div>
    <h2 id="welcome-title">欢迎使用 RAG 销售助手</h2>
    <p>把产品手册变成能追问、能回答、也能核对原文的销售知识库。</p>
    <div id="welcome-check" class="env-note">
      <strong id="welcome-status" role="status">正在检查运行环境</strong>
      <progress id="welcome-progress" max="100" hidden></progress>
      <span id="welcome-detail"></span>
      <div id="welcome-repair" hidden><button id="retry-download">重新下载</button>
        <a href="/rag/settings#runtime">查看解决方法 →</a></div>
    </div>
    <div class="ds-paths">
      <button id="ds-sample"><strong>直接体验 · 无需 API</strong>
      <span>用内置手册试问“这个套餐能商用吗？”，选择团队版，再点击引用核对授权条款。</span>
      <small>预设问答回放，无需 BGE，不调用 AI，不产生费用。</small><b>开始体验　→</b></button>
      <button id="ds-config"><strong>配置自己的 AI 模型</strong>
      <span>上传 PDF、TXT 或粘贴资料，填写业务范围，建立自己的知识库并自由提问。</span>
      <small>文本 API 可能收费。本地 BGE 负责语义检索，无需向量密钥。</small><b>前往模型设置　→</b></button>
    </div>
    <details><summary>查看使用指南</summary>
      <p>体验示例时，先点手册下的绿色问题。回答下方的页码能定位原文。</p>
      <p>处理自己的资料时，在模型设置里启用文本生成，填写服务商的接口地址、模型 ID 和密钥。保存后可自愿测试。待本地 BGE 就绪，或改用云端向量服务，再到知识库上传资料。云端服务会收到所需文本，可能产生费用。</p>
      <p>若下载中断，可在向量检索中重试或导入模型。关闭程序请双击「停止产品.cmd」。</p>
      <p>关于本产品　<span id="build"></span>　<a href="https://github.com/davisqu299-tech/rag-sales-assistant/releases" target="_blank" rel="noopener">版本与下载 ↗</a></p>
    </details><button id="ds-skip">跳过</button>`;
  document.body.append(panel);
  const show = guide => {
    panel.querySelector('details').open = guide;
    panel.showModal();
    if (guide) panel.querySelector('summary').scrollIntoView({block:'nearest'});
  };
  id('show-guide').onclick = () => show(true);
  const key = 'rag-welcome-v2';
  panel.onclose = () => localStorage.setItem(key,'seen');
  id('ds-close').onclick = id('ds-skip').onclick = () => panel.close();
  id('ds-config').onclick = () => {
    localStorage.setItem(key,'seen');
    panel.close();
    if (!settings) location.assign(home+'settings#text');
    else id('texton').focus();
  };
  id('ds-sample').onclick = () => {
    localStorage.setItem(key,'seen');
    panel.close();
    if (settings) location.assign(home+'#example');
    else window.openSampleBook();
  };
  if (!settings && !localStorage.getItem(key) && !location.hash) show(false);
  const mib = bytes => (bytes / 1048576).toFixed(2);
  function describe(d) {
    const f = d.download, m = d.models;
    const amount = f ? mib(f.receivedBytes)+(f.totalBytes ? ' / '+mib(f.totalBytes) : '')+' MiB' : '';
    const percent = f?.percent == null ? '' : ' '+f.percent+'%';
    const download = f ? f.source+' · '+f.file+' · '+amount+percent : d.message;
    const cloud = d.state === 'cloud';
    const checking = d.components.vectorRuntime;
    const pending = f ? (f.component==='vectorRuntime' ? '向量组件下载中' : 'BGE 下载中')+percent :
      d.state==='loading' ? '正在验证本地检索' : checking==='installing' ? '正在安装向量组件' : '正在校验模型';
    const status = d.busy ? pending : d.status==='limited' ? (cloud?'云端向量待修复':'向量环境待修复') :
      (!settings && window.rebuildNeeded?.()) ? '需要重建索引' :
      cloud && !m.vectorVerified ? '云端向量待验证' : m.textInvalid ? '文本配置待修复' :
      !m.textConfigured ? (cloud?'云端向量已验证':'本地环境已就绪') :
      !m.textVerified ? 'AI 模型待验证' : 'AI 模型已就绪';
    return {download, status, cloud};
  }
  async function runLocal(button, path) {
    button.disabled = true;
    const notice = settings && !panel.open ? id('check-feedback') : id('welcome-detail');
    try {
      const profile = await fetch('api/settings').then(r=>r.json());
      const r = await fetch('api/'+path, {method:'POST',headers:{'X-Studio':profile.token}});
      const result = await r.json();
      if (!r.ok) throw Error(result.error);
      notice.textContent = '';
      await status();
    } catch {
      notice.textContent = '未能开始检查，请刷新页面后重试。';
      button.disabled = false;
    }
  }
  id('retry-download').onclick = e=>runLocal(e.currentTarget,'local-model/install');
  if (settings) {
    id('welcome-repair').querySelector('a').onclick=()=>panel.close();
    id('recheck').onclick = e=>runLocal(e.currentTarget,'environment/check');
  }
  function showEnvironment(d) {
    const {status, download, cloud} = describe(d);
    const needsRepair = d.status==='limited';
    const m=d.models;
    const key=id('model-status');
    key.classList.toggle('warn',needsRepair || status.includes('待') || status.includes('重建'));
    key.classList.toggle('busy', d.busy);
    key.title=download+' · 查看运行环境';
    id('environment').textContent=status;
    id('welcome-check').classList.toggle('warn', needsRepair);
    id('welcome-status').textContent=d.busy?'基础环境已就绪 · '+status :
      cloud ? '基础环境已就绪 · '+(m.vectorConfigured?'已选云端检索':'云端配置待修复') :
      needsRepair?'本地向量模型尚未就绪':'本地运行环境已就绪';
    const p=id('welcome-progress');
    p.hidden=!d.busy;
    if (d.progress==null) p.removeAttribute('value');
    else p.value=d.progress;
    id('welcome-detail').textContent=d.busy?download+'。可先体验示例，后台会继续准备。' :
      needsRepair ? '示例问答和历史记录可用。'+(cloud?'请在模型设置中检查云端向量服务。':d.message) :
      (cloud?'已跳过本地 BGE，启动时未调用云端服务。':'Python、SQLite 正常，BGE 512 维语义检索已通过。')+
      (m.textConfigured?(m.textVerified?'文本模型已验证。':'文本模型已保存，待验证。'):'使用自己的资料需配置文本模型。');
    id('welcome-repair').hidden=!needsRepair;
    id('retry-download').hidden=cloud;
    id('retry-download').disabled=d.busy;
    id('retry-download').textContent=d.state==='runtime'?'准备推理组件':'重新下载';
    if (settings) window.showLocalModel?.({...d,detail:download});
  }
  let previous, refreshTimer, seq=0;
  async function status() {
    const request=++seq;
    clearTimeout(refreshTimer);
    try {
      const r=await fetch('api/environment',{cache:'no-store'});
      if (!r.ok) throw Error();
      const d=await r.json();
      if (request!==seq) return;
      id('build').textContent = d.commit ? 'v'+d.version+' · '+d.commit.slice(0,10) : d.version;
      if (!settings && previous!==d.state) await window.syncModel?.();
      if (request!==seq) return;
      previous=d.state;
      showEnvironment(d);
      if (d.busy) refreshTimer=setTimeout(status,1000);
    } catch {
      if (request!==seq) return;
      id('welcome-status').textContent=id('environment').textContent='运行状态不可用';
      id('welcome-detail').textContent='请检查本机服务，稍后重试。';
      id('welcome-progress').hidden=true;
      id('model-status').classList.add('warn');
      if(settings) id('check-feedback').textContent='状态更新中断，请重新启动服务或刷新。';
      refreshTimer=setTimeout(status,5000);
    }
  }
  addEventListener('model-change',status);
  addEventListener('pageshow',status);
  addEventListener('focus',status);
})();
