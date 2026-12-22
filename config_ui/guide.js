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
  inner.insertAdjacentHTML('beforeend', '<a id="model-status" href="/rag/settings"><i></i><span id="environment">示例体验</span></a><button id="nav-toggle" aria-controls="studio-nav" aria-expanded="false" aria-label="展开菜单">☰</button>');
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
  let previous, refreshTimer;
  async function status() {
    clearTimeout(refreshTimer);
    try {
      const r = await fetch('api/local-model');
      if (!r.ok) throw Error();
      const d = await r.json();
      id('build').textContent = d.commit ? 'v'+d.version+' · '+d.commit.slice(0,10) : d.version;
      if (!settings && previous !== d.state) await window.syncModel?.();
      previous = d.state;
      const local = d.state !== 'cloud';
      const issue = local && !d.busy && !d.ready;
      const rebuild = !settings && window.rebuildNeeded?.();
      id('environment').textContent = d.busy ? 'BGE 准备中' : issue ? '向量模型待修复' :
        !d.text ? (d.ready ? '文本模型未配置' : '示例体验') : rebuild ? '需要重建索引' :
        d.verified.text && (local || d.verified.vector) ? '模型已就绪' : '模型待验证';
      id('model-status').classList.toggle('warn',issue || rebuild);
      if (settings) window.showLocalModel?.(d);
      clearTimeout(refreshTimer);
      if (d.busy) refreshTimer=setTimeout(status,1000);
    } catch {
      id('environment').textContent = '请刷新重试';
    }
  }
  addEventListener('model-change',status);
  addEventListener('pageshow',status);
  addEventListener('focus',status);
})();
