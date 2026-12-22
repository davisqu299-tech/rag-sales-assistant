"use strict";
let stale = false;
const $ = (id) => document.getElementById(id);
const el = (tag, text, cls) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
};
let state,
  source = "file",
  opened = 0,
  selected = null,
  busy = false,
  loadSequence = 0;
let scopeTask = null;
let awaitingStatus = false;
let pendingKey = "rag.pending." + location.port;
const mobile = matchMedia("(max-width:760px)");
function notice(text = "", ok = false) {
  $("notice").textContent = text;
  $("notice").hidden = !text;
  $("notice").className = ok ? "ok" : "";
}
async function api(path, body) {
  if (stale) throw new Error("请刷新后重新进入工作区。");
  const response = await fetch(
    "/rag/api/" + path,
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        },
  );
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(data.error || "本地服务响应异常。");
    error.status = response.status;
    throw error;
  }
  return data;
}
function changeSource(key) {
  source = key;
  document
    .querySelectorAll("[data-source]")
    .forEach((b) =>
      b.setAttribute("aria-pressed", String(b.dataset.source === key)),
    );
  for (const id of ["current", "paste", "file"])
    $("input-" + id).hidden = key !== id;
  if (state) controls();
}
function view() {
  if (stale) return;
  const chat = location.hash === "#chat";
  $("knowledge").hidden = chat;
  $("chat").hidden = !chat;
  $("title").textContent = chat ? "销售问答" : "知识库";
  for (const key of ["chat", "knowledge"]) {
    const tab = $("tab-" + key);
    if ((key === "chat") === chat) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  }
}
function locked(action) {
  return (
    !state || stale || busy || awaitingStatus || Boolean(scopeTask) || (action === "ask" && state.needsRebuild) ||
    Boolean(state.configurationError) || state.readonly || state.active !== state.version ||
    state.remaining[action] === 0
  );
}
function controls() {
  if (!state) return;
  const old = state.active !== state.version;
  const message = state.readonly
    ? "此工作区为只读预览"
    : old
      ? "历史版本仅供查看，请切回当前版本继续。"
      : state.configurationError;
  $("build").disabled = locked("index");
  $("send").disabled = locked("ask");
  $("question").disabled = locked("ask");
  $("build").textContent = busy
    ? "处理中…"
    : state.remaining.index === 0
      ? "建库次数已用完"
      : source === "current" ? "更新我的知识库" : "建立知识库";
  const models = state.localVectors ? state.textProvider + " / " + state.model : state.model + " 和 " + state.embeddingModel;
  const local = state.localVectors ? "向量由本机 BGE 计算。" : "";
  $("engine").textContent = message || "建库会向 " + models + " 发送必要文本。" + local;
  $("ask-hint").textContent = message ||
    (state.remaining.ask === 0 ? "提问次数已用完，仍可查看引用和历史。"
      : state.needsRebuild ? "请先在知识库页用当前模型建库，再进行问答。"
      : "提问时会向 " + models + " 发送问题和相关片段。" + local);
  const canContinue = !stale && !state.readonly && !state.configurationError;
  $("versions").disabled = stale || busy || awaitingStatus || (canContinue && Boolean(scopeTask));
  $("clarify-form").hidden = !scopeTask || !canContinue;
  $("clarification").disabled = busy || !canContinue;
  $("clarify-form").querySelector("button").disabled = busy || !canContinue;
  const ready = state.isSample && !state.needsRebuild;
  $("sample-chat").textContent = ready ? "向样例手册提问" : "用样例建立知识库";
  $("sample-chat").disabled = ready ? $("versions").disabled : locked("index");
  $("sample-hint").textContent = message || (ready ? "样例已建库，可以开始提问。"
    : state.remaining.index === 0 ? "建库次数已用完，仍可打开手册。"
    : "点击后将调用 " + models + " 建立新版本，消耗 API 额度。原版本可在历史中查看。");
}
function sourceButton(ref) {
  const s = state.segments.find((x) => x.id === ref);
  if (!s) return el("span");
  const b = el(
    "button",
    s.location + (s.title ? " · " + s.title : "") + " ↗",
    "cite",
  );
  b.onclick = () => showSource(ref);
  return b;
}
function reader(root, id, modal = false) {
  root.replaceChildren();
  const header = el("div", undefined, "reader-head");
  header.append(el("h2", "原文依据"));
  if (id !== null || modal) {
    const b = el("button", "关闭", "ghost");
    b.onclick = () => {
      if (modal) $("source-dialog").close();
      else {
        selected = null;
        reader(root, null);
      }
    };
    header.append(b);
  }
  root.append(header);
  const body = el("div", undefined, "reader-body");
  root.append(body);
  const s = state.segments.find((x) => x.id === id);
  if (!s) {
    body.append(
      el("p", "点击答案下方的页码或行号，在这里核对手册原文。", "empty"),
    );
    return;
  }
  body.append(
    el("strong", state.name),
    el("small", "版本 " + state.version + " · " + s.location),
  );
  const paper = el("div", undefined, "paper");
  paper.append(el("h3", s.title || "原文片段"));
  const idx = state.segments.indexOf(s);
  const nearby = state.segments
    .slice(Math.max(0, idx - 2), idx + 3)
    .filter((x) => x.page === s.page);
  for (const x of nearby) {
    if (x.question) paper.append(el("small", x.question));
    const p = el("p");
    if (x.id === id) p.append(el("mark", x.quote));
    else p.textContent = x.quote;
    paper.append(p);
  }
  paper.append(el("small", s.location, "paper-foot"));
  body.append(paper);
}
function showSource(id) {
  selected = id;
  if (location.hash !== "#chat" || mobile.matches) {
    reader($("dialog-content"), id, true);
    if (!$("source-dialog").open) $("source-dialog").showModal();
  }
  reader($("reader"), id);
}
function renderQA() {
  $("qa-list").replaceChildren();
  if (!state.qas.length) $("qa-list").append(el("p", state.needsRebuild
    ? "可先查看样例手册，建库后在这里查看提取的问答。" : "未提取到展示问答，可直接向已收录的原文提问。", "pad"));
  state.qas.forEach((qa, i) => {
    const row = el("div", undefined, "qa-row");
    const toggle = el("button", undefined, "qa-toggle");
    toggle.setAttribute("aria-expanded", String(opened === i));
    toggle.append(el("span", qa.q), el("span", opened === i ? "−" : "+"));
    toggle.onclick = () => {
      opened = opened === i ? -1 : i;
      renderQA();
      $("qa-list").querySelectorAll(".qa-toggle")[i].focus();
    };
    row.append(toggle);
    if (opened === i) {
      const ans = el("div", undefined, "qa-answer");
      ans.append(el("p", qa.answer));
      for (const id of new Set(qa.refs ? qa.refs.map(r => r.source) : [qa.source])) ans.append(sourceButton(id));
      row.append(ans);
    }
    $("qa-list").append(row);
  });
}
function renderChat() {
  const box = $("messages");
  box.replaceChildren();
  if (!state.history.length) {
    const empty = el("div", undefined, "empty");
    empty.append(
      el("strong", "向这份手册提问"),
      el("p", $("ask-hint").textContent),
    );
    box.append(empty);
  }
  for (const h of state.history) {
    box.append(el("div", h.question, "msg user"));
    const a = el("div", undefined, "msg assistant");
    const label = {
      clarify: "需要澄清",
      outside: "超出范围",
      missing: "依据不足",
      conflict: "条款冲突",
      partial: "部分可答",
    }[h.result.kind];
    if (label) a.append(el("span", label, "kind"));
    if (h.result.claims?.length) {
      for (const claim of h.result.claims) {
        a.append(el("p", claim.text));
        for (const id of new Set(claim.refs.map(r => r.source))) a.append(sourceButton(id));
      }
      if (h.result.kind === "partial") a.append(el("p", h.result.text.split("资料缺口：").pop(), "kind"));
    } else {
      a.append(el("p", h.result.text));
      h.result.refs.forEach((id) => a.append(sourceButton(id)));
    }
    box.append(a);
  }
  const suggestions = $("suggestions");
  suggestions.replaceChildren();
  const picks = state.suggestions;
  if (picks.length) suggestions.append(el("small", "猜你想问"));
  picks.forEach((q) => {
    const b = el("button", q, "chip");
    b.disabled = locked("ask");
    b.onclick = () => {
      $("question").value = q;
      $("question").focus();
    };
    suggestions.append(b);
  });
  reader($("reader"), selected);
  requestAnimationFrame(() => (box.scrollTop = box.scrollHeight));
}
async function refresh(version, reset = false) {
  const prev = state;
  const seq = ++loadSequence;
  const result = await api(
    "state" + (version ? "?version=" + encodeURIComponent(version) : ""),
  );
  if (stale || seq !== loadSequence) return;
  state = result;
  if(state.version===1 && !state.qas.length) state.qas=state.segments.filter(s=>s.question).map(s=>({q:s.question,answer:s.quote,source:s.id}));
  if (!prev || prev.version !== state.version || reset) {
    opened = 0;
    selected = null;
    const imported = !state.isSample;
    $("scope").value = imported ? state.scope : "";
    $("import-card").open = imported && state.version === state.active;
    $("current-choice").hidden = !imported;
    $("input-current").textContent = state.name + " · 使用已保存的原文重新提取";
    changeSource(imported ? "current" : "file");
  }
    window.dispatchEvent(new Event("model-change"));
  const options = state.versions.map((v) => {
    const o = el(
      "option",
      (v.ver === 1 ? "样例资料" : "版本 " + v.ver) + (v.ver === state.active ? " · 当前" : " · 历史"),
    );
    o.value = v.ver;
    return o;
  });
  $("versions").replaceChildren(...options);
  $("versions").value = state.version;
  $("qa-meta").textContent = state.name + " · 版本 " + state.version;
  $("qa-count").textContent = state.qas.length + " 条";
  const scopeBox = $("scope-result");
  scopeBox.replaceChildren();
  scopeBox.hidden = !state.scopeInfo && !state.warnings?.length;
  if (state.scopeInfo) {
    scopeBox.append(el("strong","已收录范围"), el("p",state.scopeInfo.include));
    if (state.scopeInfo.exclude) scopeBox.append(el("small","排除：" + state.scopeInfo.exclude));
  }
  for (const warning of state.warnings || []) scopeBox.append(el("p",warning));
  $("chat-meta").textContent = $("qa-meta").textContent;
  controls();
  renderQA();
  renderChat();
  view();
}
function readBase64(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onerror = () => reject(new Error("文件读取失败。"));
    r.onload = () => resolve(r.result.split(",")[1]);
    r.readAsDataURL(file);
  });
}
async function monitor(task, action, version) {
  busy = true;
  controls();
  notice(
    action === "index"
      ? "正在解析资料并提取带引用的问答…"
      : "正在检索当前版本的原文…",
    true,
  );
  let completed;
  try {
    for (;;) {
      completed = await api("tasks/" + encodeURIComponent(task));
      awaitingStatus = false;
      if (!["running","reserve_wait"].includes(completed.state)) break;
      if (completed.state === "reserve_wait") notice(completed.message,true);
      if (completed.step) {
        const labels = {outline:"归纳资料主题",scope:"识别收录范围",evidence:"筛选原文",excerpt:"核对摘录条件",qa:"整理问答",embedding:"计算向量",understand:"理解问题",assess:"审查证据",rewrite:"改写检索句",answer:"整理回答",verify:"核验回答"};
        const label = labels[completed.step.kind] || completed.step.kind;
        notice((completed.step.state === "backup" ? "正在备用处理 · " : "") + label + " · 已完成 " + completed.completed + " 步",true);
      }
      await new Promise((resolve) => setTimeout(resolve, 350));
    }
    if (completed.state === "clarify") {
      scopeTask = task;
      if (state.readonly || state.configurationError) return;
      $("clarify-label").textContent = completed.message;
      notice("请补充整理范围，当前建库任务将继续使用。",true);
      return;
    }
    scopeTask = null;
    $("clarify-form").hidden = true;
    sessionStorage.removeItem(pendingKey);
    await refresh(action === "ask" ? version : undefined);
    if (completed.state === "done") {
      if (action === "ask") $("question").value = "";
      notice(
        action === "index" ? "知识库已更新，点击问答下的来源即可核对。" : "",
        true,
      );
    } else
      notice(
        completed.message +
          (completed.state === "review" ? " 已保留任务，请勿重复提交。" : ""),
      );
  } catch (e) {
    if (e.status === 404) sessionStorage.removeItem(pendingKey);
    else awaitingStatus = true;
    notice(e.message + " 刷新页面可恢复任务。");
  } finally {
    busy = false;
    controls();
    if (state) renderChat();
  }
}
async function submit(action, values) {
  if (locked(action)) return;
  busy = true;
  controls();
  const task = crypto.randomUUID();
  const version = action === "index" ? state.active : state.version;
  sessionStorage.setItem(pendingKey, JSON.stringify({ task, action, version }));
  try {
    const accepted = await api(action, { ...values, task, version });
    sessionStorage.setItem(pendingKey, JSON.stringify({ task: accepted.task, action, version }));
    await monitor(accepted.task, action, version);
  } catch (e) {
    if (!e.status) { await monitor(task, action, version); return; }
    sessionStorage.removeItem(pendingKey);
    notice(e.message);
    busy = false;
    controls();
  }
}
$("build").onclick = async () => {
  try {
    const values = { kind: source, scope: $("scope").value.trim() };
    if (!values.scope) throw new Error("请填写 QA 业务范围。");
    if (source === "paste") {
      values.text = $("manual").value;
      if (!values.text.trim()) throw new Error("请先粘贴资料。");
    }
    if (source === "file") {
      const f = $("file").files[0];
      if (!f) throw new Error("请先选择 TXT 或文字型 PDF 文件。");
      if (f.size > 10 * 1024 * 1024)
        throw new Error("文件超过 10 MiB，请拆分后上传。");
      values.kind = f.name.split(".").pop().toLowerCase();
      if (!["txt", "pdf"].includes(values.kind))
        throw new Error("支持 TXT 和文字型 PDF。");
      values.name = f.name;
      values.data = await readBase64(f);
    }
    await submit("index", values);
  } catch (e) {
    notice(e.message);
  }
};
$("clarify-form").onsubmit = async (e) => {
  e.preventDefault();
  const task = scopeTask;
  if (!task || busy || stale || state.readonly || state.configurationError) return;
  busy = true;
  controls();
  try {
    await api("tasks/"+encodeURIComponent(task)+"/clarification",{answer:$("clarification").value});
    scopeTask = null;
    $("clarify-form").hidden = true;
    $("clarification").value = "";
    await monitor(task,"index");
  } catch (err) {
    busy = false;
    notice(err.message + " 刷新可查看原任务进度。");
    controls();
  }
};
$("ask-form").onsubmit = (e) => {
  e.preventDefault();
  const q = $("question").value.trim();
  if (q) submit("ask", { question: q });
  else notice("请输入问题。");
};
$("question").onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    $("ask-form").requestSubmit();
  }
};
$("versions").onchange = async () => {
  try {
    await refresh($("versions").value);
    notice();
  } catch (e) {
    notice(e.message);
  }
};
$("sample-chat").onclick = async () => {
  if (state.isSample && !state.needsRebuild) location.hash = "chat";
  else await submit("index", {kind: "example"});
};
$("source-dialog").onclick = (e) => {
  if (e.target === $("source-dialog")) $("source-dialog").close();
};
document
  .querySelectorAll("[data-source]")
  .forEach((b) => (b.onclick = () => changeSource(b.dataset.source)));
window.onhashchange = () => {
  view();
  if (state) renderChat();
};
(async () => {
  try {
    await api("session", {});
    await refresh();
    if (location.hash === '#upload') {
      $('import-card').open=true;
      changeSource('file');
      $('file').focus();
    } else if(location.hash==='#example') await window.openSampleBook();
    const task =
      state.running || JSON.parse(sessionStorage.getItem(pendingKey) || "null");
    if (task) await monitor(task.task, task.action, task.version);
    else if (["failed","review"].includes(state.latestTask?.state)) notice(state.latestTask.message);
  } catch (e) {
    notice("无法载入工作区。" + e.message);
  }
})();

async function replayExample(){
  if(busy)return;
  await refresh(1,true);
  history.pushState(null,'','#chat');
  sessionStorage.setItem('rag-return','#chat');
  view();
  state.history=[{question:'这个套餐能商用吗？',result:{kind:'clarify',text:'示例回放 · 你购买的是标准版还是团队版？',refs:[]}}];
  state.suggestions=[];
  renderChat();
  const choices=$('suggestions');
  for(const [name,id] of [['标准版',7],['团队版',8]]){
    const b=el('button',name,'chip');
    b.onclick=()=>{
      state.history.push({question:name,result:{kind:'answer',text:state.segments.find(x=>x.id===id).quote,refs:[id]}});
      renderChat();
      const again=el('button','再次回放','chip');
      again.onclick=replayExample;
      const config=el('a','配置模型，试用自己的资料 →','chip');
      config.href='/rag/settings';
      choices.append(again,config);
    };
    choices.append(b);
  }
}
$('play-example').onclick=replayExample;
window.studioExample=replayExample;
window.openSampleBook=async()=>{
  if(busy) return;
  await refresh(1,true);
  location.hash='knowledge';
  view();
  $('play-example').focus();
};
window.rebuildNeeded=()=>Boolean(state?.needsRebuild && state.version!==1);
window.syncModel=async()=>{
  if (!state || busy || stale) return;
  const current=state;
  const fresh=await api('state?version='+state.version);
  if(current!==state || busy) return;
  for(const key of ['configurationError','needsRebuild','localVectors','model','embeddingModel','textProvider']){
    state[key]=fresh[key];
  }
  controls();
};
