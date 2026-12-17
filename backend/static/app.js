"use strict";
const $ = (id) => document.getElementById(id);
const state = {
  queue: [],
  records: [],
  total: 0,
  busy: false,
  loading: false,
  limits: null,
  configurationRequest: null,
  apiToken: "",
  detailToken: 0,
  disposeDetailPreview: null,
  recordsRequest: 0,
  recordsFilter: null,
  selectedFileId: null,
  selectedMemoryId: null,
  selectedRule: null,
  detailReturnFocus: null,
  uploadReturnFocus: null,
  commandReturnFocus: null,
  nameMap: /* @__PURE__ */ Object.create(null),
  pauseRequested: false,
  progress: /* @__PURE__ */ new Map(),
  transferred: 0,
  active: /* @__PURE__ */ new Map(),
  transferTotal: 0,
  queueOccurrence: /* @__PURE__ */ new WeakMap(),
  workspace: "files",
  theme: "auto",
  initialized: false,
  schemaGroups: [],
  schemaGroup: null,
  schemaFiles: [],
  schemaFilesTotal: 0,
  schemaFileId: null,
  schemaGroupsRequest: 0,
  schemaFilesRequest: 0,
  schemaDetailRequest: 0,
  taxonomy: null,
  taxonomySearchCache: null,
  taxonomyFiles: [],
  taxonomyFilesTotal: 0,
  taxonomyRequest: 0,
  taxonomyFilesRequest: 0,
  taxonomyDetailRequest: 0,
  memories: [],
  memoriesTotal: 0,
  memoriesRequest: 0,
  memoriesParentId: "",
  memoriesParentName: "",
  reviewItems: [],
  reviewTargets: [],
  reviewGroups: [],
  reviewSummary: null,
  reviewTotal: 0,
  reviewRequest: 0,
  reviewSelectedIndex: 0,
  reviewActiveGroup: null,
  reviewPreviewToken: 0,
  disposeReviewPreview: null,
  overrides: [],
  overridesRequest: 0,
  inducedSchemas: { topic: null, task: null },
  exportRequest: 0,
  corpusCounts: null,
  newFileIds: /* @__PURE__ */ new Set(),
  flow: { files: null, memories: null, pending: null, reviewed: null },
  nextStep: null
};
const formatBytes = (bytes) => bytes < 1024 ? `${bytes} B` : bytes < 1024 ** 2 ? `${(bytes / 1024).toFixed(1)} KB` : `${(bytes / 1024 ** 2).toFixed(1)} MB`;
const formatDate = (value) => new Date(value).toLocaleString(void 0, {
  month: "short",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit"
});
const applicationUrl = (path) => new URL(path.replace(/^\//, ""), document.baseURI).href;
function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== void 0) node.textContent = text;
  return node;
}
function isRealDom() {
  return typeof document.createDocumentFragment === "function" && typeof document.querySelector === "function";
}
function appendBatch(parent, nodes) {
  if (!parent || !nodes || !nodes.length) return;
  if (typeof document.createDocumentFragment === "function") {
    const fragment = document.createDocumentFragment();
    for (const node of nodes) fragment.append(node);
    parent.append(fragment);
  } else {
    parent.append(...nodes);
  }
}
function replaceBatch(parent, nodes) {
  if (!parent) return;
  if (!nodes || !nodes.length) {
    parent.replaceChildren();
    return;
  }
  if (typeof document.createDocumentFragment === "function") {
    const fragment = document.createDocumentFragment();
    for (const node of nodes) fragment.append(node);
    parent.replaceChildren(fragment);
  } else {
    parent.replaceChildren(...nodes);
  }
}
const SVG_NS = "http://www.w3.org/2000/svg";
function svgEl(tag, attrs = {}) {
  if (typeof document.createElementNS !== "function") return null;
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "style" || value === undefined || value === null) continue;
    node.setAttribute(key, String(value));
  }
  return node;
}
function prefersReducedMotion() {
  return typeof window !== "undefined" && typeof window.matchMedia === "function"
    ? window.matchMedia("(prefers-reduced-motion: reduce)").matches
    : false;
}
function runViewTransition(updateFn) {
  if (
    typeof document.startViewTransition === "function" &&
    !prefersReducedMotion() &&
    document.visibilityState !== "hidden"
  ) {
    try {
      const transition = document.startViewTransition(updateFn);
      transition?.finished?.catch?.(() => {});
      return transition;
    } catch {
      updateFn();
      return null;
    }
  }
  updateFn();
  return null;
}
function motionOK() {
  return isRealDom() && !prefersReducedMotion() && typeof requestAnimationFrame === "function";
}
function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}
function animateCount(node, value) {
  if (!node) return;
  if (node._countRaf && typeof cancelAnimationFrame === "function") {
    cancelAnimationFrame(node._countRaf);
    node._countRaf = null;
  }
  const target = typeof value === "number"
    ? value
    : (typeof value === "string" && /^\d+$/.test(value.trim()) ? Number(value.trim()) : NaN);
  if (!Number.isFinite(target) || !motionOK()) {
    node.textContent = String(value);
    if (node.dataset) {
      if (Number.isFinite(target)) node.dataset.value = String(target);
      else delete node.dataset.value;
    }
    return;
  }
  const prevRaw = Number(node.dataset?.value);
  const from = Number.isFinite(prevRaw) ? prevRaw : 0;
  if (node.dataset) node.dataset.value = String(target);
  if (from === target) {
    node.textContent = String(target);
    return;
  }
  const duration = 600;
  const start = typeof performance !== "undefined" && typeof performance.now === "function" ? performance.now() : Date.now();
  const step = (now) => {
    const elapsed = Math.max(0, (now || Date.now()) - start);
    const t = Math.min(1, elapsed / duration);
    const eased = 1 - (1 - t) ** 3;
    if (t < 1) {
      node.textContent = String(Math.round(from + (target - from) * eased));
      node._countRaf = requestAnimationFrame(step);
    } else {
      node._countRaf = null;
      node.textContent = String(target);
    }
  };
  node._countRaf = requestAnimationFrame(step);
}
function bump(node) {
  if (!node || !motionOK()) return;
  if (node._bumpTimer) clearTimeout(node._bumpTimer);
  node.classList.remove("is-bumped");
  void node.offsetWidth;
  node.classList.add("is-bumped");
  node._bumpTimer = setTimeout(() => {
    node._bumpTimer = null;
    node.classList.remove("is-bumped");
  }, 400);
}
function setCountText(node, value) {
  if (!node) return;
  const next = String(value);
  const changed = node.textContent !== "" && node.textContent !== next;
  node.textContent = next;
  if (changed) bump(node);
}
const enteringTimers = /* @__PURE__ */ new WeakMap();
function markEntering(id) {
  if (!motionOK()) return;
  const node = typeof id === "string" ? $(id) : id;
  if (!node) return;
  const prev = enteringTimers.get(node);
  if (prev) clearTimeout(prev);
  node.classList.remove("is-entering");
  void node.offsetWidth;
  node.classList.add("is-entering");
  enteringTimers.set(node, setTimeout(() => {
    enteringTimers.delete(node);
    node.classList.remove("is-entering");
  }, 700));
}
let dropReceivedTimer = null;
function pulseDropZone() {
  if (!motionOK()) return;
  const zone = $("drop-zone");
  if (!zone) return;
  if (dropReceivedTimer) clearTimeout(dropReceivedTimer);
  zone.classList.remove("is-received");
  void zone.offsetWidth;
  zone.classList.add("is-received");
  dropReceivedTimer = setTimeout(() => {
    dropReceivedTimer = null;
    zone.classList.remove("is-received");
  }, 600);
}
let newFileFlashTimer = null;
const abortSlots = /* @__PURE__ */ new Map();
function nextAbortSignal(slot) {
  if (typeof AbortController !== "function") return void 0;
  const previous = abortSlots.get(slot);
  if (previous) previous.abort();
  const controller = new AbortController();
  abortSlots.set(slot, controller);
  return controller.signal;
}
function abortSlot(slot) {
  const previous = abortSlots.get(slot);
  if (previous) {
    previous.abort();
    abortSlots.delete(slot);
  }
}
function isAbortError(error) {
  return Boolean(error && (error.name === "AbortError" || error.code === 20));
}
function buildSkeletonRows(count = 5, columns = 5) {
  const rows = [];
  for (let r = 0; r < count; r++) {
    const tr = element("tr", "skeleton-row");
    tr.setAttribute("aria-hidden", "true");
    for (let c = 0; c < columns; c++) {
      const td = element("td");
      td.append(element("span", "skeleton-bar"));
      tr.append(td);
    }
    rows.push(tr);
  }
  return rows;
}
function buildSkeletonCard(count = 3) {
  const wrap = element("div", "doc-blocks");
  wrap.setAttribute("aria-hidden", "true");
  const total = Math.max(1, Math.min(count, 4));
  for (let i = 0; i < total; i++) wrap.append(element("div", "skeleton-card"));
  return wrap;
}
function notice(id, text, error = false) {
  const node = $(id);
  if (!node) return;
  node.textContent = text;
  node.className = `notice${error ? " error" : ""}${text ? "" : " hidden"}`;
}
function uploadMessage(text, error = false) {
  notice("page-message", text, error);
  notice("upload-feedback", text, error);
}
function connection(online) {
  $("connection").className = `connection ${online ? "online" : "offline"}`;
  $("connection-label").textContent = online ? "已连接" : "连接中断";
}
function responseError(status, body) {
  const text = status === 401 || status === 403
    ? state.limits?.authentication_required ? "访问令牌缺失或无效，请更新后重试。" : "访问权限已失效，请重新打开站点。"
    : typeof body?.detail === "string" ? body.detail : "请求未完成，请重试。";
  return Object.assign(new Error(text), { status });
}
async function request(path, options = {}) {
  const { timeout = 90000, ...init } = options;
  try {
    let signal = init.signal;
    if (signal && typeof AbortSignal?.any === "function" && typeof AbortSignal?.timeout === "function") {
      signal = AbortSignal.any([signal, AbortSignal.timeout(timeout)]);
    } else if (!signal && typeof AbortSignal?.timeout === "function") {
      signal = AbortSignal.timeout(timeout);
    }
    const response = await fetch(applicationUrl(path), {
      ...init,
      headers: { ...authHeaders(), ...init.headers },
      signal
    });
    if (!response.ok) throw responseError(response.status, await response.json().catch(() => null));
    connection(true);
    return response;
  } catch (error) {
    if (isAbortError(error)) throw error;
    if (error instanceof TypeError || error.name === "TimeoutError") {
      connection(false);
      throw new Error(
        "无法连接站点，请检查网络后重试。"
      );
    }
    throw error;
  }
}
async function api(path, options) {
  const response = await request(path, options);
  return response.json().catch(() => { throw new Error("服务器返回了无法读取的响应，请重新打开站点后重试。"); });
}
function authHeaders() {
  return state.apiToken ? { Authorization: `Bearer ${state.apiToken}` } : {};
}
function queueError(file) {
  return state.limits?.max_file_bytes && file.size > state.limits.max_file_bytes ? `超过单文件 ${formatBytes(state.limits.max_file_bytes)} 上限` : null;
}
function safeFileName(name) {
  const basename = String(name || "").replace(/\\/g, "/").split("/").pop();
  const cleaned = basename.replace(/[\u0000-\u001f\u007f]/g, "").replace(/\p{Surrogate}/gu, "\ufffd");
  return [...cleaned].slice(0, 255).join("") || "unnamed.dat";
}
function mappedName(file) {
  return Object.hasOwn(state.nameMap, file.name) ? safeFileName(state.nameMap[file.name]) : null;
}
function acknowledgedPart(part) {
  return typeof part?.etag === "string" && part.etag.trim().length > 0;
}
function renderQueue() {
  const list = $("selected-files");
  const nodes = [];
  state.queue.slice(0, 100).forEach((file, index) => {
    const item = element("li");
    const label = element("div", "queue-file", file.webkitRelativePath || file.name);
    label.append(element("span", "queue-size tabular-num", formatBytes(file.size)));
    if (mappedName(file)) label.append(element("span", "queue-mapped", `原名：${mappedName(file)}`));
    if (queueError(file)) label.append(element("span", "queue-error", queueError(file)));
    const remove = element("button", "remove-file", "×");
    remove.type = "button";
    remove.disabled = state.busy;
    remove.setAttribute("aria-label", `移除 ${file.name}`);
    remove.addEventListener("click", () => {
      state.queue.splice(index, 1);
      renderQueue();
    });
    item.append(label, remove);
    nodes.push(item);
  });
  if (state.queue.length > 100) nodes.push(element("li", "queue-more", `另有 ${state.queue.length - 100} 个文件；为保持流畅，仅预览前 100 个。`));
  replaceBatch(list, nodes);
  $("selection").classList.toggle("hidden", !state.queue.length);
  const valid = state.queue.filter((f) => !queueError(f));
  if (!state.busy) {
    $("compact-upload-status").textContent = state.queue.length ? `${state.queue.length} 个文件待上传 / 续传` : "没有待上传文件";
    updateUploadRing(0, false);
  }
  $("selection-count").textContent = `已选 ${state.queue.length} 个 · ${formatBytes(valid.reduce((n, f) => n + f.size, 0))}`;
  $("upload-button").disabled = state.busy || !state.limits || !valid.length || (state.limits.authentication_required && !state.apiToken);
  $("upload-button").textContent = state.busy ? "上传中…" : "上传 / 继续 →";
  for (const id of ["clear-selection", "file-input", "directory-input", "mapping-input", "api-token"]) $(id).disabled = state.busy;
  for (const id of ["pause-upload", "pause-upload-compact"]) {
    $(id).disabled = !state.busy || state.pauseRequested;
    $(id).classList.toggle("hidden", !state.busy || !state.limits?.resumable_uploads);
  }
  $("shared-intake").classList.toggle("hidden", !state.busy && !state.queue.length);
  $("upload-hint").textContent = state.busy && state.limits?.resumable_uploads ? "可暂停；当前分块完成后保存进度。" : "目录仅加入 DAT；原件保持不变。";
}
function addFiles(files, directory = false) {
  if (state.busy) return;
  const incoming = Array.from(files).filter((f) => !directory || /\.dat$/i.test(f.name));
  const occurrences = /* @__PURE__ */ new Map();
  for (const file of state.queue) {
    const key = JSON.stringify([file.webkitRelativePath || file.name, file.size, file.lastModified]);
    occurrences.set(key, Math.max(occurrences.get(key) || 0, (state.queueOccurrence.get(file) || 0) + 1));
  }
  for (const file of incoming) {
    const key = JSON.stringify([file.webkitRelativePath || file.name, file.size, file.lastModified]);
    state.queueOccurrence.set(file, occurrences.get(key) || 0);
    occurrences.set(key, (occurrences.get(key) || 0) + 1);
    state.queue.push(file);
  }
  const ignored = files.length - incoming.length;
  uploadMessage(directory ? `目录中加入 ${incoming.length} 个 .dat 文件，跳过 ${ignored} 个其他文件。其他格式可用“选择文件”单独添加。` : "");
  renderQueue();
  if (incoming.length) {
    pulseDropZone();
    markEntering("selected-files");
  }
}
async function importMapping(file) {
  if (file.size > 4 * 1024 * 1024) throw new Error("原名映射超过 4 MiB，请检查选中的文件。");
  const value = JSON.parse(await file.text());
  if (!value || Array.isArray(value) || typeof value !== "object") throw new Error("映射需为 JSON 对象：完整 .dat 文件名 → 原始文件名。");
  const entries = Object.entries(value);
  if (!entries.every(([k, v]) => k && typeof v === "string" && v.trim() && v.length <= 1e3)) throw new Error("映射中的名称必须是非空字符串。");
  state.nameMap = Object.fromEntries(entries);
  $("mapping-status").textContent = `已载入 ${entries.length} 条原名映射（仅在当前页面读取）。`;
  renderQueue();
}
function renderErrors(errors) {
  const visible = errors.slice(0, 100);
  for (const id of ["error-list", "upload-error-list"]) {
    const nodes = visible.map(({ original_name, error_message }) => element("li", "", `${original_name}：${error_message}`));
    if (visible.length < errors.length) nodes.push(element("li", "", `另有 ${errors.length - visible.length} 个文件需处理。`));
    replaceBatch($(id), nodes);
  }
  $("upload-error-list").classList.toggle("hidden", !errors.length);
  $("batch-errors").classList.toggle("hidden", !errors.length);
}
const UPLOAD_RING_RADIUS = 7.5;
const UPLOAD_RING_CIRCUMFERENCE = 2 * Math.PI * UPLOAD_RING_RADIUS;
function updateUploadRing(percent, active) {
  const host = $("compact-upload-ring");
  if (!host || typeof document.createElementNS !== "function") return;
  if (!active) {
    host.classList.add("hidden");
    if (host.children.length) host.replaceChildren();
    host._ringFill = null;
    return;
  }
  host.classList.remove("hidden");
  if (!host._ringFill) {
    const svg = svgEl("svg", { viewBox: "0 0 20 20", width: 18, height: 18, "aria-hidden": "true" });
    const track = svgEl("circle", {
      class: "upload-ring-track",
      cx: 10,
      cy: 10,
      r: UPLOAD_RING_RADIUS,
      fill: "none",
      "stroke-width": 2.2
    });
    const fill = svgEl("circle", {
      class: "upload-ring-fill",
      cx: 10,
      cy: 10,
      r: UPLOAD_RING_RADIUS,
      fill: "none",
      "stroke-width": 2.4,
      "stroke-linecap": "round",
      "stroke-dasharray": UPLOAD_RING_CIRCUMFERENCE.toFixed(2)
    });
    svg.append(track, fill);
    host.replaceChildren(svg);
    host._ringFill = fill;
  }
  const clamped = Math.max(0, Math.min(100, Number(percent) || 0));
  const offset = UPLOAD_RING_CIRCUMFERENCE * (1 - clamped / 100);
  host._ringFill.setAttribute("stroke-dashoffset", offset.toFixed(2));
}
let progressRafId = null;
function updateProgressNow() {
  const bytes = state.transferred;
  const percent = state.transferTotal ? Math.min(100, Math.round(bytes / state.transferTotal * 100)) : 0;
  $("progress-bar").value = percent;
  $("progress-label").textContent = `${state.pauseRequested ? "正在暂停" : "上传中"} · ${percent}% · ${formatBytes(bytes)} / ${formatBytes(state.transferTotal)}`;
  $("compact-upload-status").textContent = state.busy ? `${state.pauseRequested ? "正在暂停" : "上传中"} ${percent}% · ${state.active.size} 个文件处理中` : state.queue.length ? `${state.queue.length} 个文件待上传 / 续传` : "没有待上传文件";
  updateUploadRing(percent, state.busy);
  replaceBatch($("active-uploads"), [...state.active].map(([file, status]) => element("li", "", `${file.name} · ${status}`)));
}
function flushProgressUpdate() {
  if (progressRafId !== null && typeof cancelAnimationFrame === "function") {
    cancelAnimationFrame(progressRafId);
    progressRafId = null;
  }
  updateProgressNow();
}
function updateProgress() {
  if (typeof requestAnimationFrame !== "function") {
    updateProgressNow();
    return;
  }
  if (progressRafId !== null) return;
  progressRafId = requestAnimationFrame(() => {
    progressRafId = null;
    updateProgressNow();
  });
}
function setProgress(file, bytes) {
  state.transferred += bytes - (state.progress.get(file) || 0);
  state.progress.set(file, bytes);
}
async function digest(blob) {
  const value = await crypto.subtle.digest("SHA-256", await blob.arrayBuffer());
  return [...new Uint8Array(value)].map((b) => b.toString(16).padStart(2, "0")).join("");
}
const sessionStorageKey = "dat-lab-upload-sessions-v1";
function sessions() {
  try {
    const value = JSON.parse(localStorage.getItem(sessionStorageKey) || "{}");
    return value && typeof value === "object" && !Array.isArray(value) ? value : {};
  } catch {
    return {};
  }
}
function saveSession(key, id) {
  try {
    const value = sessions();
    if (id) value[key] = id;
    else delete value[key];
    localStorage.setItem(sessionStorageKey, JSON.stringify(value));
  } catch {
  }
}
const identityHashes = /* @__PURE__ */ new WeakMap();
async function sessionKey(file) {
  let hashes = identityHashes.get(file);
  if (!hashes) {
    hashes = [];
    const size = state.limits?.chunk_bytes || 8 * 1024 * 1024;
    if (!Number.isInteger(size) || size <= 0 || size > 16 * 1024 * 1024) throw new Error("服务器分块大小无效。");
    for (let offset = 0; offset < file.size; offset += size) hashes.push(await digest(file.slice(offset, offset + size)));
    identityHashes.set(file, hashes);
  }
  return await digest(new Blob([JSON.stringify([file.webkitRelativePath || file.name, file.size, file.lastModified, mappedName(file), state.queueOccurrence.get(file) || 0, hashes])]));
}
async function retry(operation) {
  for (let attempt = 0; ; attempt++) {
    try {
      return await operation();
    } catch (error) {
      if (attempt >= 2 || error.status && error.status < 500 && ![408, 429].includes(error.status)) throw error;
      await new Promise((resolve) => setTimeout(resolve, 500 * (attempt + 1)));
    }
  }
}
async function uploadChunked(file, batchId) {
  const key = await sessionKey(file);
  let session;
  const previous = sessions()[key];
  if (previous) {
    try {
      session = await api(`/uploads/${encodeURIComponent(previous)}`);
    } catch (error) {
      if (error.status !== 404) throw error;
      saveSession(key, null);
    }
  }
  if (!session || ["aborted", "aborting"].includes(session.state)) {
    session = await api("/uploads", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ filename: safeFileName(file.name), size: file.size, mapped_name: mappedName(file), batch_id: batchId }) });
    saveSession(key, session.upload_id);
  }
  const path = `/uploads/${encodeURIComponent(session.upload_id)}`;
  if (session.size !== file.size || session.filename !== safeFileName(file.name) || (session.mapped_name || null) !== (mappedName(file) || null)) throw new Error("已保存会话与当前文件不匹配，请清除本地续传记录后重试。");
  const chunkBytes = session.chunk_bytes;
  if (!Number.isInteger(chunkBytes) || chunkBytes <= 0 || chunkBytes > 16 * 1024 * 1024) throw new Error("服务器分块大小无效。");
  const parts = new Map((session.parts || []).map((p) => [p.part_number, p]));
  const total = Math.ceil(file.size / chunkBytes);
  let acknowledged = 0;
  for (let index = 0; index < total; index++) {
    if (state.pauseRequested) return null;
    const number = index + 1, blob = file.slice(index * chunkBytes, Math.min(file.size, (index + 1) * chunkBytes));
    state.active.set(file, `校验 / 上传分块 ${number}/${total}`);
    updateProgress();
    const hash = await digest(blob), saved = parts.get(number);
    if (saved && (saved.sha256 !== hash || saved.size !== blob.size)) throw new Error("续传文件内容发生变化，已停止，避免混合不同文件。请移除该会话后重新上传。");
    if (!acknowledgedPart(saved)) {
      await retry(async () => {
        try {
          return await api(`${path}/parts/${number}`, { method: "PUT", headers: { "Content-Type": "application/octet-stream", "X-Chunk-SHA256": hash }, body: blob });
        } catch (error) {
          const current = await api(path).catch(() => null);
          const received = current?.parts?.find((p) => p.part_number === number);
          if (acknowledgedPart(received) && received.sha256 === hash && received.size === blob.size) return current;
          throw error;
        }
      });
    }
    acknowledged += blob.size;
    setProgress(file, acknowledged);
    updateProgress();
  }
  if (state.pauseRequested) return null;
  state.active.set(file, "已收齐，正在校验与保存原件…");
  updateProgress();
  const body = await retry(() => api(`${path}/complete`, { method: "POST", timeout: 18e4 }));
  if (!body.files?.[0]?.id) throw new Error("保存未完成，请点击继续以查询会话。");
  saveSession(key, null);
  return body.files[0];
}
function uploadRaw(file, batchId) {
  const params = new URLSearchParams({ batch_id: batchId, filename: file.name, include_batch: "false" });
  const name = mappedName(file);
  if (name) params.set("mapped_name", name);
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", applicationUrl(`/files?${params}`));
    xhr.responseType = "json";
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    Object.entries(authHeaders()).forEach(([key, value]) => xhr.setRequestHeader(key, value));
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) {
        setProgress(file, event.loaded);
        updateProgress();
      }
    };
    xhr.onload = () => {
      const record = xhr.response?.uploaded_file;
      if (xhr.status < 200 || xhr.status >= 300) return reject(responseError(xhr.status, xhr.response));
      if (!record?.id) return reject(new Error(record?.error_message || "未能确认保存结果。请先刷新文件列表。"));
      setProgress(file, file.size);
      resolve(record);
    };
    xhr.onerror = () => reject(new Error("连接中断，请刷新记录后重试。"));
    xhr.send(file);
  });
}
async function upload() {
  if (state.busy || !state.limits) return;
  const valid = state.queue.filter((f) => !queueError(f));
  if (!valid.length) return;
  const errors = state.queue.filter(queueError).map((f) => ({ original_name: f.name, error_message: queueError(f) })), saved = /* @__PURE__ */ new Set();
  const resumable = state.limits.resumable_uploads;
  state.busy = true;
  state.pauseRequested = false;
  state.progress = /* @__PURE__ */ new Map();
  state.transferred = 0;
  state.active = /* @__PURE__ */ new Map();
  state.transferTotal = valid.reduce((n, f) => n + f.size, 0);
  renderQueue();
  renderErrors([]);
  uploadMessage("");
  $("upload-progress").classList.remove("hidden");
  flushProgressUpdate();
  try {
    const created = await api("/batches", { method: "POST" });
    let next = 0;
    await Promise.all(Array.from({ length: Math.min(resumable ? 2 : 1, valid.length) }, async () => {
      while (next < valid.length && !state.pauseRequested) {
        const file = valid[next++];
        state.active.set(file, "准备上传");
        updateProgress();
        try {
          const record = await (resumable ? uploadChunked(file, created.batch_id) : uploadRaw(file, created.batch_id));
          if (record) saved.add(file);
        } catch (error) {
          errors.push({ original_name: file.name, error_message: error.message });
        } finally {
          state.active.delete(file);
          updateProgress();
        }
      }
    }));
    uploadMessage(`已保存 ${saved.size} 个文件。${state.pauseRequested ? "已暂停，点击“继续”可从已确认的分块恢复。" : ""}${errors.length ? ` ${errors.length} 个文件需处理，可保留队列重试。` : ""}`, !saved.size && !!errors.length);
  } catch (error) {
    uploadMessage(error.message, true);
  } finally {
    state.queue = state.queue.filter((file) => !saved.has(file));
    state.busy = false;
    state.active.clear();
    $("upload-progress").classList.add("hidden");
    renderErrors(errors);
    flushProgressUpdate();
    renderQueue();
  }
  if (saved.size) {
    state.corpusCounts = null;
    const previousIds = new Set(state.records.map((f) => f.id));
    await loadRecords();
    const addedIds = state.records.map((f) => f.id).filter((id) => !previousIds.has(id));
    if (addedIds.length) {
      state.newFileIds = new Set(addedIds);
      const body = $("results-body");
      if (body) {
        for (const row of body.children) {
          if (row.dataset?.fileId && state.newFileIds.has(row.dataset.fileId)) row.classList.add("is-new");
        }
      }
      if (newFileFlashTimer) clearTimeout(newFileFlashTimer);
      newFileFlashTimer = setTimeout(() => {
        newFileFlashTimer = null;
        state.newFileIds.clear();
        const rowsBody = $("results-body");
        if (rowsBody) {
          for (const row of rowsBody.children) row.classList.remove("is-new");
        }
      }, 2400);
    }
    if (state.workspace === "structure") await loadSchemaGroups();
    if (state.workspace === "taxonomy") await loadTaxonomyFiles();
    if (state.workspace === "memories") await loadMemories();
    if (state.workspace === "review") await loadReviewQueue();
    if (state.workspace === "export") await loadExportWorkspace();
    if (isWorkbenchEnabled()) {
      refreshReviewBadge();
      await refreshFlowCounts();
    }
    bump($("tab-count-files"));
  }
}
function isWorkbenchEnabled() {
  return state.limits?.memory_workbench === true;
}
function badge(file) {
  const group = telemetryCategory(file.detected_type, file.confidence);
  return element(
    "span",
    `type-badge ${group}`,
    file.detected_type.toUpperCase() + (file.confidence === "heuristic" ? " ≈" : "")
  );
}
function telemetryCategory(detectedType, confidence) {
  const type = String(detectedType || "").toLowerCase();
  if (confidence === "unknown" || type === "unknown" || !type) return "unknown";
  if (["json", "jsonl", "csv", "tsv", "xml", "sqlite"].includes(type)) return "data";
  if (["zip", "gzip", "bzip2", "xz", "zlib", "7z", "rar", "tar"].includes(type)) return "archive";
  if (["png", "jpeg", "jpg", "gif", "webp", "bmp", "mp3", "mp4", "wav", "flac", "ogg", "webm", "mov", "mkv", "avi"].includes(type)) return "media";
  return "document";
}
function ensureTypeFilterOption(type) {
  const select = $("type-filter");
  if (!select || type === "all") return;
  if (!Array.from(select.options || []).some((option) => option.value === type)) {
    const option = element("option", "", type.toUpperCase());
    option.value = type;
    select.append(option);
  }
}
function renderCorpusTelemetry() {
  const host = $("corpus-telemetry");
  const bar = $("corpus-telemetry-bar");
  const legend = $("corpus-telemetry-legend");
  if (!host || !bar || !legend) return;
  const filter = fileFilter();
  const isUnfiltered = !filter.query && filter.type === "all" && filter.topic === "all";
  let entries = null;
  if (isUnfiltered || !state.corpusCounts) {
    const counts = /* @__PURE__ */ new Map();
    for (const file of state.records) {
      const type = String(file.detected_type || "unknown").toLowerCase();
      const prev = counts.get(type);
      if (prev) {
        prev.count += 1;
      } else {
        counts.set(type, { type, count: 1, category: telemetryCategory(type, file.confidence) });
      }
    }
    entries = [...counts.values()].sort((a, b) => b.count - a.count || a.type.localeCompare(b.type));
    if (isUnfiltered) state.corpusCounts = entries.length ? entries : null;
  } else {
    entries = state.corpusCounts;
  }
  if (!entries || !entries.length || (!state.records.length && filter.type === "all")) {
    host.classList.add("hidden");
    bar.replaceChildren();
    legend.replaceChildren();
    return;
  }
  const total = entries.reduce((sum, item) => sum + item.count, 0);
  if (!total) {
    host.classList.add("hidden");
    return;
  }
  host.classList.remove("hidden");
  const activeType = filter.type;
  const barNodes = [];
  const legendNodes = [];
  const toggleTypeFilter = (type) => {
    const next = activeType === type ? "all" : type;
    ensureTypeFilterOption(next);
    $("type-filter").value = next;
    applyRecordTypeFilter();
  };
  for (const item of entries.slice(0, 8)) {
    const pct = Math.max(1, Math.round(item.count / total * 100));
    const pressed = activeType === item.type;
    const labelText = item.type.toUpperCase();
    const seg = element("button", `telemetry-segment telemetry-cat-${item.category}`);
    seg.type = "button";
    seg.setAttribute("aria-pressed", String(pressed));
    seg.setAttribute("aria-label", `${labelText}：${item.count} 个 (${pct}%)，点击筛选`);
    seg.title = `${labelText} · ${item.count} 个 (${pct}%)`;
    if (seg.style) {
      seg.style.setProperty?.("--seg-weight", String(item.count));
    }
    seg.addEventListener("click", () => toggleTypeFilter(item.type));
    barNodes.push(seg);

    const leg = element("button", "telemetry-legend-item");
    leg.type = "button";
    leg.setAttribute("aria-pressed", String(pressed));
    leg.append(
      element("span", `telemetry-swatch telemetry-cat-${item.category}`),
      element("span", "", labelText),
      element("span", "tabular-num", `${item.count} (${pct}%)`)
    );
    leg.addEventListener("click", () => toggleTypeFilter(item.type));
    legendNodes.push(leg);
  }
  replaceBatch(bar, barNodes);
  replaceBatch(legend, legendNodes);
}
function syncSelectedFileRows() {
  const body = $("results-body");
  if (!body) return;
  for (const row of body.children) {
    if (row.dataset?.fileId !== void 0) {
      row.classList.toggle("is-selected", row.dataset.fileId === state.selectedFileId);
    }
  }
}
function syncSelectedMemoryRows() {
  const body = $("memories-body");
  if (!body) return;
  for (const row of body.children) {
    if (row.dataset?.memoryId !== void 0) {
      row.classList.toggle("is-selected", row.dataset.memoryId === state.selectedMemoryId);
    }
  }
}
function fileFilter() {
  return { query: $("search").value.trim(), type: $("type-filter").value || "all",
    topic: state.limits?.topic_classification ? $("topic-filter").value || "all" : "all" };
}
const topicStatusLabels = { classified: "已生成主题，待复核", insufficient_evidence: "证据不足，尚未分类", unsupported: "尚无可分类正文", pending: "待分类" };
function topicLabel(code) {
  return state.limits?.topic_labels?.[code] || state.taxonomy?.topics?.[code]?.label_zh || code;
}
function supportsServerFileFilters() {
  return state.limits?.server_file_filters === true || state.limits?.resumable_uploads === true;
}
function renderRecords() {
  const serverFilters = supportsServerFileFilters();
  const filter = fileFilter();
  const query = filter.query.toLocaleLowerCase();
  const visible = serverFilters ? state.records : state.records.filter((file) => file.original_name.toLocaleLowerCase().includes(query) && (filter.type === "all" || file.detected_type === filter.type));
  $("search").placeholder = serverFilters ? "搜索文件名" : "搜索已加载文件名";
  $("search").setAttribute("aria-label", serverFilters ? "搜索全部文件名" : "搜索已加载文件名");
  $("type-filter").setAttribute("aria-label", serverFilters ? "文件格式" : "已加载文件的格式");
  const maxVisibleSize = visible.reduce((max, file) => Math.max(max, Number(file.file_size) || 0), 0);
  const canSvg = typeof document.createElementNS === "function";
  const rows = [];
  for (const file of visible) {
    const row = element("tr");
    row.dataset.fileId = file.id;
    if (file.id === state.selectedFileId) row.classList.add("is-selected");
    if (state.newFileIds.has(file.id)) row.classList.add("is-new");
    const name = element("td", "filename");
    const label = element("span", "filename-text", file.original_name);
    label.title = file.original_name;
    name.append(label);
    if (state.limits?.topic_classification) {
      const topics = (file.topic_codes || []).map(topicLabel);
      const text = topics.length ? topics.join("、") : topicStatusLabels[file.topic_status] || "待分类";
      const topic = element("span", `file-topic${topics.length ? " classified" : ""}`, text);
      topic.title = text;
      name.append(topic);
    }
    if (file.workbench_summary) {
      const wb = file.workbench_summary;
      const notes = [];
      if (wb.reverse_status && wb.reverse_status !== "none" && wb.reverse_status !== "not_needed") notes.push(`还原:${wb.reverse_status}`);
      if (wb.memory_item_count > 0) notes.push(`${wb.memory_item_count} 条记忆`);
      if (wb.pending_clause_count > 0) notes.push(`${wb.pending_clause_count} 待审核`);
      if (notes.length) name.append(element("span", "file-topic", notes.join(" · ")));
    }
    const detected = element("td");
    detected.append(badge(file));
    const sizeCell = element("td", "size-cell");
    sizeCell.append(element("span", "size-text tabular-num", formatBytes(file.file_size)));
    if (canSvg && maxVisibleSize > 0) {
      const ratio = Math.log10((Number(file.file_size) || 0) + 1) / Math.log10(maxVisibleSize + 1);
      const pct = Math.max(4, Math.min(100, Math.round(ratio * 100)));
      const meter = element("span", "size-meter");
      meter.setAttribute("aria-hidden", "true");
      const svg = svgEl("svg", { viewBox: "0 0 100 3", preserveAspectRatio: "none" });
      svg.append(svgEl("rect", { class: "size-meter-fill", x: 0, y: 0, width: pct, height: 3, rx: 1.5 }));
      meter.append(svg);
      sizeCell.append(meter);
    }
    const status = element("td");
    status.append(element("span", `status${file.confidence === "signature" ? "" : " review"}`, file.confidence === "signature" ? "已识别" : file.confidence === "heuristic" ? "需复核" : "待识别"));
    const action = element("td");
    const button = element("button", "detail-button", "查看");
    button.type = "button";
    button.setAttribute("aria-label", `查看 ${file.original_name}`);
    button.addEventListener("click", (event) => {
      event.stopPropagation();
      showDetails(file.id, button);
    });
    action.append(button);
    row.addEventListener("click", () => showDetails(file.id, button));
    row.append(name, detected, sizeCell, status, action);
    rows.push(row);
  }
  replaceBatch($("results-body"), rows);
  $("table-wrapper").classList.toggle("hidden", !visible.length);
  $("empty-state").classList.toggle("hidden", !!visible.length);
  const filtered = !!filter.query || filter.type !== "all" || filter.topic !== "all";
  $("empty-title").textContent = filtered ? (serverFilters ? "没有匹配的文件" : "已加载文件中无匹配") : "还没有文件";
  $("empty-copy").textContent = filtered ? (serverFilters ? "换一个名称或格式再试。" : "可加载更多文件，或更换名称和格式。") : "点击右上角“上传文件”开始。";
  $("showing-count").textContent = serverFilters ? `已显示 ${state.records.length} / ${state.total} 个${filtered ? "匹配文件" : "文件"}` : `已加载 ${state.records.length} / 全部 ${state.total}，当前筛选显示 ${visible.length}`;
  $("load-more").classList.toggle("hidden", state.records.length >= state.total);
  renderCorpusTelemetry();
}
async function loadRecords(append = false, { entering = true } = {}) {
  const token = ++state.recordsRequest, filter = fileFilter(), serverFilters = supportsServerFileFilters();
  const filterKey = serverFilters ? JSON.stringify(filter) : "local";
  append = append && state.recordsFilter === filterKey;
  const signal = nextAbortSignal("records");
  state.loading = true;
  $("refresh-button").disabled = true;
  $("load-more").disabled = true;
  $("list-error").classList.add("hidden");
  if (isRealDom() && !append && !state.records.length && !state.limits?.authentication_required) {
    replaceBatch($("results-body"), buildSkeletonRows(5, 5));
    $("table-wrapper").classList.remove("hidden");
    $("empty-state").classList.add("hidden");
  }
  try {
    const params = `limit=100&offset=${append ? state.records.length : 0}${serverFilters && filter.query ? `&q=${encodeURIComponent(filter.query)}` : ""}${serverFilters && filter.type !== "all" ? `&type=${encodeURIComponent(filter.type)}` : ""}${filter.topic !== "all" ? `&topic=${encodeURIComponent(filter.topic)}` : ""}${isWorkbenchEnabled() ? "&include_workbench=true" : ""}`;
    const data = await api(`/files?${params}`, signal ? { signal } : void 0);
    if (token !== state.recordsRequest || (serverFilters && JSON.stringify(filter) !== JSON.stringify(fileFilter()))) return;
    state.records = append ? [...state.records, ...data.files] : data.files;
    state.recordsFilter = filterKey;
    state.total = data.total;
    setCountText($("record-count"), data.total);
    if (!filter.query && filter.type === "all" && filter.topic === "all") {
      state.flow.files = Number(data.total) || 0;
    }
    for (const type of new Set(state.records.map((file) => file.detected_type))) {
      ensureTypeFilterOption(type);
    }
    renderRecords();
    if (!append && entering && state.records.length) markEntering("table-wrapper");
    updateFlowState();
  } catch (error) {
    if (isAbortError(error) || token !== state.recordsRequest) return;
    $("list-error").textContent = `${error.message} 点击“刷新”重试。`;
    $("list-error").classList.remove("hidden");
    if (!state.records.length) {
      $("results-body").replaceChildren();
      $("table-wrapper").classList.add("hidden");
      $("empty-state").classList.remove("hidden");
      $("empty-title").textContent = "暂时无法读取文件";
      $("empty-copy").textContent = "已保存的原件不受影响。";
      $("showing-count").textContent = "读取失败";
    }
  } finally {
    if (token === state.recordsRequest) {
      state.loading = false;
      $("refresh-button").disabled = false;
      $("load-more").disabled = false;
    }
  }
}
let searchTimer;
function scheduleRecordSearch() {
  clearTimeout(searchTimer);
  if (!supportsServerFileFilters()) { renderRecords(); return; }
  ++state.recordsRequest;
  $("load-more").disabled = true;
  searchTimer = setTimeout(() => loadRecords(false, { entering: false }), 220);
}
function applyRecordTypeFilter() {
  clearTimeout(searchTimer);
  if (supportsServerFileFilters()) return loadRecords();
  renderRecords();
}
function openUploadDialog(trigger = document.activeElement) {
  if ($("detail-dialog").open) $("detail-dialog").close();
  if (!$("upload-dialog").open) {
    state.uploadReturnFocus = trigger;
    $("upload-dialog").showModal();
  }
  if (!state.limits) loadConfiguration();
}
function closeUploadDialog() {
  $("upload-dialog").close();
}
function restoreFocus(target, dialog) {
  const active = document.activeElement;
  if (dialog.open || (active && active !== document.body && active !== target && !dialog.contains(active))) return;
  if (target && target.isConnected !== false && typeof target.focus === "function") target.focus();
}
function downloadLink(label, path, fallbackName, feedback) {
  const link = element("a", "button button-secondary", label);
  link.href = applicationUrl(path);
  link.setAttribute("download", "");
  link.addEventListener("click", async (event) => {
    if (!state.limits?.authentication_required) return;
    event.preventDefault();
    if (link.getAttribute("aria-busy") === "true") return;
    link.setAttribute("aria-busy", "true");
    feedback.textContent = "正在准备下载…";
    try {
      const response = await request(path, { timeout: 600000 });
      const disposition = response.headers.get("Content-Disposition") || "";
      const encodedName = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
      const name = encodedName ? decodeURIComponent(encodedName) : disposition.match(/filename="([^"]+)"/i)?.[1] || fallbackName;
      const url = URL.createObjectURL(await response.blob());
      const temporary = element("a");
      temporary.href = url;
      temporary.download = safeFileName(name);
      document.body.append(temporary);
      temporary.click();
      temporary.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      feedback.textContent = "";
    } catch (error) {
      feedback.textContent = `下载失败：${error.message}`;
    } finally {
      link.removeAttribute("aria-busy");
    }
  });
  return link;
}
const previewImageTypes = new Set(["image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp"]);
const previewAudioTypes = new Set(["audio/mpeg", "audio/mp3", "audio/wav", "audio/x-wav", "audio/ogg", "audio/flac", "audio/webm", "audio/mp4", "audio/aac"]);
const previewVideoTypes = new Set(["video/mp4", "video/webm", "video/ogg", "video/quicktime"]);
const previewErrorMessages = {
  410: "原件已无法读取。",
  413: "此文件超过预览大小上限，可以下载原件。",
  415: "此文件格式无法预览，可以下载原件。"
};
const certaintyLabels = {
  certain: "已确定",
  uncertain: "证据不足",
  conflicting: "规则冲突",
  unsupported: "无正文/不支持"
};
const reverseStepLabels = {
  xor: "XOR 还原",
  xor_decode: "XOR 还原",
  gzip: "GZIP 解压",
  bzip2: "BZIP2 解压",
  xz: "XZ 解压",
  zlib: "ZLIB 解压",
  magic_rename: "魔数识别",
  container_detect: "容器识别"
};
const sourceFormatLabels = {
  chatgpt_mapping: "ChatGPT 对话树",
  messages_array: "Messages 对话数组",
  jsonl: "JSONL 逐行记录",
  generic_array: "通用 JSON 数组"
};
const subtypeOptions = [
  ["photo", "照片 (photo)"],
  ["screenshot", "截图 (screenshot)"],
  ["document_scan", "文档扫描 (document_scan)"],
  ["chart_whiteboard", "图表/白板 (chart_whiteboard)"],
  ["graphic_icon", "图标/插画 (graphic_icon)"],
  ["unknown", "未知图片 (unknown)"]
];
function textNode(value) {
  return typeof document.createTextNode === "function" ? document.createTextNode(String(value)) : element("span", "", String(value));
}
function escapeRegExp(value) {
  return String(value).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}
function appendHighlightedText(container, rawText, terms = []) {
  const text = String(rawText ?? "");
  const cleanTerms = [...new Set((terms || []).map((t) => String(t || "").trim()).filter((t) => t.length >= 2))]
    .sort((a, b) => b.length - a.length)
    .slice(0, 40);
  if (!text || !cleanTerms.length) {
    container.append(textNode(text));
    return;
  }
  const regex = new RegExp(`(${cleanTerms.map(escapeRegExp).join("|")})`, "gi");
  let lastIndex = 0;
  let match;
  while ((match = regex.exec(text)) !== null) {
    if (match.index > lastIndex) container.append(textNode(text.slice(lastIndex, match.index)));
    container.append(element("mark", "evidence-mark", match[0]));
    lastIndex = match.index + match[0].length;
    if (match[0].length === 0) regex.lastIndex++;
  }
  if (lastIndex < text.length) container.append(textNode(text.slice(lastIndex)));
}
function extractEvidenceTerms(clauses = [], extraTerms = []) {
  const terms = new Set((extraTerms || []).filter((t) => typeof t === "string" && t.trim().length >= 2));
  for (const clause of clauses || []) {
    const ev = clause?.evidence;
    if (!ev) continue;
    if (Array.isArray(ev)) {
      for (const item of ev) {
        if (typeof item === "string" && item.trim()) terms.add(item.trim());
        else if (typeof item?.term === "string" && item.term.trim()) terms.add(item.term.trim());
      }
    } else if (typeof ev === "object") {
      for (const list of [ev.terms, ev.matched_terms, ev.matches, ev.label_evidence]) {
        if (!Array.isArray(list)) continue;
        for (const item of list) {
          if (typeof item === "string" && item.trim()) terms.add(item.trim());
          else if (typeof item?.term === "string" && item.term.trim()) terms.add(item.term.trim());
        }
      }
      if (typeof ev.term === "string" && ev.term.trim()) terms.add(ev.term.trim());
    }
  }
  return [...terms];
}
function formatReverseStep(step) {
  if (typeof step === "string") return reverseStepLabels[step] || step;
  if (!step || typeof step !== "object") return "";
  const kind = step.op || step.step || step.method || step.type || "";
  const label = reverseStepLabels[kind] || kind || "安全还原";
  if (step.key !== void 0) return `${label}(key=${step.key})`;
  return label;
}
function buildReverseBadges(data) {
  const row = element("div", "pill-row");
  const reverse = data?.reverse;
  const detected = String(data?.detected_type || "").toUpperCase();
  if (reverse?.applied && Array.isArray(reverse.steps) && reverse.steps.length) {
    const chain = reverse.steps.map(formatReverseStep).filter(Boolean).join(" → ");
    const target = String(reverse.extension || data?.detected_type || "").replace(/^\./, "").toUpperCase();
    row.append(element("span", "reverse-badge", `安全还原：${chain}${target ? ` → ${target}` : ""}`));
  } else if (reverse?.status && reverse.status !== "none" && reverse.status !== "not_needed") {
    row.append(element("span", "reverse-badge", `还原状态：${reverse.status}`));
  } else if (detected) {
    row.append(element("span", "pill", `真实格式：${detected}`));
  }
  if (data?.sub_type) row.append(element("span", "pill", `子类型：${data.sub_type}`));
  for (const flag of (data?.quality_flags || []).slice(0, 6)) {
    row.append(element("span", "pill", String(flag)));
  }
  return row;
}
function buildPreviewTable(headers, rows, terms = [], tableClass = "preview-table") {
  const wrap = element("div", "preview-table-wrap");
  const table = element("table", tableClass);
  if (Array.isArray(headers) && headers.length) {
    const thead = element("thead");
    const tr = element("tr");
    const thNodes = [];
    for (const h of headers) {
      const th = element("th");
      appendHighlightedText(th, h == null ? "" : String(h), terms);
      thNodes.push(th);
    }
    appendBatch(tr, thNodes);
    thead.append(tr);
    table.append(thead);
  }
  const tbody = element("tbody");
  const trNodes = [];
  for (const row of rows || []) {
    const tr = element("tr");
    const cells = Array.isArray(row) ? row : [row];
    const tdNodes = [];
    for (const cell of cells) {
      const td = element("td");
      appendHighlightedText(td, cell == null ? "" : String(cell), terms);
      tdNodes.push(td);
    }
    appendBatch(tr, tdNodes);
    trNodes.push(tr);
  }
  appendBatch(tbody, trNodes);
  table.append(tbody);
  wrap.append(table);
  return wrap;
}
function buildConversationCards(messages = [], terms = []) {
  const list = element("div", "conversation-list");
  if (!messages.length) {
    list.append(element("p", "workspace-status", "暂无可展示的对话消息。"));
    return list;
  }
  const cards = [];
  for (const msg of messages) {
    const role = String(msg?.role || msg?.author || "message").toLowerCase();
    const card = element("article", `conversation-card role-${role === "user" ? "user" : role === "assistant" ? "assistant" : "other"}`);
    const header = element("div", "panel-heading");
    header.append(element("span", "conversation-role", role));
    if (msg?.timestamp || msg?.create_time) header.append(element("small", "workspace-status", String(msg.timestamp || msg.create_time)));
    const body = element("p", "doc-paragraph");
    const contentText = typeof msg === "string" ? msg : (msg?.text ?? msg?.content ?? JSON.stringify(msg));
    appendHighlightedText(body, contentText, terms);
    card.append(header, body);
    cards.push(card);
  }
  appendBatch(list, cards);
  return list;
}
function wireRichTabListKeys(tabs, selectIndex) {
  tabs.addEventListener("keydown", (event) => {
    const count = tabs.children.length;
    if (!count) return;
    let current = 0;
    for (let i = 0; i < count; i++) {
      if (tabs.children[i].getAttribute("aria-selected") === "true") {
        current = i;
        break;
      }
    }
    let next = null;
    if (event.key === "ArrowRight") next = (current + 1) % count;
    else if (event.key === "ArrowLeft") next = (current + count - 1) % count;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = count - 1;
    if (next !== null) {
      event.preventDefault();
      selectIndex(next);
      tabs.children[next]?.focus?.();
    }
  });
}
function renderRichPreview(container, data, options = {}) {
  const { fileId = "", fileName = "", highlightTerms = [], isCurrent = () => true, onOpenMemories = null } = options;
  const terms = [...new Set([...(highlightTerms || []), ...(data?.evidence_terms || [])])];
  const urls = [];
  const controllers = [];
  function dispose() {
    for (const ctrl of controllers) ctrl.abort();
    controllers.length = 0;
    for (const url of urls) URL.revokeObjectURL(url);
    urls.length = 0;
  }
  async function fetchBlobUrl(urlPath, allowedTypes) {
    const ctrl = new AbortController();
    controllers.push(ctrl);
    const signal = AbortSignal.any([ctrl.signal, AbortSignal.timeout(30000)]);
    const response = await request(urlPath, { signal, redirect: "error" });
    if (!isCurrent()) return null;
    const mime = (response.headers.get("X-Preview-Mime") || response.headers.get("Content-Type") || "").split(";")[0].trim().toLowerCase();
    if (allowedTypes && mime && !allowedTypes.has(mime)) {
      throw new Error(`不支持的预览 MIME：${mime}`);
    }
    const bytes = await response.arrayBuffer();
    if (!isCurrent()) return null;
    const blobUrl = URL.createObjectURL(new Blob([bytes], { type: mime || "application/octet-stream" }));
    urls.push(blobUrl);
    return { blobUrl, mime, bytes };
  }

  container.replaceChildren();
  const root = element("div", "rich-preview-container");
  root.append(buildReverseBadges(data));
  const sp = data?.structured_preview || {};
  const rawKind = sp.kind || data?.category || "text";
  const kindAliases = { word: "document", excel: "spreadsheet", ppt: "presentation", json_memories: "json_memory" };
  const kind = kindAliases[rawKind] || rawKind;
  const mediaUrl = data?.media_preview_url || (fileId ? `/files/${encodeURIComponent(fileId)}/preview?reversed=1` : "");

  if (kind === "document") {
    const blocksWrap = element("div", "doc-blocks");
    const blockNodes = [];
    for (const block of sp.blocks || []) {
      const bType = block?.type || "paragraph";
      const node = element(bType === "heading" ? "h4" : "p", bType === "heading" ? "doc-heading" : "doc-paragraph");
      appendHighlightedText(node, block?.text ?? "", terms);
      blockNodes.push(node);
    }
    if (!sp.blocks?.length && sp.text) {
      const p = element("p", "doc-paragraph");
      appendHighlightedText(p, sp.text, terms);
      blockNodes.push(p);
    }
    appendBatch(blocksWrap, blockNodes);
    if (blocksWrap.children.length) root.append(blocksWrap);
    for (const tbl of sp.tables || []) {
      root.append(buildPreviewTable(tbl.headers || [], tbl.rows || [], terms));
    }
  } else if (kind === "spreadsheet") {
    const sheets = Array.isArray(sp.sheets) ? sp.sheets : [];
    if (!sheets.length) {
      root.append(element("p", "workspace-status", "表格为空或未提取到工作表。"));
    } else {
      const tabs = element("div", "rich-preview-tabs");
      tabs.setAttribute("role", "tablist");
      tabs.setAttribute("aria-label", "工作表切换");
      const meta = element("p", "workspace-status");
      const sheetHost = element("div");
      const showSheet = (idx) => {
        const sheet = sheets[idx] || sheets[0];
        for (let i = 0; i < tabs.children.length; i++) {
          const active = i === idx;
          tabs.children[i].setAttribute("aria-selected", String(active));
          tabs.children[i].tabIndex = active ? 0 : -1;
        }
        meta.textContent = `工作表：${sheet.name || `Sheet ${idx + 1}`} · 共 ${sheet.total_rows ?? sheet.rows?.length ?? 0} 行 × ${sheet.total_cols ?? sheet.headers?.length ?? 0} 列`;
        sheetHost.replaceChildren(buildPreviewTable(sheet.headers || [], sheet.rows || [], terms));
      };
      const tabButtons = [];
      sheets.forEach((sheet, idx) => {
        const btn = element("button", "rich-tab-btn", sheet.name || `Sheet ${idx + 1}`);
        btn.type = "button";
        btn.setAttribute("role", "tab");
        btn.setAttribute("aria-selected", String(idx === 0));
        btn.tabIndex = idx === 0 ? 0 : -1;
        btn.addEventListener("click", () => showSheet(idx));
        tabButtons.push(btn);
      });
      appendBatch(tabs, tabButtons);
      wireRichTabListKeys(tabs, showSheet);
      root.append(tabs, meta, sheetHost);
      showSheet(0);
    }
  } else if (kind === "presentation") {
    const slides = Array.isArray(sp.slides) ? sp.slides : [];
    if (!slides.length) {
      root.append(element("p", "workspace-status", "未提取到幻灯片内容。"));
    } else {
      const slideNodes = [];
      for (const slide of slides) {
        const card = element("article", "slide-card");
        const heading = element("h4", "", `第 ${slide.slide_number ?? ""} 页${slide.title ? ` · ${slide.title}` : ""}`);
        card.append(heading);
        for (const line of slide.texts || []) {
          const p = element("p", "doc-paragraph");
          appendHighlightedText(p, line, terms);
          card.append(p);
        }
        if (slide.notes) {
          const notes = element("p", "slide-notes");
          appendHighlightedText(notes, `备注：${slide.notes}`, terms);
          card.append(notes);
        }
        slideNodes.push(card);
      }
      appendBatch(root, slideNodes);
    }
  } else if (kind === "pdf") {
    const tabs = element("div", "rich-preview-tabs");
    tabs.setAttribute("role", "tablist");
    tabs.setAttribute("aria-label", "PDF 预览方式");
    const pdfBtn = element("button", "rich-tab-btn", "PDF 页面预览");
    pdfBtn.type = "button";
    pdfBtn.setAttribute("role", "tab");
    pdfBtn.setAttribute("aria-selected", "true");
    pdfBtn.tabIndex = 0;
    const ocrBtn = element("button", "rich-tab-btn", `提取 / OCR 文本 (${(sp.pages_preview || []).length} 页)`);
    ocrBtn.type = "button";
    ocrBtn.setAttribute("role", "tab");
    ocrBtn.setAttribute("aria-selected", "false");
    ocrBtn.tabIndex = -1;
    tabs.append(pdfBtn, ocrBtn);
    const pdfHost = element("div");
    const ocrHost = element("div", "doc-blocks");
    ocrHost.hidden = true;
    const pageCards = [];
    for (const page of sp.pages_preview || []) {
      const card = element("article", "slide-card");
      card.append(element("strong", "", `第 ${page.page ?? "?"} 页${page.source ? ` · ${page.source}` : ""}`));
      const p = element("p", "doc-paragraph");
      appendHighlightedText(p, page.text || "", terms);
      card.append(p);
      pageCards.push(card);
    }
    appendBatch(ocrHost, pageCards);
    if (!ocrHost.children.length) ocrHost.append(element("p", "workspace-status", "未提取到 PDF 文本或 OCR 内容。"));
    const loadPdfFrame = async () => {
      if (navigator.pdfViewerEnabled === false) {
        pdfHost.replaceChildren(element("p", "preview-status", "此浏览器无法在页面中显示 PDF，可切换查看提取文本或下载原件。"));
        return;
      }
      if (!mediaUrl) return;
      pdfHost.replaceChildren(element("p", "preview-status", "正在加载 PDF 预览…"));
      try {
        const res = await fetchBlobUrl(mediaUrl, new Set(["application/pdf"]));
        if (!res || !isCurrent()) return;
        const frame = element("iframe", "original-preview-pdf");
        frame.title = `PDF 预览：${fileName}`;
        frame.src = res.blobUrl;
        pdfHost.replaceChildren(frame);
      } catch (err) {
        if (isCurrent()) pdfHost.replaceChildren(element("p", "preview-status", `PDF 预览加载失败：${err.message}`));
      }
    };
    const showPdfTab = (index) => {
      const showPdf = index === 0;
      pdfBtn.setAttribute("aria-selected", String(showPdf));
      pdfBtn.tabIndex = showPdf ? 0 : -1;
      ocrBtn.setAttribute("aria-selected", String(!showPdf));
      ocrBtn.tabIndex = showPdf ? -1 : 0;
      pdfHost.hidden = !showPdf;
      ocrHost.hidden = showPdf;
    };
    pdfBtn.addEventListener("click", () => showPdfTab(0));
    ocrBtn.addEventListener("click", () => showPdfTab(1));
    wireRichTabListKeys(tabs, showPdfTab);
    root.append(tabs, pdfHost, ocrHost);
    loadPdfFrame();
  } else if (kind === "image") {
    const imgHost = element("div");
    const metaPills = element("div", "pill-row");
    if (sp.subtype) metaPills.append(element("span", "pill", `图片子类型：${sp.subtype}`));
    if (sp.width && sp.height) metaPills.append(element("span", "pill tabular-num", `${sp.width} × ${sp.height}`));
    if (sp.phash) metaPills.append(element("span", "pill mono", `pHash: ${sp.phash}`));
    if (sp.ocr_confidence != null) metaPills.append(element("span", "pill tabular-num", `OCR 置信度：${sp.ocr_confidence}`));
    if (metaPills.children.length) root.append(metaPills);
    root.append(imgHost);
    if (mediaUrl) {
      imgHost.replaceChildren(element("p", "preview-status", "正在加载图片预览…"));
      fetchBlobUrl(mediaUrl, previewImageTypes).then((res) => {
        if (!res || !isCurrent()) return;
        const img = element("img", "original-preview-image");
        img.alt = `图片预览：${fileName}`;
        img.src = res.blobUrl;
        imgHost.replaceChildren(img);
      }).catch((err) => {
        if (isCurrent()) imgHost.replaceChildren(element("p", "preview-status", `图片预览加载失败：${err.message}`));
      });
    }
    if (Array.isArray(sp.qr_codes) && sp.qr_codes.length) {
      const qrBox = element("div", "slide-card");
      qrBox.append(element("strong", "", `检测到 ${sp.qr_codes.length} 个二维码 / 条码`));
      const ul = element("ul");
      for (const qr of sp.qr_codes) {
        const li = element("li", "mono");
        appendHighlightedText(li, typeof qr === "string" ? qr : `${qr.type || "QR"}: ${qr.data || JSON.stringify(qr)}`, terms);
        ul.append(li);
      }
      qrBox.append(ul);
      root.append(qrBox);
    }
    const exifEntries = Object.entries({ ...(sp.exif || {}), ...(sp.png_text || {}) });
    if (exifEntries.length) {
      const details = element("details", "schema-details");
      details.append(element("summary", "", `EXIF / PNG 元数据 (${exifEntries.length} 项)`), buildPreviewTable(["字段", "值"], exifEntries.map(([k, v]) => [k, typeof v === "string" ? v : JSON.stringify(v)]), terms));
      root.append(details);
    }
    if (sp.ocr_text) {
      const ocrBox = element("div", "doc-blocks");
      ocrBox.append(element("strong", "", "OCR 识别文本"));
      const pre = element("pre", "original-preview-text");
      appendHighlightedText(pre, sp.ocr_text, terms);
      ocrBox.append(pre);
      root.append(ocrBox);
    }
  } else if (kind === "json_memory") {
    const info = element("div", "pill-row");
    if (sp.source_format) info.append(element("span", "pill", `格式：${sourceFormatLabels[sp.source_format] || sp.source_format}`));
    if (sp.item_count != null) info.append(element("span", "pill tabular-num", `拆解记忆条目：${sp.item_count} 条`));
    root.append(info);
    if (fileId && typeof onOpenMemories === "function") {
      const jump = element("button", "button button-secondary", "在「记忆条目」中查看全部子条目");
      jump.type = "button";
      jump.addEventListener("click", () => onOpenMemories(fileId, fileName));
      root.append(jump);
    }
    const msgs = Array.isArray(sp.messages) ? sp.messages : Array.isArray(sp.sample_messages) ? sp.sample_messages : [];
    if (msgs.length) {
      root.append(buildConversationCards(msgs, terms));
    } else if (Array.isArray(sp.items) && sp.items.length) {
      const sampleMsgs = sp.items.flatMap((it) => Array.isArray(it.messages) ? it.messages : [{ role: it.title || "item", text: it.excerpt || it.text || JSON.stringify(it) }]);
      root.append(buildConversationCards(sampleMsgs.slice(0, 30), terms));
    }
  } else if (kind === "media") {
    const mediaHost = element("div");
    root.append(mediaHost);
    const isVideo = sp.media_type === "video" || (data?.reverse?.mime_type || "").startsWith("video/");
    if (mediaUrl) {
      mediaHost.replaceChildren(element("p", "preview-status", "正在加载音视频流…"));
      fetchBlobUrl(mediaUrl, isVideo ? previewVideoTypes : new Set([...previewAudioTypes, ...previewVideoTypes])).then((res) => {
        if (!res || !isCurrent()) return;
        const player = element(res.mime.startsWith("video/") || isVideo ? "video" : "audio", "media-player");
        player.controls = true;
        player.src = res.blobUrl;
        mediaHost.replaceChildren(player);
      }).catch((err) => {
        if (isCurrent()) mediaHost.replaceChildren(element("p", "preview-status", `音视频预览加载失败：${err.message}`));
      });
    }
    if (Array.isArray(sp.streams) && sp.streams.length) {
      const rows = sp.streams.map((s) => [
        s.codec_type || "",
        s.codec_name || "",
        s.width && s.height ? `${s.width}×${s.height}` : (s.sample_rate ? `${s.sample_rate} Hz` : "—"),
        s.duration != null ? `${s.duration}s` : "—",
        s.bit_rate ? `${s.bit_rate} bps` : "—"
      ]);
      root.append(buildPreviewTable(["流类型", "编码", "规格", "时长", "码率"], rows, terms));
    }
  } else if (kind === "archive") {
    const entries = Array.isArray(sp.entries) ? sp.entries : [];
    root.append(element("p", "workspace-status", `压缩包安全目录树 · 共 ${sp.total_entries ?? entries.length} 项（仅列举元数据，不解压执行）`));
    const tree = element("div", "archive-tree");
    const entryNodes = [];
    for (const entry of entries) {
      const itemPath = String(entry?.path || entry?.name || entry || "");
      const depth = Math.max(0, itemPath.split("/").filter(Boolean).length - 1);
      const row = element("div", "archive-entry");
      const nameNode = element("span");
      appendHighlightedText(nameNode, `${"  ".repeat(depth)}${itemPath}`, terms);
      const sizeText = entry?.size != null ? `${formatBytes(entry.size)}${entry.compressed_size != null ? ` (压缩 ${formatBytes(entry.compressed_size)})` : ""}` : "";
      row.append(nameNode, element("span", "workspace-status tabular-num", sizeText));
      entryNodes.push(row);
    }
    appendBatch(tree, entryNodes);
    root.append(tree);
  } else if (kind === "hex") {
    const stats = element("div", "pill-row");
    if (sp.entropy != null) {
      const entPill = element("span", "pill entropy-pill");
      entPill.append(element("span", "tabular-num", `信息熵：${sp.entropy}`));
      if (typeof document.createElementNS === "function") {
        const entVal = Math.max(0, Math.min(8, Number(sp.entropy) || 0));
        const level = entVal >= 7 ? "high" : entVal >= 4.5 ? "mid" : "low";
        const meter = element("span", "entropy-meter");
        meter.setAttribute("aria-hidden", "true");
        const svg = svgEl("svg", { viewBox: "0 0 100 3", width: 48, height: 3, preserveAspectRatio: "none" });
        svg.append(svgEl("rect", { class: `entropy-meter-fill ${level}`, x: 0, y: 0, width: Math.max(4, Math.round(entVal / 8 * 100)), height: 3, rx: 1.5 }));
        meter.append(svg);
        entPill.append(meter);
      }
      stats.append(entPill);
    }
    if (sp.printable_ratio != null) stats.append(element("span", "pill tabular-num", `可打印比例：${Math.round(sp.printable_ratio * 100)}%`));
    if (sp.file_size != null) stats.append(element("span", "pill tabular-num", `总大小：${formatBytes(sp.file_size)}`));
    if (stats.children.length) root.append(stats);
    const hexRows = (sp.rows || sp.lines || []).map((r) => Array.isArray(r) ? r : [r.offset || "", r.hex || "", r.ascii || ""]);
    if (hexRows.length) {
      root.append(buildPreviewTable(["偏移 (Offset)", "十六进制 (Hex)", "ASCII"], hexRows, terms, "preview-table hex-table"));
    } else if (sp.hex_dump) {
      const pre = element("pre", "original-preview-text mono");
      appendHighlightedText(pre, sp.hex_dump, terms);
      root.append(pre);
    }
  } else {
    const pre = element("pre", "original-preview-text");
    appendHighlightedText(pre, sp.text || sp.excerpt || data?.extracted_text || "无可展示的预览正文。", terms);
    root.append(pre);
  }

  container.append(root);
  return dispose;
}
function formatClauseValue(val) {
  if (val == null) return "（空）";
  if (typeof val === "string" || typeof val === "number" || typeof val === "boolean") return String(val);
  if (Array.isArray(val)) return val.map((item) => typeof item === "object" ? (item.code || item.label || JSON.stringify(item)) : String(item)).join("、") || "（空）";
  if (typeof val === "object") {
    if ("primary" in val || "candidates" in val) {
      if (val.primary) {
        const label = val.primary_label_zh && val.primary_label_zh !== val.primary ? `${val.primary_label_zh} (${val.primary})` : String(val.primary);
        const extras = Array.isArray(val.candidates) ? val.candidates.filter((c) => c && c.code && c.code !== val.primary).slice(0, 2) : [];
        return extras.length ? `${label}；其他候选：${extras.map((c) => `${c.label_zh || c.code} (${c.code})`).join("、")}` : label;
      }
      if (val.schema_source === "pending_induction") return "待运行 3 轮程序筛选生成新 Schema";
      if (Array.isArray(val.candidates) && val.candidates.length) {
        return `未归类（候选：${val.candidates.slice(0, 3).map((c) => `${c.label_zh || c.code} (${c.code})`).join("、")}）`;
      }
      return "未归类（无匹配候选）";
    }
    if (val.code) return `${topicLabel(val.code)} (${val.code})`;
    if (val.label) return String(val.label);
    return JSON.stringify(val);
  }
  return String(val);
}
const classificationStatusMeta = {
  classified: { text: "已归类", cls: "status-classified" },
  pending_induction: { text: "未归类 · 待 3 轮筛选", cls: "status-pending" },
  pending_review: { text: "未归类 · 证据不足", cls: "status-unclassified" },
  conflicting: { text: "未归类 · 存在冲突", cls: "status-conflicting" },
  unclassifiable: { text: "已标记无法归类", cls: "status-unsupported" },
  unsupported: { text: "无可读正文 / 不支持", cls: "status-unsupported" },
  pending: { text: "等待分析", cls: "status-pending" }
};
const decisionSourceLabels = {
  machine_induced: "程序 3 轮筛选自动归类",
  human_approved: "人工审核确认",
  human_overridden: "人工改判指定 Schema",
  human_unclassifiable: "人工标记无法归类",
  pending: "尚未完成归类"
};
function buildClassificationSummaryFromClauses(clauses = [], hasAnalysis = true) {
  const byKey = new Map((clauses || []).map((c) => [c.clause_key, c]));
  const result = {};
  for (const [axis, key] of [["topic", "topic.classification"], ["task", "task.classification"]]) {
    const clause = byKey.get(key);
    if (!clause) {
      result[axis] = {
        axis,
        classified: false,
        status: hasAnalysis ? "pending_induction" : "pending",
        schema_code: null,
        schema_label: null,
        schema_version: null,
        schema_source: null,
        decision_source: "pending",
        certainty: "uncertain",
        candidates: [],
        matched_terms: [],
        reviewer_note: null
      };
      continue;
    }
    const val = clause.value && typeof clause.value === "object" ? clause.value : {};
    const ev = clause.evidence && typeof clause.evidence === "object" ? clause.evidence : {};
    const ar = clause.active_review;
    let classified = false;
    let status = "pending_review";
    let schemaCode = null;
    let schemaLabel = null;
    let decisionSource = "pending";
    if (ar?.decision) {
      if (ar.decision === "unclassifiable") {
        status = "unclassifiable";
        decisionSource = "human_unclassifiable";
      } else {
        const fv = ar.decision === "overridden" ? (ar.final_value ?? clause.effective_value) : (ar.final_value ?? clause.effective_value ?? val);
        if (typeof fv === "string" && fv.trim()) {
          schemaCode = fv.trim();
          schemaLabel = schemaCode;
        } else if (fv && typeof fv === "object") {
          schemaCode = fv.primary || fv.code || null;
          schemaLabel = fv.primary_label_zh || fv.label_zh || schemaCode;
        }
        classified = Boolean(schemaCode);
        status = classified ? "classified" : "pending_review";
        decisionSource = ar.decision === "overridden" ? "human_overridden" : "human_approved";
      }
    } else if (clause.certainty === "certain" && val.primary) {
      classified = true;
      status = "classified";
      schemaCode = val.primary;
      schemaLabel = val.primary_label_zh || val.primary;
      decisionSource = "machine_induced";
    } else if (ev.reason === "awaiting_3pass_schema_induction" || val.schema_source === "pending_induction") {
      status = "pending_induction";
    } else if (clause.certainty === "unsupported") {
      status = "unsupported";
    } else if (clause.certainty === "conflicting") {
      status = "conflicting";
    }
    const terms = Array.isArray(ev.matched_terms)
      ? Array.from(new Set(ev.matched_terms.map((m) => typeof m === "object" ? m?.term : m).filter(Boolean)))
      : [];
    result[axis] = {
      axis,
      classified,
      status,
      schema_code: schemaCode,
      schema_label: schemaLabel,
      schema_version: val.schema_version || clause.rule_version || null,
      schema_source: val.schema_source || null,
      decision_source: decisionSource,
      certainty: clause.certainty || "uncertain",
      candidates: Array.isArray(val.candidates) ? val.candidates : [],
      matched_terms: terms,
      reviewer_note: ar?.reviewer_note || null
    };
  }
  return result;
}
function renderClassificationOverview(summary, { onInduceSchema = null, onOpenReview = null } = {}) {
  const section = element("section", "inspector-section classification-overview-section");
  section.append(element("h3", "", "分类归属情况（Topic & Task）"));
  const grid = element("div", "classification-overview-grid");
  let needsInduction = false;
  let needsReview = false;

  for (const [axis, title] of [["topic", "Topic 分类（主题）"], ["task", "Task 分类（任务）"]]) {
    const info = summary?.[axis] || { classified: false, status: "pending" };
    const meta = classificationStatusMeta[info.status] || { text: info.classified ? "已归类" : "未归类", cls: info.classified ? "status-classified" : "status-unclassified" };
    if (info.status === "pending_induction") needsInduction = true;
    if (["pending_review", "conflicting"].includes(info.status)) needsReview = true;

    const card = element("article", `classification-status-card ${meta.cls}`);
    const header = element("div", "clause-header");
    header.append(
      element("strong", "", title),
      element("span", `certainty-badge ${info.classified ? "certainty-certain" : info.status === "conflicting" ? "certainty-conflicting" : info.status === "unsupported" || info.status === "unclassifiable" ? "certainty-unsupported" : "certainty-uncertain"}`, meta.text)
    );
    const assignedText = info.classified && info.schema_code
      ? (info.schema_label && info.schema_label !== info.schema_code ? `${info.schema_label} (${info.schema_code})` : info.schema_code)
      : "尚未归类到任何 Schema";
    const schemaLine = element("p", "classification-schema-line");
    schemaLine.append(
      element("span", "classification-field-label", "所属 Schema："),
      element("strong", info.classified ? "classification-schema-value" : "workspace-status", assignedText)
    );
    const metaParts = [
      `归类状态：${info.classified ? "已归类" : "未归类"}`,
      decisionSourceLabels[info.decision_source] || "",
      info.schema_version ? `Schema ${info.schema_version}` : ""
    ].filter(Boolean);
    card.append(header, schemaLine, element("p", "clause-meta", metaParts.join(" · ")));

    if (!info.classified && Array.isArray(info.candidates) && info.candidates.length) {
      const candText = info.candidates.slice(0, 3).map((c) => `${c.label_zh || c.code} (${c.code})`).join("、");
      card.append(element("p", "clause-meta", `候选 Schema：${candText}`));
    }
    if (Array.isArray(info.matched_terms) && info.matched_terms.length) {
      const evRow = element("div", "pill-row");
      evRow.append(element("span", "workspace-status", "命中词："));
      for (const term of info.matched_terms.slice(0, 6)) evRow.append(element("mark", "evidence-mark", term));
      card.append(evRow);
    }
    if (info.reviewer_note) {
      card.append(element("p", "clause-meta", `审核备注：${info.reviewer_note}`));
    }
    grid.append(card);
  }

  section.append(grid);
  if ((needsInduction && typeof onInduceSchema === "function") || (needsReview && typeof onOpenReview === "function")) {
    const actionRow = element("div", "inspector-actions");
    if (needsInduction && typeof onInduceSchema === "function") {
      const btn = element("button", "button button-primary", "运行 3 轮筛选生成 Schema 并归类");
      btn.type = "button";
      btn.addEventListener("click", () => onInduceSchema(btn));
      actionRow.append(btn);
    }
    if (needsReview && typeof onOpenReview === "function") {
      const revBtn = element("button", "button button-secondary", "前往待审核队列裁决");
      revBtn.type = "button";
      revBtn.addEventListener("click", onOpenReview);
      actionRow.append(revBtn);
    }
    section.append(actionRow);
  }
  return section;
}
function renderClauseSummaryList(clauses = [], { onOpenReview = null } = {}) {
  const section = element("section", "inspector-section");
  section.append(element("h3", "", `分类条款 (${clauses.length})`));
  if (!clauses.length) {
    section.append(element("p", "workspace-status", "尚未生成条款记录。"));
    return section;
  }
  let pendingCount = 0;
  for (const clause of clauses) {
    const card = element("div", "clause-card");
    const header = element("div", "clause-header");
    const certainty = clause.certainty || "uncertain";
    if (card.dataset) card.dataset.certainty = certainty;
    const effStatus = clause.effective_status || certainty;
    if (["uncertain", "conflicting", "unsupported"].includes(certainty) && !clause.active_review) pendingCount++;
    header.append(
      element("strong", "mono", clause.clause_key),
      element("span", `certainty-badge certainty-${certainty}`, certaintyLabels[certainty] || certainty)
    );
    const valNode = element("p", "clause-value", `生效值：${formatClauseValue(clause.effective_value !== void 0 ? clause.effective_value : clause.value)}`);
    const metaText = [
      clause.rule_id ? `规则 ${clause.rule_id}` : "",
      clause.rule_version ? `v${clause.rule_version}` : "",
      clause.active_review ? `人工裁决：${clause.active_review.decision}` : `状态：${effStatus}`
    ].filter(Boolean).join(" · ");
    card.append(header, valNode, element("p", "clause-meta", metaText));
    section.append(card);
  }
  if (pendingCount > 0 && typeof onOpenReview === "function") {
    const btn = element("button", "button button-secondary", `前往待审核队列处理 (${pendingCount} 项待裁决)`);
    btn.type = "button";
    btn.addEventListener("click", onOpenReview);
    section.append(btn);
  }
  return section;
}
function originalPreview(path, file, isCurrent) {
  const button = element("button", "button button-primary", "预览原件");
  button.id = "toggle-original-preview";
  button.type = "button";
  button.setAttribute("aria-controls", "original-preview");
  button.setAttribute("aria-expanded", "false");
  const panel = element("section", "original-preview");
  panel.id = "original-preview";
  panel.hidden = true;
  panel.setAttribute("aria-label", "原件预览");
  const status = element("p", "preview-status");
  status.setAttribute("role", "status");
  const content = element("div", "preview-content");
  panel.append(status, content);

  let controller = null;
  let objectUrl = null;
  let disposeRich = null;
  function release() {
    controller?.abort();
    controller = null;
    disposeRich?.();
    disposeRich = null;
    content.replaceChildren();
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    objectUrl = null;
  }
  function showError(error) {
    release();
    status.textContent = previewErrorMessages[error.status] || `预览失败：${error.message}`;
    if (error.status !== 413 && error.status !== 415) {
      const retryButton = element("button", "text-button preview-retry", "重试预览");
      retryButton.type = "button";
      retryButton.addEventListener("click", () => {
        button.focus();
        load();
      });
      content.append(retryButton);
    }
  }
  async function loadLegacy(pending, stillOpen) {
    const signal = AbortSignal.any([pending.signal, AbortSignal.timeout(30000)]);
    const response = await request(`${path}/preview`, { signal, redirect: "error" });
    const kind = response.headers.get("X-Preview-Kind");
    const mime = response.headers.get("X-Preview-Mime");
    const truncated = response.headers.get("X-Preview-Truncated") === "1";
    if (!((kind === "image" && previewImageTypes.has(mime)) || (kind === "pdf" && mime === "application/pdf") || (kind === "text" && mime === "text/plain"))) {
      throw new Error("服务器未返回可预览的文件内容。");
    }
    if (!stillOpen()) return;
    if (kind === "pdf" && navigator.pdfViewerEnabled === false) {
      await response.body?.cancel();
      if (stillOpen()) status.textContent = "此浏览器无法在页面中显示 PDF，可以下载原件。";
      return;
    }
    const bytes = await response.arrayBuffer();
    if (!stillOpen()) return;
    status.textContent = truncated ? `仅展示原件开头的 ${formatBytes(bytes.byteLength)} 数据。` : "";
    if (kind === "text") {
      const encoding = response.headers.get("X-Preview-Encoding") || "utf-8";
      const text = new TextDecoder(encoding).decode(bytes, { stream: truncated });
      const pre = element("pre", "original-preview-text", text);
      pre.tabIndex = 0;
      pre.setAttribute("aria-label", "原件文本");
      content.append(pre);
      return;
    }
    objectUrl = URL.createObjectURL(new Blob([bytes], { type: mime }));
    if (kind === "image") {
      const image = element("img", "original-preview-image");
      image.alt = `原件预览：${file.original_name}`;
      image.addEventListener("error", () => {
        if (stillOpen()) showError(new Error("无法显示图片，可以下载原件。"));
      });
      image.src = objectUrl;
      content.append(image);
    } else {
      const frame = element("iframe", "original-preview-pdf");
      frame.title = `PDF 原件预览：${file.original_name}`;
      frame.src = objectUrl;
      content.append(frame, element("p", "preview-status", "如果页面内未显示 PDF，可下载原件。"));
    }
  }
  async function load() {
    release();
    const pending = new AbortController();
    controller = pending;
    status.textContent = "正在读取原件预览…";
    const stillOpen = () => isCurrent() && controller === pending && !panel.hidden;
    try {
      if (isWorkbenchEnabled()) {
        try {
          const signal = AbortSignal.any([pending.signal, AbortSignal.timeout(30000)]);
          const rich = await api(`${path}/rich-preview`, { signal });
          if (!stillOpen()) return;
          status.textContent = "";
          disposeRich = renderRichPreview(content, rich, {
            fileId: file.id,
            fileName: file.original_name,
            isCurrent: stillOpen,
            onOpenMemories: (fid, fname) => {
              $("detail-dialog").close();
              openMemoriesForFile(fid, fname);
            }
          });
          return;
        } catch (richError) {
          if (!stillOpen()) return;
          if (richError.status !== 404 && richError.status !== 501) throw richError;
        }
      }
      await loadLegacy(pending, stillOpen);
    } catch (error) {
      if (stillOpen()) showError(error);
    }
  }
  function close() {
    panel.hidden = true;
    button.textContent = "预览原件";
    button.setAttribute("aria-expanded", "false");
    release();
  }
  button.addEventListener("click", () => {
    if (!panel.hidden) {
      close();
      return;
    }
    panel.hidden = false;
    button.textContent = "收起原件预览";
    button.setAttribute("aria-expanded", "true");
    return load();
  });
  return { button, panel, close };
}
function renderFileAnalysis(container, file, reading) {
  container.replaceChildren();
  const analysis = reading.analysis;
  if (analysis) {
    container.append(topicResult(analysis.classification));
    const candidate = analysis.schema?.candidates?.[0];
    if (candidate?.json_schema) {
      const section = element("section", "inspector-section");
      section.append(element("h3", "", "结构"), schemaTree(candidate.json_schema));
      container.append(section);
    }
    if (analysis.evidence) container.append(element("p", "coverage-note", evidenceText(analysis.evidence)));
    if (analysis.extraction_status === "unsupported") container.append(element("p", "metadata-notice", "仅识别元数据，正文尚未提取。"));
    const rules = element("details", "schema-details");
    rules.append(element("summary", "", "筛选标准与证据"), criteriaView(analysis.selection_criteria || candidate?.selection_criteria));
    container.append(rules);
  } else {
    const failed = reading.job?.state === "failed";
    container.append(element("p", "detail-notice", failed ? "正文分析失败，可重新分析。" : "正文分析尚未完成。"));
  }
  const advanced = element("details", "advanced-data");
  advanced.append(element("summary", "", "高级：元数据与原始 JSON"), element("pre", "schema-json", JSON.stringify({ file, analysis: analysis || null }, null, 2)));
  container.append(advanced);
}
function openDetailDialogWithMorph(trigger, fallbackTitle, loadingNode) {
  const dialog = $("detail-dialog");
  const titleEl = $("detail-title");
  const bodyEl = $("detail-body");
  const row = trigger && typeof trigger.closest === "function" ? trigger.closest("tr") : null;
  const sourceEl = row && typeof row.querySelector === "function" ? row.querySelector(".filename-text") : null;
  const knownName = sourceEl?.textContent?.trim() || fallbackTitle;
  const canMorph = Boolean(
    motionOK() &&
    typeof document.startViewTransition === "function" &&
    document.visibilityState !== "hidden" &&
    !dialog.open &&
    sourceEl
  );
  if (!canMorph) {
    titleEl.textContent = fallbackTitle;
    bodyEl.replaceChildren(loadingNode);
    if (!dialog.open) dialog.showModal();
    return null;
  }
  sourceEl.classList.add("vt-source");
  if (typeof document !== "undefined" && document.documentElement?.dataset) {
    delete document.documentElement.dataset.vtDir;
  }
  const transition = runViewTransition(() => {
    sourceEl.classList.remove("vt-source");
    titleEl.textContent = knownName;
    titleEl.classList.add("vt-target");
    bodyEl.replaceChildren(loadingNode);
    if (!dialog.open) dialog.showModal();
  });
  if (transition) {
    transition.finished?.finally?.(() => {
      sourceEl.classList.remove("vt-source");
      titleEl.classList.remove("vt-target");
    });
    return transition.updateCallbackDone?.catch?.(() => {}) || null;
  }
  sourceEl.classList.remove("vt-source");
  titleEl.classList.remove("vt-target");
  return null;
}
async function showDetails(id, trigger = document.activeElement) {
  state.disposeDetailPreview?.();
  state.disposeDetailPreview = null;
  const token = ++state.detailToken;
  const signal = nextAbortSignal("detail");
  state.selectedFileId = id;
  syncSelectedFileRows();
  state.detailReturnFocus = trigger;
  const morphReady = openDetailDialogWithMorph(trigger, "文件详情", isRealDom() ? buildSkeletonCard(5) : element("p", "dialog-message", "正在读取…"));
  if (morphReady) await morphReady;
  const isCurrent = () => token === state.detailToken && $("detail-dialog").open;
  const path = `/files/${encodeURIComponent(id)}`;
  try {
    const file = await api(isWorkbenchEnabled() ? `${path}?include_workbench=true` : path, signal ? { signal } : void 0);
    if (!isCurrent()) return;
    $("detail-title").textContent = file.original_name;
    const target = $("detail-body");
    target.replaceChildren();
    const summary = element("dl", "detail-metadata");
    const primary = [["格式", file.detected_type.toUpperCase()], ["大小", formatBytes(file.file_size)], ["来源文件名", file.source_filename || file.original_name], ["映射原名", file.mapped_name || "无映射"]];
    for (const [label, value] of primary) {
      const row = element("div");
      row.append(element("dt", "", label), element("dd", "", value));
      summary.append(row);
    }
    const actions = element("div", "detail-actions");
    const feedback = element("p", "detail-notice");
    feedback.setAttribute("role", "status");
    const preview = (state.limits?.original_preview || isWorkbenchEnabled()) ? originalPreview(path, file, isCurrent) : null;
    if (preview) {
      actions.append(preview.button);
      state.disposeDetailPreview = preview.close;
    }
    if (file.workbench_summary?.memory_item_count > 0) {
      const jumpMem = element("button", "button button-secondary", `查看拆解记忆条目 (${file.workbench_summary.memory_item_count})`);
      jumpMem.type = "button";
      jumpMem.addEventListener("click", () => {
        $("detail-dialog").close();
        openMemoriesForFile(file.id, file.original_name);
      });
      actions.append(jumpMem);
    }
    const downloads = element("div", "detail-downloads");
    for (const [label, suffix, fallback] of [["下载原件", "/download", file.original_name], ["按格式下载", "/download?name=detected", file.original_name], ["下载 Schema", "/schemas?download=1", `${id}.schema.json`]]) {
      downloads.append(downloadLink(label, path + suffix, fallback, feedback));
    }
    actions.append(downloads);
    const classificationPanel = element("div");
    const clausesPanel = element("div");
    const analysisPanel = element("div");
    analysisPanel.setAttribute("aria-live", "polite");
    const refresh = element("button", "text-button", "刷新分析");
    refresh.type = "button";
    const reprocess = element("button", "text-button", "重新分析");
    reprocess.type = "button";
    const loadAnalysis = async (runAgain = false) => {
      refresh.disabled = true;
      reprocess.disabled = true;
      analysisPanel.replaceChildren(isRealDom() ? buildSkeletonCard(3) : element("p", "detail-notice", runAgain ? "正在重新分析…" : "正在读取分析…"));
      let hasAnalysis = false;
      try {
        const reading = runAgain ? await api(`${path}/reprocess`, { method: "POST" }) : await api(`${path}/analysis`, signal ? { signal } : void 0);
        hasAnalysis = Boolean(reading?.analysis);
        if (isCurrent()) renderFileAnalysis(analysisPanel, file, reading);
      } catch (error) {
        if (isAbortError(error)) return;
        if (isCurrent()) analysisPanel.replaceChildren(element("p", "detail-notice", `分析读取失败：${error.message}`));
      } finally {
        refresh.disabled = false;
        reprocess.disabled = false;
      }
      if (isWorkbenchEnabled() && isCurrent()) {
        try {
          const clauseData = await api(`${path}/clauses`, signal ? { signal } : void 0);
          if (isCurrent()) {
            const list = clauseData.clauses || [...(clauseData.universal || []), ...(clauseData.type_specific || [])];
            const clsSummary = clauseData.classification_summary || buildClassificationSummaryFromClauses(list, hasAnalysis);
            const openReview = () => {
              $("detail-dialog").close();
              switchWorkspace("review");
            };
            classificationPanel.replaceChildren(renderClassificationOverview(clsSummary, {
              onOpenReview: openReview,
              onInduceSchema: async (btn) => {
                btn.disabled = true;
                btn.textContent = "正在执行 3 轮筛选…";
                try {
                  await triggerSchemaInduction(null);
                  if (isCurrent()) await loadAnalysis(false);
                } finally {
                  btn.disabled = false;
                }
              }
            }));
            clausesPanel.replaceChildren(renderClauseSummaryList(list, { onOpenReview: openReview }));
          }
        } catch (error) {
          if (isAbortError(error)) return;
          if (isCurrent()) {
            classificationPanel.replaceChildren(renderClassificationOverview(buildClassificationSummaryFromClauses([], hasAnalysis)));
          }
        }
      }
    };
    refresh.addEventListener("click", () => loadAnalysis());
    reprocess.addEventListener("click", () => loadAnalysis(true));
    actions.append(refresh);
    if (state.limits?.reprocess) actions.append(reprocess);
    target.append(summary, actions, feedback);
    if (preview) target.append(preview.panel);
    if (isWorkbenchEnabled()) target.append(classificationPanel, clausesPanel);
    target.append(analysisPanel);
    await loadAnalysis();
  } catch (error) {
    if (isAbortError(error)) return;
    if (token === state.detailToken && $("detail-dialog").open) $("detail-body").replaceChildren(element("p", "dialog-message", error.message));
  }
}
const workspaceModes = ["files", "memories", "review", "export", "structure", "taxonomy"];
const legacyWorkspaceModes = ["files", "structure", "taxonomy"];
const workspacePreferenceKey = "dat-lab-workspace-v1";
function visibleWorkspaceModes() {
  return isWorkbenchEnabled() ? workspaceModes : legacyWorkspaceModes;
}
function updateFlowState() {
  const wb = isWorkbenchEnabled();
  const { files, memories, pending } = state.flow;
  const filesCountEl = $("tab-count-files");
  const memoriesCountEl = $("tab-count-memories");
  const exportCountEl = $("tab-count-export");
  if (filesCountEl) animateCount(filesCountEl, files != null ? files : "—");
  if (memoriesCountEl) animateCount(memoriesCountEl, memories != null ? memories : "—");
  if (exportCountEl) {
    exportCountEl.textContent = wb
      ? (pending === 0 && files > 0 ? "就绪" : pending > 0 ? "待审" : "—")
      : "—";
  }
  const tabFiles = $("tab-files");
  const tabMemories = $("tab-memories");
  const tabReview = $("tab-review");
  const tabExport = $("tab-export");
  if (tabFiles?.dataset) tabFiles.dataset.flow = files > 0 ? "done" : "todo";
  if (tabMemories?.dataset) {
    tabMemories.dataset.flow = (memories > 0 || (files > 0 && memories === 0)) ? "done" : "todo";
  }
  if (tabReview?.dataset) {
    tabReview.dataset.flow = pending > 0 ? "attention" : (pending === 0 && files > 0) ? "done" : "todo";
  }
  if (tabExport?.dataset) {
    tabExport.dataset.flow = (pending === 0 && files > 0) ? "ready" : "todo";
  }
  let nextStep = null;
  if (state.limits?.authentication_required && !state.apiToken) {
    nextStep = { kind: "auth", plainText: "输入访问令牌后即可查看与上传", actionLabel: "输入访问令牌" };
  } else if (files === 0) {
    nextStep = { kind: "upload", plainText: "还没有文件。拖入任意位置或选择文件开始收录", actionLabel: "上传文件" };
  } else if (wb && pending > 0) {
    if (state.workspace !== "review") {
      nextStep = { kind: "review", plainText: `${pending} 条条款等待人工裁决`, actionLabel: "开始审核", pending };
    }
  } else if (wb && pending === 0 && files > 0) {
    if (state.workspace !== "export") {
      nextStep = { kind: "export", plainText: "全部条款已裁决，可以生成定稿", actionLabel: "前往导出" };
    }
  }
  state.nextStep = nextStep;
  const strip = $("next-step");
  const stripText = $("next-step-text");
  const stripAction = $("next-step-action");
  if (!strip) return;
  if (!nextStep) {
    strip.classList.add("hidden");
    if (strip.dataset) strip.dataset.kind = "";
    return;
  }
  strip.classList.remove("hidden");
  if (strip.dataset) strip.dataset.kind = nextStep.kind;
  if (stripText) {
    if (nextStep.kind === "review") {
      stripText.replaceChildren(
        element("strong", "tabular-num", String(nextStep.pending)),
        textNode(" 条条款等待人工裁决")
      );
    } else {
      stripText.textContent = nextStep.plainText;
    }
  }
  if (stripAction) stripAction.textContent = nextStep.actionLabel;
}
async function refreshFlowCounts() {
  if (!isWorkbenchEnabled()) return;
  try {
    const data = await api("/memories?limit=1&offset=0");
    if (data && data.total != null) {
      state.flow.memories = Number(data.total) || 0;
      updateFlowState();
    }
  } catch {
  }
}
function applyWorkbenchCapabilities() {
  const enabled = isWorkbenchEnabled();
  for (const id of ["tab-memories", "tab-review", "tab-export", "rule-overrides-section", "induce-schema-button"]) {
    $(id)?.classList.toggle("hidden", !enabled);
  }
  updateFlowState();
}
function rememberedWorkspace() {
  try {
    const mode = localStorage.getItem(workspacePreferenceKey);
    return workspaceModes.includes(mode) ? mode : "files";
  } catch {
    return "files";
  }
}
async function switchWorkspace(mode, { load = true, focus = false } = {}) {
  if (!workspaceModes.includes(mode)) mode = "files";
  const previousWorkspace = state.workspace;
  if (previousWorkspace === "review" && mode !== "review") {
    state.disposeReviewPreview?.();
    state.disposeReviewPreview = null;
  }
  state.workspace = mode;
  const applyDom = () => {
    for (const value of workspaceModes) {
      const selected = value === mode, tab = $(`tab-${value}`), panel = $(`workspace-${value}`);
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
      tab.classList.toggle("is-active-tab", selected);
      panel.hidden = !selected;
    }
  };
  if (state.initialized && previousWorkspace !== mode) {
    const visible = visibleWorkspaceModes();
    const oldIdx = visible.indexOf(previousWorkspace);
    const newIdx = visible.indexOf(mode);
    if (typeof document !== "undefined" && document.documentElement?.dataset) {
      document.documentElement.dataset.vtDir = newIdx >= oldIdx ? "forward" : "back";
    }
    const transition = runViewTransition(applyDom);
    if (transition) {
      transition.finished?.finally?.(() => {
        if (typeof document !== "undefined" && document.documentElement?.dataset) {
          delete document.documentElement.dataset.vtDir;
        }
      });
    } else if (typeof document !== "undefined" && document.documentElement?.dataset) {
      delete document.documentElement.dataset.vtDir;
    }
  } else {
    applyDom();
  }
  updateFlowState();
  try {
    localStorage.setItem(workspacePreferenceKey, mode);
  } catch {
  }
  if (focus) $(`tab-${mode}`).focus();
  if (!load) return;
  if (mode === "structure") await loadSchemaGroups();
  if (mode === "taxonomy") {
    const tasks = [loadTaxonomy(), loadTaxonomyFiles()];
    if (isWorkbenchEnabled()) tasks.push(loadRuleOverrides());
    await Promise.all(tasks);
  }
  if (mode === "memories") await loadMemories();
  if (mode === "review") await loadReviewQueue();
  if (mode === "export") await loadExportWorkspace();
}
function wireWorkspaceTabs() {
  for (const mode of workspaceModes) {
    const tab = $(`tab-${mode}`);
    tab.addEventListener("click", () => switchWorkspace(mode));
    tab.addEventListener("keydown", (event) => {
      const visible = visibleWorkspaceModes();
      const index = visible.indexOf(mode);
      if (index === -1) return;
      let next;
      if (event.key === "ArrowRight") next = visible[(index + 1) % visible.length];
      if (event.key === "ArrowLeft") next = visible[(index + visible.length - 1) % visible.length];
      if (event.key === "Home") next = visible[0];
      if (event.key === "End") next = visible[visible.length - 1];
      if (next) {
        event.preventDefault();
        switchWorkspace(next, { focus: true });
      }
    });
  }
}
function groupKey(group) {
  return JSON.stringify([group.detected_type, group.schema_fingerprint || null]);
}
function renderSchemaGroups() {
  const query = $("schema-group-search").value.trim().toLocaleLowerCase();
  const groups = state.schemaGroups.filter((group) => `${group.detected_types?.join(" ") || group.detected_type} ${group.schema_fingerprint || ""}`.toLocaleLowerCase().includes(query));
  const nodes = [];
  for (const group of groups) {
    const button = element("button", "schema-group");
    button.type = "button";
    button.dataset.groupKey = groupKey(group);
    const selected = state.schemaGroup && groupKey(group) === groupKey(state.schemaGroup);
    button.setAttribute("aria-pressed", String(!!selected));
    button.append(element("strong", "", (group.detected_types?.join(" / ") || group.detected_type || "unknown").toUpperCase()), element("span", "tabular-num", `${group.file_count} 个`));
    button.addEventListener("click", () => selectSchemaGroup(group));
    nodes.push(button);
  }
  if (!groups.length && state.schemaGroups.length) nodes.push(element("p", "workspace-status", "没有匹配的结构分组，请更换关键词。"));
  replaceBatch($("schema-group-list"), nodes);
}
async function loadSchemaGroups() {
  const token = ++state.schemaGroupsRequest;
  const signal = nextAbortSignal("schemaGroups");
  $("schema-groups-status").textContent = "正在读取真实文件的结构分组…";
  $("refresh-schemas").disabled = true;
  try {
    const data = await api("/schemas", signal ? { signal } : void 0);
    if (token !== state.schemaGroupsRequest || state.workspace !== "structure") return;
    state.schemaGroups = Array.isArray(data.schemas) ? data.schemas : [];
    $("schema-group-count").textContent = `${state.schemaGroups.length} 组`;
    $("schema-groups-status").textContent = state.schemaGroups.length ? "选择分组查看文件。" : "暂无可用的结构分组。文件分析完成后可刷新查看。";
    const previous = state.schemaGroup;
    const selected = state.schemaGroups.find((group) => previous && groupKey(group) === groupKey(previous)) || state.schemaGroups[0];
    renderSchemaGroups();
    if (state.schemaGroups.length) markEntering("schema-group-list");
    if (selected) await selectSchemaGroup(selected);
    else {
      state.schemaGroup = null;
      state.schemaFiles = [];
      state.schemaFilesTotal = 0;
      state.schemaFileId = null;
      ++state.schemaFilesRequest;
      ++state.schemaDetailRequest;
      $("schema-file-list").replaceChildren();
      $("schema-files-more").classList.add("hidden");
      $("schema-files-count").textContent = "0";
      $("schema-files-status").textContent = "还没有可关联的文件。";
      $("schema-inspector").replaceChildren(element("p", "workspace-status", "上传文件后可查看结构与筛选依据。"));
    }
  } catch (error) {
    if (isAbortError(error)) return;
    if (token === state.schemaGroupsRequest && state.workspace === "structure") $("schema-groups-status").textContent = `加载失败：${error.message} 可点击“刷新 Schema”重试。`;
  } finally {
    if (token === state.schemaGroupsRequest) $("refresh-schemas").disabled = false;
  }
}
async function selectSchemaGroup(group) {
  if (!state.schemaGroup || groupKey(group) !== groupKey(state.schemaGroup)) state.schemaFileId = null;
  state.schemaGroup = group;
  state.schemaFiles = [];
  state.schemaFilesTotal = 0;
  ++state.schemaDetailRequest;
  for (const button of $("schema-group-list").children) button.setAttribute("aria-pressed", String(button.dataset.groupKey === groupKey(group)));
  $("schema-file-list").replaceChildren();
  $("schema-files-more").classList.add("hidden");
  $("schema-inspector").replaceChildren(isRealDom() ? buildSkeletonCard(4) : element("p", "workspace-status", "正在加载关联文件…"));
  await loadSchemaFiles();
}
async function loadSchemaFiles(append = false) {
  const group = state.schemaGroup;
  if (!group) return;
  const token = ++state.schemaFilesRequest, key = groupKey(group);
  const signal = nextAbortSignal("schemaFiles");
  $("schema-files-status").textContent = "正在筛选关联文件…";
  $("schema-files-more").disabled = true;
  try {
    const fallback = group.schema_fingerprint ? `schema=${encodeURIComponent(group.schema_fingerprint)}` : `type=${encodeURIComponent(group.detected_type)}`;
    const filter = typeof group.filter_url === "string" && group.filter_url.startsWith("/files?") ? group.filter_url : `/files?${fallback}`;
    const data = await api(`${filter}&limit=100&offset=${append ? state.schemaFiles.length : 0}`, signal ? { signal } : void 0);
    if (token !== state.schemaFilesRequest || state.workspace !== "structure" || !state.schemaGroup || groupKey(state.schemaGroup) !== key) return;
    state.schemaFiles = append ? [...state.schemaFiles, ...data.files] : data.files;
    state.schemaFilesTotal = data.total;
    $("schema-files-count").textContent = `${data.total} 个文件`;
    $("schema-files-status").textContent = `已显示 ${state.schemaFiles.length} / ${data.total} 个文件${group.schema_fingerprint ? "" : "（旧记录按格式分组）"}`;
    renderSchemaFiles();
    if (!append && state.schemaFiles.length) await inspectSchemaFile(state.schemaFiles.find((file) => file.id === state.schemaFileId) || state.schemaFiles[0]);
    if (!state.schemaFiles.length) $("schema-inspector").replaceChildren(element("p", "workspace-status", "这个分组暂时没有关联文件。请刷新分组。"));
  } catch (error) {
    if (isAbortError(error)) return;
    if (token === state.schemaFilesRequest && state.workspace === "structure") {
      $("schema-files-status").textContent = `加载失败：${error.message} 重新选择分组可重试。`;
      if (!append) $("schema-inspector").replaceChildren(element("p", "workspace-status", "无法读取这个分组的文件。"));
    }
  } finally {
    if (token === state.schemaFilesRequest) $("schema-files-more").disabled = false;
  }
}
function renderSchemaFiles() {
  const nodes = [];
  for (const file of state.schemaFiles) {
    const button = element("button", "schema-file");
    button.type = "button";
    button.dataset.fileId = file.id;
    button.setAttribute("aria-pressed", String(file.id === state.schemaFileId));
    button.append(element("span", "", file.original_name), element("small", "tabular-num", `${formatBytes(file.file_size)} · ${file.detected_type}`));
    button.addEventListener("click", () => inspectSchemaFile(file));
    nodes.push(button);
  }
  replaceBatch($("schema-file-list"), nodes);
  $("schema-files-more").classList.toggle("hidden", state.schemaFiles.length >= state.schemaFilesTotal);
}
function schemaType(schema) {
  if (typeof schema === "boolean") return schema ? "任意值" : "不允许任何值";
  if (Array.isArray(schema?.type)) return schema.type.join(" | ");
  return schema?.type || (schema?.$ref ? "引用" : Object.hasOwn(schema || {}, "const") ? "固定值" : schema?.enum ? "枚举" : "未限定");
}
function schemaTree(schema) {
  let count = 0;
  function entry(value, name, required, depth) {
    const item = element("li"), row = element("div", "field-row");
    row.append(element("span", "field-name", name), element("span", "field-type", schemaType(value)));
    if (required) row.append(element("span", "field-required", "必填"));
    if (value && Object.hasOwn(value, "const")) row.append(element("span", "field-constant", String(value.const)));
    item.append(row);
    count++;
    if (value?.description) item.append(element("p", "field-description", value.description));
    if (depth < 8 && count < 250) {
      const children = element("ul");
      for (const [key, child] of Object.entries(value?.properties || {})) {
        if (count >= 250) break;
        children.append(entry(child, key, (value.required || []).includes(key), depth + 1));
      }
      if (value?.items && !Array.isArray(value.items) && count < 250) children.append(entry(value.items, "[] 数组元素", false, depth + 1));
      if (children.children.length) item.append(children);
    }
    return item;
  }
  const tree = element("ul", "field-tree");
  tree.append(entry(schema, "根节点", false, 0));
  if (count >= 250) tree.append(element("li", "workspace-status", "字段过多，仅展开前 250 项；完整契约可下载查看。"));
  return tree;
}
function criteriaView(rules) {
  const section = element("section", "inspector-section");
  section.append(element("h4", "", "筛选标准"));
  if (!rules?.length) {
    section.append(element("p", "workspace-status", "尚无筛选标准。"));
    return section;
  }
  const names = { "format-v1": "格式识别", "coverage-v1": "样本覆盖", "tabular-columns-v1": "表格结构" };
  for (const rule of rules) {
    const item = element("div", "criterion"), title = element("div", "criterion-heading");
    const result = { pass: "符合", fail: "不符合", unknown: "待确认" }[rule.result] || "未记录";
    title.append(element("strong", "", names[rule.rule_id] || rule.rule_id || "规则"), element("span", `rule-result ${rule.result || ""}`, result));
    item.append(title);
    const technical = element("details", "advanced-data");
    technical.append(element("summary", "", "判断依据"), element("pre", "schema-json", JSON.stringify(rule, null, 2)));
    item.append(technical);
    section.append(item);
  }
  return section;
}
function evidenceText(evidence) {
  if (!evidence) return "未提供证据覆盖范围。";
  const coverage = evidence.coverage === "whole_file" ? "字节样本覆盖全文件" : evidence.coverage === "prefix_only" ? "仅文件前缀" : "覆盖范围未声明";
  return `${coverage} · 字节 ${evidence.byte_start ?? 0}–${evidence.byte_end ?? "?"} / ${evidence.file_bytes ?? "?"}；字节覆盖不等于正文提取。`;
}
async function inspectSchemaFile(file) {
  const token = ++state.schemaDetailRequest;
  const signal = nextAbortSignal("schemaDetail");
  state.schemaFileId = file.id;
  for (const button of $("schema-file-list").children) button.setAttribute("aria-pressed", String(button.dataset.fileId === file.id));
  $("schema-inspector").replaceChildren(isRealDom() ? buildSkeletonCard(5) : element("p", "workspace-status", "正在读取该文件的 Schema 与证据…"));
  try {
    const data = await api(`/files/${encodeURIComponent(file.id)}/schemas`, signal ? { signal } : void 0);
    if (token !== state.schemaDetailRequest || state.workspace !== "structure") return;
    const section = $("schema-inspector");
    section.replaceChildren();
    const heading = element("div", "panel-heading");
    heading.append(element("h3", "", file.original_name), badge(file));
    section.append(heading);
    const status = element("p", "workspace-status", `提取状态：${data.extraction_status || "未记录"} · 审核：${data.review?.status || "未记录"}`);
    section.append(status);
    if (data.evidence) section.append(element("p", "coverage-note", evidenceText(data.evidence)));
    const candidate = data.schema?.candidates?.[0];
    if (candidate?.json_schema) {
      const metadataOnly = /metadata|元数据/i.test(`${candidate.purpose || ""} ${candidate.json_schema?.description || ""}`);
      section.append(element("p", metadataOnly ? "metadata-notice" : "schema-purpose", metadataOnly ? "仅元数据，正文尚未提取。" : "根据已读取的字段生成，待复核。"));
      const fields = element("section", "inspector-section");
      fields.append(element("h4", "", "字段与类型"), schemaTree(candidate.json_schema));
      section.append(fields);
    } else section.append(element("p", "workspace-status", "当前文件没有可显示的结构 Schema。"));
    section.append(criteriaView(data.selection_criteria || candidate?.selection_criteria));
    const actions = element("div", "inspector-actions");
    const feedback = element("p", "detail-notice");
    feedback.setAttribute("role", "status");
    const path = `/files/${encodeURIComponent(file.id)}`;
    actions.append(downloadLink("下载 Schema 与依据", `${path}/schemas?download=1`, `${file.id}.schema.json`, feedback));
    actions.append(downloadLink("下载原件", `${path}/download`, file.original_name, feedback));
    const button = element("button", "text-button", "查看完整文件详情");
    button.type = "button";
    button.addEventListener("click", () => showDetails(file.id, button));
    actions.append(button);
    const advanced = element("details", "advanced-data");
    advanced.append(element("summary", "", "高级：原始 Schema 与证据 JSON"), element("pre", "schema-json", JSON.stringify(data, null, 2)));
    section.append(actions, feedback, advanced);
  } catch (error) {
    if (isAbortError(error)) return;
    if (token === state.schemaDetailRequest && state.workspace === "structure") $("schema-inspector").replaceChildren(element("p", "workspace-status", `读取失败：${error.message} 请再次选择此文件。`));
  }
}
function ruleText(value) {
  return typeof value === "string" ? value : value == null ? "未提供" : JSON.stringify(value);
}
function renderInducedPassesSummary() {
  const panel = $("induced-schema-passes");
  if (!panel) return;
  if (!isWorkbenchEnabled()) {
    panel.classList.add("hidden");
    return;
  }
  const topic = state.inducedSchemas?.topic;
  const task = state.inducedSchemas?.task;
  panel.classList.remove("hidden");
  panel.replaceChildren();
  if (!topic && !task) {
    panel.append(element("p", "workspace-status", "尚未执行 3 轮程序筛选。上传并分析文件后，系统会自动或在点击“运行 3 轮筛选生成新 Schema”后，基于语料自动归纳新的 Topic 与 Task Schema。"));
    return;
  }
  const grid = element("div", "induced-passes-grid");
  for (const [axisLabel, doc] of [["Topic Schema（主题）", topic], ["Task Schema（任务）", task]]) {
    const box = element("div", "pass-axis-box");
    const head = element("div", "clause-header");
    head.append(
      element("strong", "", axisLabel),
      element("span", "count-badge", doc ? `${(doc.categories || []).length} 个新 Schema` : "未生成")
    );
    box.append(head);
    if (!doc) {
      box.append(element("p", "workspace-status", "尚未生成"));
    } else {
      const steps = element("ol", "pass-steps-list");
      for (const p of doc.passes || []) {
        let desc = p.name || `第 ${p.pass} 轮`;
        if (p.pass === 1) {
          desc += `：扫描 ${p.documents_scanned ?? 0} 份（可读 ${p.readable_documents ?? 0} 份），提取 ${p.raw_candidate_terms ?? 0} 词 → 筛留 ${p.filtered_terms ?? 0} 词`;
        } else if (p.pass === 2) {
          desc += `：初始 ${p.initial_clusters ?? 0} 簇 → 合并 ${p.merged_clusters ?? 0} 簇 → 形成 ${p.final_schema_count ?? 0} 个新 Schema`;
        } else if (p.pass === 3) {
          desc += `：回扫 ${p.targets_scored ?? 0} 份（已归类 ${p.certain_count ?? 0} · 冲突 ${p.conflicting_count ?? 0} · 待审 ${p.uncertain_count ?? 0} · 无正文 ${p.unsupported_count ?? 0}）`;
        }
        steps.append(element("li", "", desc));
      }
      box.append(steps, element("p", "clause-meta", `版本：${doc.schema_version || "—"}`));
    }
    grid.append(box);
  }
  panel.append(grid);
}
async function loadInducedSchemas() {
  if (!isWorkbenchEnabled()) return state.inducedSchemas;
  try {
    const data = await api("/schemas/classification");
    state.inducedSchemas = {
      topic: data?.topic || null,
      task: data?.task || null
    };
    populateOverrideCodes();
    renderInducedPassesSummary();
  } catch {
  }
  return state.inducedSchemas;
}
async function triggerSchemaInduction(feedbackId = "taxonomy-induce-feedback") {
  const buttons = [$("induce-schema-button"), $("review-induce-schema")].filter(Boolean);
  for (const btn of buttons) btn.disabled = true;
  if (feedbackId) notice(feedbackId, "正在对全部文件执行 3 轮程序筛选并生成新的 Topic / Task Schema…");
  try {
    const res = await api("/schemas/classification/induce", { method: "POST" });
    state.inducedSchemas = {
      topic: res?.topic || null,
      task: res?.task || null
    };
    const topicCount = state.inducedSchemas.topic?.categories?.length ?? 0;
    const taskCount = state.inducedSchemas.task?.categories?.length ?? 0;
    populateOverrideCodes();
    renderInducedPassesSummary();
    if (state.workspace === "taxonomy") renderTaxonomy();
    if (state.workspace === "review") await loadReviewQueue();
    refreshReviewBadge();
    if (feedbackId) {
      notice(feedbackId, `3 轮程序筛选完成：已处理 ${res?.files_processed ?? 0} 个文件、${res?.memory_items_processed ?? 0} 条记忆，形成 ${topicCount} 个 Topic Schema 与 ${taskCount} 个 Task Schema。`);
    }
    return res;
  } catch (error) {
    if (feedbackId) notice(feedbackId, `3 轮筛选执行失败：${error.message}`, true);
    throw error;
  } finally {
    for (const btn of buttons) btn.disabled = false;
  }
}
function getIndexedTaxonomyEntries() {
  const workbench = isWorkbenchEnabled();
  const cache = state.taxonomySearchCache;
  if (workbench) {
    const topicRef = state.inducedSchemas?.topic || null;
    const taskRef = state.inducedSchemas?.task || null;
    if (cache && cache.workbench === true && cache.topicRef === topicRef && cache.taskRef === taskRef) {
      return cache.entries;
    }
    const topicCats = topicRef?.categories || [];
    const taskCats = taskRef?.categories || [];
    const entries = [
      ...topicCats.map((cat) => ({
        kind: "topics",
        code: cat.code,
        rule: cat,
        key: `topics:${cat.code}`,
        searchText: `${cat.code} ${JSON.stringify(cat)}`.toLocaleLowerCase()
      })),
      ...taskCats.map((cat) => ({
        kind: "tasks",
        code: cat.code,
        rule: cat,
        key: `tasks:${cat.code}`,
        searchText: `${cat.code} ${JSON.stringify(cat)}`.toLocaleLowerCase()
      }))
    ];
    state.taxonomySearchCache = { workbench: true, topicRef, taskRef, taxonomyRef: null, entries };
    return entries;
  }
  const taxonomyRef = state.taxonomy;
  if (!taxonomyRef) return null;
  if (cache && cache.workbench === false && cache.taxonomyRef === taxonomyRef) {
    return cache.entries;
  }
  const entries = ["topics", "tasks"].flatMap((kind) => Object.entries(taxonomyRef[kind] || {}).map(([code, rule]) => ({
    kind,
    code,
    rule,
    key: `${kind}:${code}`,
    searchText: `${code} ${JSON.stringify(rule)}`.toLocaleLowerCase()
  })));
  state.taxonomySearchCache = { workbench: false, topicRef: null, taskRef: null, taxonomyRef, entries };
  return entries;
}
function renderTaxonomy() {
  const query = $("taxonomy-search").value.trim().toLocaleLowerCase(), axis = $("taxonomy-axis").value;
  const entries = getIndexedTaxonomyEntries();
  if (isWorkbenchEnabled()) renderInducedPassesSummary();
  if (!entries) return;
  const visible = entries.filter(({ kind, searchText }) => (axis === "all" || axis === kind) && (!query || searchText.includes(query)));
  if (!visible.some((entry) => entry.key === state.selectedRule)) state.selectedRule = visible[0]?.key || null;
  const nodes = [];
  for (const { kind, code, rule, key } of visible) {
    const button = element("button", "taxonomy-rule");
    button.type = "button";
    button.dataset.ruleKey = key;
    button.setAttribute("aria-pressed", String(key === state.selectedRule));
    const countSuffix = rule.assigned_count != null ? ` · ${rule.assigned_count} 项` : "";
    button.append(element("span", "", rule.label_zh || code), element("span", "tabular-num", `${kind === "topics" ? "主题" : "任务"}${countSuffix}`));
    button.addEventListener("click", () => {
      state.selectedRule = key;
      for (const item of $("taxonomy-cards").children) item.setAttribute("aria-pressed", String(item.dataset.ruleKey === key));
      renderTaxonomyRule(visible.find((entry) => entry.key === key));
    });
    nodes.push(button);
  }
  replaceBatch($("taxonomy-cards"), nodes);
  $("taxonomy-status").textContent = visible.length
    ? `${visible.length} 个新 Schema 类目`
    : (isWorkbenchEnabled() ? "尚未生成新 Schema，请先点击上方“运行 3 轮筛选生成新 Schema”。" : "没有匹配的规则");
  renderTaxonomyRule(visible.find((entry) => entry.key === state.selectedRule));
}
function renderTaxonomyRule(selected) {
  const detail = $("taxonomy-rule-detail");
  detail.replaceChildren();
  if (!selected) {
    detail.append(element("p", "workspace-status", isWorkbenchEnabled() ? "运行 3 轮程序筛选后，在此查看每个自动归纳 Schema 的核心特征词与归属数量。" : "换一个关键词或规则范围。"));
    return;
  }
  const { code, rule } = selected;
  detail.append(element("h2", "", rule.label_zh || code));
  const list = element("dl");
  if (isWorkbenchEnabled() && (rule.strong_terms || rule.support_terms)) {
    const rows = [
      ["Schema 代码", code],
      ["已归类条目数", String(rule.assigned_count ?? rule.cluster_member_count ?? 0)],
      ["核心强特征词", (rule.strong_terms || []).join("、") || "无"],
      ["辅助支持词", (rule.support_terms || []).join("、") || "无"],
      ["归纳说明", ruleText(rule.include)],
      ["边界说明", ruleText(rule.boundary)]
    ];
    for (const [title, val] of rows) {
      const row = element("div");
      row.append(element("dt", "", title), element("dd", "", val));
      list.append(row);
    }
    detail.append(list);
    if (Array.isArray(rule.sample_targets) && rule.sample_targets.length) {
      const sampleSec = element("div", "inspector-section");
      sampleSec.append(element("h3", "", "代表样本"));
      const ul = element("ul");
      for (const s of rule.sample_targets) ul.append(element("li", "", s.title || s.target_id));
      sampleSec.append(ul);
      detail.append(sampleSec);
    }
    return;
  }
  for (const [title, key] of [["纳入标准", "include"], ["排除标准", "exclude"], ["边界说明", "boundary"]]) {
    const row = element("div");
    row.append(element("dt", "", title), element("dd", "", ruleText(rule[key])));
    list.append(row);
  }
  detail.append(list);
  const advanced = element("details", "advanced-data");
  advanced.append(element("summary", "", "规则代码"), element("p", "mono rule-detail-code", code));
  detail.append(advanced);
}
async function loadTaxonomy() {
  const token = ++state.taxonomyRequest;
  const signal = nextAbortSignal("taxonomy");
  $("taxonomy-status").textContent = isWorkbenchEnabled() ? "正在读取 3 轮程序筛选生成的 Schema…" : "正在读取设计 Schema 的分类词表…";
  $("refresh-taxonomy").disabled = true;
  try {
    if (isWorkbenchEnabled()) {
      const data = await api("/schemas/classification", signal ? { signal } : void 0);
      if (token !== state.taxonomyRequest || state.workspace !== "taxonomy") return;
      state.inducedSchemas = { topic: data?.topic || null, task: data?.task || null };
      state.taxonomySearchCache = null;
      const ver = state.inducedSchemas.topic?.schema_version || state.inducedSchemas.task?.schema_version || "待生成";
      $("taxonomy-version").textContent = ver;
      populateOverrideCodes();
      renderTaxonomy();
      if ($("taxonomy-cards")?.children?.length) markEntering("taxonomy-cards");
    } else {
      const data = await api("/taxonomy", signal ? { signal } : void 0);
      if (token !== state.taxonomyRequest || state.workspace !== "taxonomy") return;
      state.taxonomy = data;
      state.taxonomySearchCache = null;
      $("taxonomy-version").textContent = `v${data.reference?.version || "未声明"}`;
      renderTaxonomy();
      if ($("taxonomy-cards")?.children?.length) markEntering("taxonomy-cards");
    }
  } catch (error) {
    if (isAbortError(error)) return;
    if (token === state.taxonomyRequest && state.workspace === "taxonomy") {
      $("taxonomy-cards").replaceChildren();
      $("taxonomy-status").textContent = `规则读取失败：${error.message} 可刷新重试。`;
    }
  } finally {
    if (token === state.taxonomyRequest) $("refresh-taxonomy").disabled = false;
  }
}
async function loadTaxonomyFiles(append = false) {
  const token = ++state.taxonomyFilesRequest;
  const signal = nextAbortSignal("taxonomyFiles");
  $("taxonomy-files-status").textContent = "正在读取已保存文件…";
  $("taxonomy-files-more").disabled = true;
  try {
    const data = await api(`/files?limit=100&offset=${append ? state.taxonomyFiles.length : 0}`, signal ? { signal } : void 0);
    if (token !== state.taxonomyFilesRequest || state.workspace !== "taxonomy") return;
    const selected = $("taxonomy-file-select").value;
    state.taxonomyFiles = append ? [...state.taxonomyFiles, ...data.files] : data.files;
    state.taxonomyFilesTotal = data.total;
    const select = $("taxonomy-file-select");
    const optNodes = [];
    for (const file2 of state.taxonomyFiles) {
      const option = element("option", "", file2.original_name);
      option.value = file2.id;
      optNodes.push(option);
    }
    if (!optNodes.length) {
      const option = element("option", "", "暂无文件");
      option.value = "";
      optNodes.push(option);
    }
    replaceBatch(select, optNodes);
    $("taxonomy-files-count").textContent = `${data.total} 个文件`;
    $("taxonomy-files-status").textContent = data.total ? `已显示 ${state.taxonomyFiles.length} / ${data.total} 个文件` : "还没有文件。";
    $("taxonomy-files-more").classList.toggle("hidden", state.taxonomyFiles.length >= data.total);
    const file = state.taxonomyFiles.find((item) => item.id === selected) || state.taxonomyFiles[0];
    if (file) {
      select.value = file.id;
      await inspectTaxonomyFile(file.id);
    } else {
      $("taxonomy-file-status").replaceChildren();
    }
  } catch (error) {
    if (isAbortError(error)) return;
    if (token === state.taxonomyFilesRequest && state.workspace === "taxonomy") $("taxonomy-files-status").textContent = `文件列表读取失败：${error.message} 可刷新重试。`;
  } finally {
    if (token === state.taxonomyFilesRequest) $("taxonomy-files-more").disabled = false;
  }
}
function renderTaxonomyFile(file, analysis) {
  const target = $("taxonomy-file-status");
  target.replaceChildren();
  target.append(topicResult(analysis?.classification));
  const button = element("button", "text-button", "查看文件详情");
  button.type = "button";
  button.addEventListener("click", () => showDetails(file.id, button));
  target.append(button);
}
function topicResult(classification) {
  const section = element("section", "topic-result");
  section.append(element("strong", "", topicStatusLabels[classification?.status] || "尚未分类"));
  const topics = (classification?.topics || []).map(item => topicLabel(typeof item === "string" ? item : item.code));
  if (topics.length) section.append(element("p", "", topics.join("、")));
  const evidence = classification?.label_evidence || [];
  if (!evidence.length) return section;
  const method = { image_ocr: "图片转写样本", pdf_sample: "PDF 页样本", document_sample: "文档转译样本", archive_sample: "归档成员文本样本" }[classification.input?.extractor] || "文件正文样本";
  const details = element("details", "schema-details");
  const list = element("ul", "topic-evidence");
  for (const match of evidence) {
    const item = element("li", "", `${topicLabel(match.code)} · ${match.term}`);
    item.append(element("p", "", `${match.rule_version || classification.classifier_version} · 样本字符 ${match.start}–${match.end}`));
    list.append(item);
  }
  details.append(element("summary", "", `主题判断依据 · ${method}`), list);
  section.append(details);
  return section;
}
async function inspectTaxonomyFile(id) {
  const token = ++state.taxonomyDetailRequest, file = state.taxonomyFiles.find((item) => item.id === id);
  if (!file) return;
  const signal = nextAbortSignal("taxonomyDetail");
  $("taxonomy-file-status").replaceChildren(element("p", "workspace-status", "正在读取真实分类状态…"));
  try {
    const data = await api(`/files/${encodeURIComponent(id)}/analysis`, signal ? { signal } : void 0);
    if (token !== state.taxonomyDetailRequest || state.workspace !== "taxonomy") return;
    renderTaxonomyFile(file, data.analysis);
  } catch (error) {
    if (isAbortError(error)) return;
    if (token === state.taxonomyDetailRequest && state.workspace === "taxonomy") $("taxonomy-file-status").replaceChildren(element("p", "workspace-status", `读取失败：${error.message} 再次选择文件可重试。`));
  }
}
function updateMemoriesFilterMoreCount() {
  const badgeEl = $("memories-filter-more-count");
  if (!badgeEl) return;
  const fmt = $("memories-format")?.value || "all";
  const parent = state.memoriesParentId || ($("memories-parent-filter")?.value || "all");
  let active = 0;
  if (fmt && fmt !== "all") active += 1;
  if (parent && parent !== "all") active += 1;
  badgeEl.textContent = String(active);
  badgeEl.classList.toggle("hidden", active === 0);
}
async function openMemoriesForFile(fileId, fileName = "") {
  state.memoriesParentId = fileId || "";
  state.memoriesParentName = fileName || "";
  if (fileId) {
    const select = $("memories-parent-filter");
    if (!Array.from(select.options || []).some((opt) => opt.value === fileId)) {
      const opt = element("option", "", fileName || fileId);
      opt.value = fileId;
      select.append(opt);
    }
    select.value = fileId;
    const more = $("memories-filter-more");
    if (more) more.open = true;
  }
  updateMemoriesFilterMoreCount();
  await switchWorkspace("memories");
}
function renderMemories() {
  const body = $("memories-body");
  const hasParent = !!state.memoriesParentId;
  $("memories-parent-banner").classList.toggle("hidden", !hasParent);
  if (hasParent) $("memories-parent-label").textContent = `正在按来源文件筛选：${state.memoriesParentName || state.memoriesParentId}`;
  updateMemoriesFilterMoreCount();
  const rows = [];
  for (const item of state.memories) {
    const row = element("tr");
    row.dataset.memoryId = item.id;
    if (item.id === state.selectedMemoryId) row.classList.add("is-selected");
    const titleCell = element("td");
    const title = element("span", "filename-text", item.title || `条目 #${item.item_index ?? item.id}`);
    title.title = item.title || item.id;
    titleCell.append(title);
    if (item.text_excerpt) titleCell.append(element("span", "memory-excerpt", item.text_excerpt));

    const sourceCell = element("td");
    sourceCell.append(element("span", "type-badge document", sourceFormatLabels[item.source_format] || item.source_format || "JSON"));
    if (item.parent_original_name) sourceCell.append(element("span", "file-topic", item.parent_original_name));

    const sizeCell = element("td", "tabular-num", `${item.turn_count ?? 0} 轮 · ${item.user_char_count ?? 0} 字`);

    const statusCell = element("td");
    const topics = (item.topic_codes || []).map(topicLabel);
    const statusParts = [];
    if (topics.length) statusParts.push(topics.join("、"));
    if (item.pending_clause_count > 0) statusParts.push(`${item.pending_clause_count} 待审核`);
    else statusParts.push(item.review_status === "reviewed" ? "已人工裁决" : "已确定");
    statusCell.append(element("span", `status${item.pending_clause_count > 0 ? " review" : ""}`, statusParts.join(" · ")));

    const actionCell = element("td");
    const btn = element("button", "detail-button", "查看");
    btn.type = "button";
    btn.setAttribute("aria-label", `查看记忆条目 ${item.title || item.id}`);
    btn.addEventListener("click", (event) => {
      event.stopPropagation();
      showMemoryDetail(item.id, btn);
    });
    actionCell.append(btn);
    row.addEventListener("click", () => showMemoryDetail(item.id, btn));
    row.append(titleCell, sourceCell, sizeCell, statusCell, actionCell);
    rows.push(row);
  }
  replaceBatch(body, rows);
  $("memories-table-wrapper").classList.toggle("hidden", !state.memories.length);
  $("memories-empty").classList.toggle("hidden", !!state.memories.length);
  $("memories-showing").textContent = `已显示 ${state.memories.length} / ${state.memoriesTotal} 条记忆`;
  $("memories-more").classList.toggle("hidden", state.memories.length >= state.memoriesTotal);
}
async function loadMemories(append = false, { entering = true } = {}) {
  const token = ++state.memoriesRequest;
  const signal = nextAbortSignal("memories");
  $("refresh-memories").disabled = true;
  $("memories-more").disabled = true;
  $("memories-error").classList.add("hidden");
  if (isRealDom() && !append && !state.memories.length) {
    replaceBatch($("memories-body"), buildSkeletonRows(4, 5));
    $("memories-table-wrapper").classList.remove("hidden");
    $("memories-empty").classList.add("hidden");
  }
  try {
    const params = new URLSearchParams({ limit: "100", offset: String(append ? state.memories.length : 0) });
    const q = $("memories-search").value.trim();
    const fmt = $("memories-format").value;
    const parentId = state.memoriesParentId || ($("memories-parent-filter").value !== "all" ? $("memories-parent-filter").value : "");
    const rev = $("memories-review-filter").value;
    if (q) params.set("q", q);
    if (fmt && fmt !== "all") params.set("source_format", fmt);
    if (parentId) params.set("parent_file_id", parentId);
    if (rev === "pending" || rev === "reviewed") params.set("review_state", rev);
    else if (["certain", "uncertain", "conflicting"].includes(rev)) params.set("certainty", rev);
    const data = await api(`/memories?${params}`, signal ? { signal } : void 0);
    if (token !== state.memoriesRequest) return;
    const incoming = Array.isArray(data.items) ? data.items : [];
    state.memories = append ? [...state.memories, ...incoming] : incoming;
    state.memoriesTotal = data.total ?? state.memories.length;
    setCountText($("memories-count"), state.memoriesTotal);
    if (!q && (!fmt || fmt === "all") && !parentId && (!rev || rev === "all")) {
      state.flow.memories = Number(state.memoriesTotal) || 0;
    }
    const parentSelect = $("memories-parent-filter");
    for (const item of state.memories) {
      if (item.parent_file_id && !Array.from(parentSelect.options || []).some((opt) => opt.value === item.parent_file_id)) {
        const opt = element("option", "", item.parent_original_name || item.parent_file_id);
        opt.value = item.parent_file_id;
        parentSelect.append(opt);
      }
    }
    renderMemories();
    if (!append && entering && state.memories.length) markEntering("memories-table-wrapper");
    updateFlowState();
  } catch (error) {
    if (isAbortError(error) || token !== state.memoriesRequest) return;
    if (!state.memories.length) {
      $("memories-body").replaceChildren();
      $("memories-table-wrapper").classList.add("hidden");
      $("memories-empty").classList.remove("hidden");
    }
    notice("memories-error", `记忆条目读取失败：${error.message}`, true);
  } finally {
    if (token === state.memoriesRequest) {
      $("refresh-memories").disabled = false;
      $("memories-more").disabled = false;
    }
  }
}
async function showMemoryDetail(itemId, trigger = document.activeElement) {
  state.disposeDetailPreview?.();
  state.disposeDetailPreview = null;
  const token = ++state.detailToken;
  const signal = nextAbortSignal("detail");
  state.selectedMemoryId = itemId;
  syncSelectedMemoryRows();
  state.detailReturnFocus = trigger;
  const morphReady = openDetailDialogWithMorph(trigger, "记忆条目详情", isRealDom() ? buildSkeletonCard(5) : element("p", "dialog-message", "正在读取记忆条目…"));
  if (morphReady) await morphReady;
  const isCurrent = () => token === state.detailToken && $("detail-dialog").open;
  try {
    const encoded = encodeURIComponent(itemId);
    const [item, clauseData] = await Promise.all([
      api(`/memories/${encoded}`, signal ? { signal } : void 0),
      api(`/memories/${encoded}/clauses`, signal ? { signal } : void 0).catch((err) => {
        if (isAbortError(err)) throw err;
        return { clauses: [] };
      })
    ]);
    if (!isCurrent()) return;
    $("detail-title").textContent = item.title || `记忆条目 #${item.item_index ?? item.id}`;
    const target = $("detail-body");
    target.replaceChildren();
    const summary = element("dl", "detail-metadata");
    const pairs = [
      ["来源格式", sourceFormatLabels[item.source_format] || item.source_format || "JSON"],
      ["所属原文件", item.parent_original_name || item.parent_file_id || "—"],
      ["对话规模", `${item.turn_count ?? 0} 轮 · ${item.user_char_count ?? 0} 字`],
      ["内容指纹", (item.content_sha256 || "").slice(0, 16) || "—"]
    ];
    for (const [label, value] of pairs) {
      const row = element("div");
      row.append(element("dt", "", label), element("dd", "", value));
      summary.append(row);
    }
    const actions = element("div", "detail-actions");
    if (item.parent_file_id) {
      const openParent = element("button", "button button-secondary", "查看所属源文件");
      openParent.type = "button";
      openParent.addEventListener("click", () => showDetails(item.parent_file_id, openParent));
      actions.append(openParent);
    }
    const clauses = clauseData.clauses || [...(clauseData.universal || []), ...(clauseData.type_specific || [])];
    const clsSummary = clauseData.classification_summary || buildClassificationSummaryFromClauses(clauses, true);
    const terms = extractEvidenceTerms(clauses);
    const messages = item.preview?.messages || item.messages || [];
    const convSection = element("section", "inspector-section");
    convSection.append(element("h3", "", `对话内容 (${messages.length} 条消息)`), buildConversationCards(messages, terms));
    const openReview = () => {
      $("detail-dialog").close();
      switchWorkspace("review");
    };
    target.append(
      summary,
      actions,
      renderClassificationOverview(clsSummary, {
        onOpenReview: openReview,
        onInduceSchema: async (btn) => {
          btn.disabled = true;
          btn.textContent = "正在执行 3 轮筛选…";
          try {
            await triggerSchemaInduction(null);
            if (isCurrent()) await showMemoryDetail(itemId, trigger);
          } finally {
            btn.disabled = false;
          }
        }
      }),
      convSection,
      renderClauseSummaryList(clauses, { onOpenReview: openReview })
    );
  } catch (error) {
    if (isAbortError(error)) return;
    if (isCurrent()) $("detail-body").replaceChildren(element("p", "dialog-message", `读取失败：${error.message}`));
  }
}

function updateReviewPendingBadge(count) {
  const badgeNode = $("review-pending-badge");
  const numeric = Number(count) || 0;
  setCountText(badgeNode, numeric);
  badgeNode.classList.toggle("hidden", numeric <= 0);
  state.flow.pending = numeric;
  updateFlowState();
}
async function refreshReviewBadge() {
  if (!isWorkbenchEnabled()) return;
  try {
    const data = await api("/reviews/queue?limit=1&offset=0&status=pending");
    if (data.summary?.reviewed != null) state.flow.reviewed = Number(data.summary.reviewed) || 0;
    updateReviewPendingBadge(data.summary?.pending ?? data.total ?? 0);
  } catch {
  }
}
function updateReviewProgress(summary) {
  const meter = $("review-progress");
  const label = $("review-progress-label");
  if (!meter || !label) return;
  const pending = Number(summary?.pending ?? 0) || 0;
  const reviewed = Number(summary?.reviewed ?? 0) || 0;
  const total = pending + reviewed;
  if (total <= 0) {
    meter.classList.add("hidden");
    label.textContent = "";
    return;
  }
  const ratio = Math.max(0, Math.min(1, reviewed / total));
  meter.classList.remove("hidden");
  if (meter.style) meter.style.setProperty?.("--progress", String(ratio));
  meter.setAttribute("aria-label", `审核进度：已裁决 ${reviewed} / ${total}`);
  const finalText = `已裁决 ${reviewed} / ${total}`;
  if (label._countRaf && typeof cancelAnimationFrame === "function") {
    cancelAnimationFrame(label._countRaf);
    label._countRaf = null;
  }
  if (!motionOK()) {
    label.textContent = finalText;
    if (label.dataset) label.dataset.value = String(reviewed);
    return;
  }
  const prevRaw = Number(label.dataset?.value);
  const from = Number.isFinite(prevRaw) ? prevRaw : 0;
  if (label.dataset) label.dataset.value = String(reviewed);
  if (from === reviewed) {
    label.textContent = finalText;
    return;
  }
  const duration = 600;
  const start = typeof performance !== "undefined" && typeof performance.now === "function" ? performance.now() : Date.now();
  const step = (now) => {
    const elapsed = Math.max(0, (now || Date.now()) - start);
    const t = Math.min(1, elapsed / duration);
    const eased = 1 - (1 - t) ** 3;
    if (t < 1) {
      label.textContent = `已裁决 ${Math.round(from + (reviewed - from) * eased)} / ${total}`;
      label._countRaf = requestAnimationFrame(step);
    } else {
      label._countRaf = null;
      label.textContent = finalText;
    }
  };
  label._countRaf = requestAnimationFrame(step);
}
function updateReviewFilterMoreCount() {
  const badgeEl = $("review-filter-more-count");
  if (!badgeEl) return;
  const certainty = $("review-certainty-filter")?.value || "all";
  const target = $("review-target-filter")?.value || "all";
  let active = 0;
  if (certainty && certainty !== "all") active += 1;
  if (target && target !== "all") active += 1;
  badgeEl.textContent = String(active);
  badgeEl.classList.toggle("hidden", active === 0);
}
function groupReviewTargets(items) {
  const map = new Map();
  for (const item of items || []) {
    const key = `${item.target_type}:${item.target_id}`;
    if (!map.has(key)) {
      map.set(key, {
        key,
        target_type: item.target_type,
        target_id: item.target_id,
        title: item.target_title || item.original_name || item.title || item.target_id,
        detected_type: item.detected_type || item.source_format || "",
        clauses: []
      });
    }
    map.get(key).clauses.push(item);
  }
  return [...map.values()];
}
function renderReviewGroups() {
  const groups = state.reviewGroups || [];
  $("review-groups-panel").classList.toggle("hidden", !groups.length);
  $("clear-review-group").classList.toggle("hidden", !state.reviewActiveGroup);
  const host = $("review-groups-list");
  const nodes = [];
  for (const group of groups) {
    const gKey = group.batch_group_key || group.key;
    const selected = state.reviewActiveGroup?.batch_group_key === gKey;
    const label = `${group.label || gKey} (${group.count ?? group.pending_count ?? 0})`;
    const btn = element("button", "group-pill", label);
    btn.type = "button";
    btn.setAttribute("aria-pressed", String(selected));
    btn.addEventListener("click", () => {
      state.reviewActiveGroup = selected ? null : { ...group, batch_group_key: gKey };
      return loadReviewQueue();
    });
    nodes.push(btn);
  }
  replaceBatch(host, nodes);
  const active = state.reviewActiveGroup;
  $("review-batch-bar").classList.toggle("hidden", !active);
  if (active) {
    $("review-batch-summary").textContent = `批量分组：${active.label || active.batch_group_key} · 当前命中 ${state.reviewItems.length} 条条款`;
  }
}
function parseOverrideValue(raw) {
  const trimmed = String(raw || "").trim();
  if (!trimmed) return null;
  try {
    if ((trimmed.startsWith("{") && trimmed.endsWith("}")) || (trimmed.startsWith("[") && trimmed.endsWith("]"))) {
      return JSON.parse(trimmed);
    }
  } catch {
  }
  return trimmed;
}
function inferAxisFromClauseKey(clauseKey) {
  if (String(clauseKey).startsWith("topic")) return "topic";
  if (String(clauseKey).startsWith("task")) return "task";
  if (String(clauseKey).includes("subtype")) return "subtype";
  return "topic";
}
function codeChoicesForAxis(axis) {
  if (axis === "subtype") return subtypeOptions;
  if (isWorkbenchEnabled() && (axis === "topic" || axis === "task")) {
    const cats = state.inducedSchemas?.[axis]?.categories || [];
    return cats.map((cat) => [cat.code, `${cat.label_zh || cat.code} (${cat.code})`]);
  }
  const source = axis === "task" ? state.taxonomy?.tasks : (state.taxonomy?.topics || state.limits?.topic_labels);
  if (source && typeof source === "object") {
    return Object.entries(source).map(([code, val]) => [code, typeof val === "string" ? `${val} (${code})` : `${val.label_zh || code} (${code})`]);
  }
  return [];
}
async function submitClauseDecision(payload, card = null) {
  notice("review-feedback", "正在提交人工裁决…");
  try {
    const res = await api("/reviews/decision", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const rerunCount = res?.rerun?.updated_targets ?? res?.rerun_result?.updated ?? res?.learn_rule_result?.rerun_updated;
    const extra = payload.learn_rule ? ` 已沉淀规则补丁“${payload.learn_rule.term}”${rerunCount != null ? `并定向重跑 ${rerunCount} 项` : ""}。` : "";
    notice("review-feedback", `裁决已保存（${payload.clause_key} → ${payload.decision}）。${extra}`);
    if (card && motionOK()) {
      if (card.dataset) card.dataset.decided = payload.decision;
      await delay(380);
    }
    await loadReviewQueue();
    if (payload.learn_rule && state.overrides.length) loadRuleOverrides();
  } catch (error) {
    notice("review-feedback", `裁决提交失败：${error.message}`, true);
  }
}
async function submitBatchReview() {
  if (!state.reviewActiveGroup) return;
  const decision = $("review-batch-decision").value;
  const finalValue = decision === "overridden" ? parseOverrideValue($("review-batch-value").value) : null;
  if (decision === "overridden" && finalValue == null) {
    notice("review-feedback", "批量改判时请输入目标改判值。", true);
    return;
  }
  const reviewerNote = $("review-batch-note").value.trim() || null;
  const targets = state.reviewItems.map((item) => ({
    target_type: item.target_type,
    target_id: item.target_id,
    clause_key: item.clause_key
  }));
  $("submit-batch-review").disabled = true;
  notice("review-feedback", "正在执行批量裁决…");
  try {
    const res = await api("/reviews/batch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        decision,
        final_value: finalValue,
        reviewer_note: reviewerNote,
        batch_group_key: state.reviewActiveGroup.batch_group_key,
        clause_key: state.reviewActiveGroup.clause_key || state.reviewItems[0]?.clause_key || null,
        targets
      })
    });
    notice("review-feedback", `批量裁决完成：已处理 ${res.reviewed_count ?? res.count ?? targets.length} 条记录。`);
    state.reviewActiveGroup = null;
    await loadReviewQueue();
  } catch (error) {
    notice("review-feedback", `批量裁决失败：${error.message}`, true);
  } finally {
    $("submit-batch-review").disabled = false;
  }
}
function buildReviewClauseCard(clause) {
  const card = element("article", "clause-card");
  const certainty = clause.certainty || "uncertain";
  if (card.dataset) card.dataset.certainty = certainty;
  const header = element("div", "clause-header");
  header.append(
    element("strong", "mono", clause.clause_key),
    element("span", `certainty-badge certainty-${certainty}`, certaintyLabels[certainty] || certainty)
  );
  const valLine = element("p", "clause-value", `机器候选：${formatClauseValue(clause.value)}`);
  const metaLine = element("p", "clause-meta", [
    clause.rule_id ? `规则：${clause.rule_id}` : "",
    clause.rule_version ? `v${clause.rule_version}` : "",
    clause.batch_group_key ? `分组：${clause.batch_group_key}` : ""
  ].filter(Boolean).join(" · "));
  card.append(header, valLine, metaLine);

  if (clause.active_review) {
    card.append(element("p", "clause-meta", `当前人工裁决：${clause.active_review.decision} · 生效值：${formatClauseValue(clause.effective_value)}${clause.active_review.reviewer_note ? ` · 备注：${clause.active_review.reviewer_note}` : ""}`));
  }

  const terms = extractEvidenceTerms([clause]);
  if (terms.length) {
    const evRow = element("div", "pill-row");
    evRow.append(element("span", "workspace-status", "命中证据："));
    for (const term of terms.slice(0, 8)) evRow.append(element("mark", "evidence-mark", term));
    card.append(evRow);
  }

  const overrideForm = element("div", "clause-override-form");
  const row1 = element("div", "clause-form-row");
  const axis = inferAxisFromClauseKey(clause.clause_key);
  const valueSelect = element("select");
  valueSelect.setAttribute("aria-label", `选择 ${clause.clause_key} 改判值`);
  const choices = codeChoicesForAxis(axis);
  const blankOpt = element(
    "option",
    "",
    choices.length ? "选择新 Schema 代码（或右侧手动输入）" : "请先运行 3 轮筛选生成 Schema（或右侧手动输入）"
  );
  blankOpt.value = "";
  valueSelect.append(blankOpt);
  for (const [code, label] of choices) {
    const opt = element("option", "", label);
    opt.value = code;
    valueSelect.append(opt);
  }
  const valueInput = element("input");
  valueInput.type = "text";
  valueInput.placeholder = axis === "task" ? "改判值（如 TASK_S01 或自定义名称）" : axis === "topic" ? "改判值（如 TOPIC_S01 或自定义名称）" : "改判值（如 screenshot / photo）";
  valueInput.setAttribute("aria-label", `${clause.clause_key} 改判值`);
  valueSelect.addEventListener("change", () => {
    if (valueSelect.value) valueInput.value = valueSelect.value;
  });
  const noteInput = element("input");
  noteInput.type = "text";
  noteInput.placeholder = "审核备注（可选）";
  noteInput.setAttribute("aria-label", `${clause.clause_key} 审核备注`);
  row1.append(valueSelect, valueInput, noteInput);
  overrideForm.append(row1);

  const learnPanel = element("div", "clause-learn-panel");
  const learnCheckLabel = element("label", "checkbox-inline");
  const learnCheck = element("input");
  learnCheck.type = "checkbox";
  learnCheckLabel.append(learnCheck, element("span", "", "沉淀关键词到本地规则补丁并定向重跑同类不确定条目"));
  const learnRow = element("div", "clause-form-row");
  const learnAxis = element("select");
  for (const [v, lbl] of [["topic", "主题"], ["task", "任务"], ["subtype", "图片子类型"]]) {
    const opt = element("option", "", lbl);
    opt.value = v;
    learnAxis.append(opt);
  }
  learnAxis.value = axis;
  const learnStrength = element("select");
  for (const [v, lbl] of [["strong", "强命中"], ["support", "辅助命中"], ["exclude", "排除词"]]) {
    const opt = element("option", "", lbl);
    opt.value = v;
    learnStrength.append(opt);
  }
  const learnTerm = element("input");
  learnTerm.type = "text";
  learnTerm.placeholder = "要沉淀的新关键词";
  learnTerm.setAttribute("aria-label", "规则补丁关键词");
  learnRow.append(learnAxis, learnStrength, learnTerm);
  learnPanel.append(learnCheckLabel, learnRow);

  const more = element("details", "clause-more");
  if (certainty === "conflicting") more.open = true;
  more.append(element("summary", "", "改判值、备注与规则沉淀"), overrideForm, learnPanel);

  const buildLearnRule = (chosenCode) => {
    if (!learnCheck.checked) return null;
    const term = learnTerm.value.trim();
    const code = String(chosenCode || valueInput.value || valueSelect.value || "").trim();
    if (!term || !code) return null;
    return { axis: learnAxis.value, code, strength: learnStrength.value, term, rerun_uncertain: true };
  };

  const actions = element("div", "clause-actions");
  const approveBtn = element("button", "button button-primary", "确认");
  approveBtn.type = "button";
  approveBtn.addEventListener("click", () => submitClauseDecision({
    target_type: clause.target_type,
    target_id: clause.target_id,
    clause_key: clause.clause_key,
    decision: "approved",
    final_value: clause.value,
    reviewer_note: noteInput.value.trim() || null,
    batch_group_key: clause.batch_group_key || null,
    learn_rule: buildLearnRule(typeof clause.value === "string" ? clause.value : clause.value?.code)
  }, card));
  const overrideBtn = element("button", "button button-secondary", "改判");
  overrideBtn.type = "button";
  overrideBtn.addEventListener("click", () => {
    const parsed = parseOverrideValue(valueInput.value || valueSelect.value);
    if (parsed == null) {
      more.open = true;
      valueSelect.focus?.();
      notice("review-feedback", "改判前请先选择或输入目标值。", true);
      return;
    }
    return submitClauseDecision({
      target_type: clause.target_type,
      target_id: clause.target_id,
      clause_key: clause.clause_key,
      decision: "overridden",
      final_value: parsed,
      reviewer_note: noteInput.value.trim() || null,
      batch_group_key: clause.batch_group_key || null,
      learn_rule: buildLearnRule(parsed)
    }, card);
  });
  const unclassBtn = element("button", "text-button", "无法分类");
  unclassBtn.type = "button";
  unclassBtn.addEventListener("click", () => submitClauseDecision({
    target_type: clause.target_type,
    target_id: clause.target_id,
    clause_key: clause.clause_key,
    decision: "unclassifiable",
    final_value: null,
    reviewer_note: noteInput.value.trim() || null,
    batch_group_key: clause.batch_group_key || null,
    learn_rule: null
  }, card));
  actions.append(approveBtn, overrideBtn, unclassBtn);
  card.append(actions, more);

  if (Array.isArray(clause.review_history) && clause.review_history.length) {
    const hist = element("details", "schema-details");
    const ul = element("ul");
    for (const h of clause.review_history) {
      ul.append(element("li", "", `${h.reviewed_at || ""} · ${h.decision} → ${formatClauseValue(h.final_value)}${h.reviewer_note ? `（${h.reviewer_note}）` : ""}`));
    }
    hist.append(element("summary", "", `审计历史 (${clause.review_history.length})`), ul);
    card.append(hist);
  }
  return card;
}
async function selectReviewTarget(index) {
  const targets = state.reviewTargets || [];
  if (!targets.length) return;
  const clamped = Math.max(0, Math.min(index, targets.length - 1));
  state.reviewSelectedIndex = clamped;
  const target = targets[clamped];
  $("review-target-position").textContent = `${clamped + 1} / ${targets.length}`;
  $("review-prev-target").disabled = clamped <= 0;
  $("review-next-target").disabled = clamped >= targets.length - 1;
  const strip = $("review-targets-strip");
  for (let i = 0; i < strip.children.length; i++) {
    const selected = i === clamped;
    strip.children[i].setAttribute("aria-selected", String(selected));
    strip.children[i].tabIndex = selected ? 0 : -1;
    if (selected) strip.children[i].scrollIntoView?.({ block: "nearest", inline: "center" });
  }

  state.disposeReviewPreview?.();
  state.disposeReviewPreview = null;
  const previewToken = ++state.reviewPreviewToken;
  const signal = nextAbortSignal("reviewDetail");
  const isCurrent = () => previewToken === state.reviewPreviewToken && state.workspace === "review";

  $("review-preview-heading").textContent = target.title;
  $("review-preview-badges").replaceChildren(
    element("span", "pill", target.target_type === "memory_item" ? "记忆子条目" : "源文件"),
    ...(target.detected_type ? [element("span", "pill mono", String(target.detected_type).toUpperCase())] : [])
  );
  const previewActions = $("review-preview-actions");
  previewActions.replaceChildren();
  const openDetailBtn = element("button", "text-button", "打开详情抽屉");
  openDetailBtn.type = "button";
  openDetailBtn.addEventListener("click", () => {
    if (target.target_type === "memory_item") showMemoryDetail(target.target_id, openDetailBtn);
    else showDetails(target.target_id, openDetailBtn);
  });
  previewActions.append(openDetailBtn);

  const clausesBody = $("review-clauses-body");
  clausesBody.replaceChildren();
  let displayClauses = target.clauses;
  if ($("review-show-certain").checked) {
    try {
      const endpoint = target.target_type === "memory_item"
        ? `/memories/${encodeURIComponent(target.target_id)}/clauses`
        : `/files/${encodeURIComponent(target.target_id)}/clauses`;
      const full = await api(endpoint, signal ? { signal } : void 0);
      if (!isCurrent()) return;
      const allClauses = full.clauses || [...(full.universal || []), ...(full.type_specific || [])];
      if (allClauses.length) {
        displayClauses = allClauses.map((c) => ({ ...c, target_type: target.target_type, target_id: target.target_id }));
      }
    } catch (error) {
      if (isAbortError(error)) return;
    }
  }
  replaceBatch(clausesBody, displayClauses.map((clause) => buildReviewClauseCard(clause)));

  const terms = extractEvidenceTerms(displayClauses);
  const previewBody = $("review-preview-body");
  previewBody.replaceChildren(isRealDom() ? buildSkeletonCard(5) : element("p", "workspace-status", "正在加载安全还原预览…"));
  try {
    if (target.target_type === "memory_item") {
      const mem = await api(`/memories/${encodeURIComponent(target.target_id)}`, signal ? { signal } : void 0);
      if (!isCurrent()) return;
      previewBody.replaceChildren(buildConversationCards(mem.preview?.messages || mem.messages || [], terms));
    } else {
      const rich = await api(`/files/${encodeURIComponent(target.target_id)}/rich-preview`, signal ? { signal } : void 0);
      if (!isCurrent()) return;
      state.disposeReviewPreview = renderRichPreview(previewBody, rich, {
        fileId: target.target_id,
        fileName: target.title,
        highlightTerms: terms,
        isCurrent,
        onOpenMemories: (fid, fname) => openMemoriesForFile(fid, fname)
      });
    }
  } catch (error) {
    if (isAbortError(error)) return;
    if (isCurrent()) previewBody.replaceChildren(element("p", "workspace-status", `预览加载失败：${error.message}`));
  }
}
function renderReviewTargets({ entering = false } = {}) {
  const targets = state.reviewTargets || [];
  $("review-empty").classList.toggle("hidden", targets.length > 0);
  $("review-workbench").classList.toggle("hidden", targets.length === 0);
  const strip = $("review-targets-strip");
  const chips = [];
  targets.forEach((target, idx) => {
    const chip = element("button", "review-target-chip");
    chip.type = "button";
    chip.setAttribute("role", "option");
    const selected = idx === state.reviewSelectedIndex;
    chip.setAttribute("aria-selected", String(selected));
    chip.tabIndex = selected ? 0 : -1;
    chip.append(element("span", "", target.title), element("span", "count-badge tabular-num", String(target.clauses.length)));
    chip.addEventListener("click", () => selectReviewTarget(idx));
    chips.push(chip);
  });
  replaceBatch(strip, chips);
  if (targets.length) {
    if (entering) markEntering("review-targets-strip");
    selectReviewTarget(Math.min(state.reviewSelectedIndex, targets.length - 1));
  } else {
    state.disposeReviewPreview?.();
    state.disposeReviewPreview = null;
  }
}
async function loadReviewQueue({ entering = true } = {}) {
  const token = ++state.reviewRequest;
  const signal = nextAbortSignal("review");
  $("refresh-review").disabled = true;
  updateReviewFilterMoreCount();
  try {
    if (isWorkbenchEnabled()) await loadInducedSchemas();
    if (token !== state.reviewRequest) return;
    const params = new URLSearchParams({ limit: "100", offset: "0" });
    const status = $("review-status-filter").value || "pending";
    const certainty = $("review-certainty-filter").value || "all";
    const targetType = $("review-target-filter").value || "all";
    const q = $("review-search").value.trim();
    params.set("status", status);
    if (certainty !== "all") params.set("certainty", certainty);
    if (targetType !== "all") params.set("target_type", targetType);
    if (q) params.set("q", q);
    if (state.reviewActiveGroup?.batch_group_key) params.set("batch_group_key", state.reviewActiveGroup.batch_group_key);
    const data = await api(`/reviews/queue?${params}`, signal ? { signal } : void 0);
    if (token !== state.reviewRequest) return;
    state.reviewItems = Array.isArray(data.items) ? data.items : [];
    state.reviewGroups = Array.isArray(data.groups) ? data.groups : [];
    state.reviewSummary = data.summary || null;
    state.reviewTotal = data.total ?? state.reviewItems.length;
    state.reviewTargets = groupReviewTargets(state.reviewItems);
    setCountText($("review-total-count"), state.reviewTotal);
    if (data.summary?.reviewed != null) state.flow.reviewed = Number(data.summary.reviewed) || 0;
    updateReviewProgress(data.summary);
    if (status === "pending" || data.summary?.pending != null) {
      updateReviewPendingBadge(data.summary?.pending ?? state.reviewTotal);
    } else {
      updateFlowState();
    }
    renderReviewGroups();
    renderReviewTargets({ entering });
  } catch (error) {
    if (isAbortError(error)) return;
    if (token === state.reviewRequest) notice("review-feedback", `待审核队列加载失败：${error.message}`, true);
  } finally {
    if (token === state.reviewRequest) $("refresh-review").disabled = false;
  }
}

function populateOverrideCodes() {
  const axis = $("override-axis").value || "topic";
  const select = $("override-code");
  const current = select.value;
  const choices = codeChoicesForAxis(axis);
  if (!choices.length) {
    const emptyOpt = element("option", "", "请先运行 3 轮筛选生成 Schema");
    emptyOpt.value = "";
    select.replaceChildren(emptyOpt);
    return;
  }
  const optNodes = [];
  for (const [code, label] of choices) {
    const opt = element("option", "", label);
    opt.value = code;
    optNodes.push(opt);
  }
  replaceBatch(select, optNodes);
  if (current && Array.from(select.options || []).some((opt) => opt.value === current)) select.value = current;
}
function renderRuleOverrides() {
  const list = $("overrides-list");
  setCountText($("overrides-count"), state.overrides.length);
  if (!state.overrides.length) {
    list.replaceChildren(element("p", "workspace-status", "尚未添加本地规则补丁。"));
    return;
  }
  const nodes = [];
  for (const item of state.overrides) {
    const row = element("div", `override-item${item.enabled === false || item.enabled === 0 ? " disabled" : ""}`);
    const info = element("div", "pill-row");
    info.append(
      element("span", "pill mono", `${item.axis}:${item.code}`),
      element("span", "pill", item.strength),
      element("strong", "", item.term)
    );
    const enabled = item.enabled !== false && item.enabled !== 0;
    const toggle = element("button", "text-button", enabled ? "停用" : "启用");
    toggle.type = "button";
    toggle.addEventListener("click", () => toggleRuleOverride(item.id, !enabled));
    row.append(info, toggle);
    nodes.push(row);
  }
  replaceBatch(list, nodes);
}
async function loadRuleOverrides() {
  const token = ++state.overridesRequest;
  populateOverrideCodes();
  try {
    const data = await api("/rules/overrides");
    if (token !== state.overridesRequest) return;
    state.overrides = Array.isArray(data.overrides) ? data.overrides : Array.isArray(data.items) ? data.items : [];
    renderRuleOverrides();
  } catch (error) {
    if (isAbortError(error)) return;
    if (token === state.overridesRequest) notice("override-feedback", `规则补丁读取失败：${error.message}`, true);
  }
}
async function createRuleOverride() {
  const term = $("override-term").value.trim();
  if (!term) {
    notice("override-feedback", "请输入要添加的关键词或短语。", true);
    return;
  }
  $("create-override-button").disabled = true;
  try {
    const res = await api("/rules/overrides", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        axis: $("override-axis").value,
        code: $("override-code").value,
        strength: $("override-strength").value,
        term,
        rerun_uncertain: $("override-rerun").checked !== false
      })
    });
    $("override-term").value = "";
    const rerun = res?.rerun?.updated_targets ?? res?.rerun_updated;
    notice("override-feedback", `已添加规则补丁“${term}”${rerun != null ? `，已定向重跑 ${rerun} 项不确定条目。` : "。"}`);
    await loadRuleOverrides();
    refreshReviewBadge();
  } catch (error) {
    notice("override-feedback", `添加补丁失败：${error.message}`, true);
  } finally {
    $("create-override-button").disabled = false;
  }
}
async function toggleRuleOverride(overrideId, enabled) {
  try {
    await api(`/rules/overrides/${encodeURIComponent(overrideId)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled })
    });
    notice("override-feedback", enabled ? "规则补丁已启用。" : "规则补丁已停用。");
    await loadRuleOverrides();
  } catch (error) {
    notice("override-feedback", `更新补丁失败：${error.message}`, true);
  }
}

async function triggerAuthenticatedDownload(path, fallbackName, feedbackId) {
  notice(feedbackId, "正在准备定稿导出文件…");
  try {
    const response = await request(path, { timeout: 600000 });
    const disposition = response.headers.get("Content-Disposition") || "";
    const encodedName = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
    const name = encodedName ? decodeURIComponent(encodedName) : disposition.match(/filename="([^"]+)"/i)?.[1] || fallbackName;
    const url = URL.createObjectURL(await response.blob());
    const temporary = element("a");
    temporary.href = url;
    temporary.download = safeFileName(name);
    document.body?.append?.(temporary);
    temporary.click?.();
    temporary.remove?.();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    notice(feedbackId, `已开始下载：${safeFileName(name)}`);
    return safeFileName(name);
  } catch (error) {
    notice(feedbackId, `导出失败：${error.message}`, true);
    throw error;
  }
}
async function loadExportWorkspace() {
  const token = ++state.exportRequest;
  $("refresh-export").disabled = true;
  try {
    const [filesData, memData, reviewData, overrideData] = await Promise.all([
      api("/files?limit=1&offset=0&include_workbench=true").catch(() => ({ total: state.total })),
      api("/memories?limit=1&offset=0").catch(() => ({ total: 0 })),
      api("/reviews/queue?limit=1&offset=0&status=pending").catch(() => ({ total: 0 })),
      api("/rules/overrides").catch(() => ({ overrides: [] }))
    ]);
    if (token !== state.exportRequest) return;
    const filesCount = Number(filesData.total ?? 0) || 0;
    const memCount = Number(memData.total ?? 0) || 0;
    const pendingCount = Number(reviewData.summary?.pending ?? reviewData.total ?? 0) || 0;
    const overrides = Array.isArray(overrideData.overrides) ? overrideData.overrides : Array.isArray(overrideData.items) ? overrideData.items : [];
    const activeOverrides = overrides.filter((o) => o.enabled !== false && o.enabled !== 0).length;
    const stats = [
      ["源文件总数", filesCount, false],
      ["拆解记忆条目", memCount, false],
      ["待审核条款", pendingCount, pendingCount > 0],
      ["启用规则补丁", activeOverrides, false]
    ];
    const grid = $("export-summary-cards");
    const cards = [];
    const valueNodes = [];
    for (const [label, value, attention] of stats) {
      const card = element("div", "data-surface export-stat-card");
      if (attention && card.dataset) card.dataset.tone = "attention";
      const valNode = element("strong", "export-stat-value tabular-num", String(value));
      card.append(element("span", "workspace-status", label), valNode);
      cards.push(card);
      valueNodes.push([valNode, value]);
    }
    replaceBatch(grid, cards);
    for (const [valNode, value] of valueNodes) animateCount(valNode, value);
    markEntering("export-summary-cards");
    const readiness = $("export-readiness");
    const readinessText = $("export-readiness-text");
    const goReviewBtn = $("export-go-review");
    if (readiness && readinessText) {
      if (pendingCount > 0) {
        readiness.classList.remove("hidden");
        if (readiness.dataset) readiness.dataset.tone = "attention";
        readinessText.textContent = `仍有 ${pendingCount} 条待审核条款尚未裁决，建议先完成审核再导出定稿。`;
        goReviewBtn?.classList.remove("hidden");
      } else if (filesCount > 0) {
        readiness.classList.remove("hidden");
        if (readiness.dataset) readiness.dataset.tone = "ok";
        readinessText.textContent = "全部条款已裁决，可生成定稿。";
        goReviewBtn?.classList.add("hidden");
      } else {
        readiness.classList.add("hidden");
        if (readiness.dataset) readiness.dataset.tone = "";
        readinessText.textContent = "";
        goReviewBtn?.classList.add("hidden");
      }
    }
    state.flow.files = filesCount;
    state.flow.memories = memCount;
    if (reviewData.summary?.reviewed != null) state.flow.reviewed = Number(reviewData.summary.reviewed) || 0;
    updateReviewPendingBadge(pendingCount);
  } finally {
    if (token === state.exportRequest) $("refresh-export").disabled = false;
  }
}

const themeStorageKey = "datlab.theme";
const themeOrder = ["auto", "light", "dark"];
const themeLabels = { auto: "自动", light: "浅色", dark: "深色" };
function buildThemeIcon(mode) {
  if (typeof document.createElementNS !== "function") return null;
  const svg = svgEl("svg", { viewBox: "0 0 16 16", width: 15, height: 15, fill: "none", stroke: "currentColor", "stroke-width": 1.4, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" });
  if (mode === "light") {
    svg.append(
      svgEl("circle", { cx: 8, cy: 8, r: 3.1 }),
      svgEl("path", { d: "M8 1.5v1.6M8 12.9v1.6M1.5 8h1.6M12.9 8h1.6M3.4 3.4l1.1 1.1M11.5 11.5l1.1 1.1M12.6 3.4l-1.1 1.1M4.5 11.5l-1.1 1.1" })
    );
  } else if (mode === "dark") {
    svg.append(svgEl("path", { d: "M12.9 9.8A5.4 5.4 0 0 1 6.2 3.1a5.4 5.4 0 1 0 6.7 6.7Z" }));
  } else {
    svg.append(
      svgEl("circle", { cx: 8, cy: 8, r: 5.5 }),
      svgEl("path", { d: "M8 2.5a5.5 5.5 0 0 0 0 11Z", fill: "currentColor", stroke: "none" })
    );
  }
  return svg;
}
function applyTheme(mode, persist = true) {
  const normalized = themeOrder.includes(mode) ? mode : "auto";
  state.theme = normalized;
  if (typeof document !== "undefined" && document.documentElement?.dataset) {
    if (normalized === "auto") delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = normalized;
  }
  if (persist) {
    try {
      localStorage.setItem(themeStorageKey, normalized);
    } catch {
    }
  }
  const label = $("theme-toggle-label");
  if (label) label.textContent = themeLabels[normalized];
  const iconHost = $("theme-toggle-icon");
  if (iconHost && typeof document.createElementNS === "function") {
    const icon = buildThemeIcon(normalized);
    if (icon) iconHost.replaceChildren(icon);
  }
  const toggleBtn = $("theme-toggle");
  if (toggleBtn) {
    toggleBtn.setAttribute("aria-label", `切换明暗主题（当前：${themeLabels[normalized]}）`);
    toggleBtn.title = `当前主题：${themeLabels[normalized]}（点击切换）`;
  }
}
function cycleTheme() {
  const idx = themeOrder.indexOf(state.theme);
  const next = themeOrder[(idx + 1) % themeOrder.length];
  if (typeof document !== "undefined" && document.documentElement?.dataset) {
    delete document.documentElement.dataset.vtDir;
  }
  runViewTransition(() => applyTheme(next, true));
}
function initTheme() {
  let saved = "auto";
  try {
    saved = localStorage.getItem(themeStorageKey) || "auto";
  } catch {
  }
  applyTheme(saved, false);
}

const workspaceDisplayNames = {
  files: "文件",
  memories: "记忆条目",
  review: "待审核队列",
  structure: "结构 Schema",
  taxonomy: "分类规则",
  export: "定稿导出"
};
const commandPaletteState = {
  items: [],
  activeIndex: 0
};
function fuzzyScore(text, query) {
  const needle = String(query || "").trim().toLocaleLowerCase();
  if (!needle) return 1;
  const hay = String(text || "").toLocaleLowerCase();
  if (!hay) return 0;
  if (hay === needle) return 1200;
  if (hay.startsWith(needle)) return 1000 - (hay.length - needle.length);
  const idx = hay.indexOf(needle);
  if (idx !== -1) return 600 - idx;
  let pos = 0;
  let gaps = 0;
  for (const ch of needle) {
    const found = hay.indexOf(ch, pos);
    if (found === -1) return 0;
    gaps += found - pos;
    pos = found + 1;
  }
  return Math.max(1, 250 - gaps);
}
function refreshCurrentWorkspace() {
  if (state.workspace === "files") return loadRecords();
  if (state.workspace === "memories") return loadMemories(false);
  if (state.workspace === "review") return loadReviewQueue();
  if (state.workspace === "structure") return loadSchemaGroups();
  if (state.workspace === "taxonomy") {
    const tasks = [loadTaxonomy(), loadTaxonomyFiles()];
    if (isWorkbenchEnabled()) tasks.push(loadRuleOverrides());
    return Promise.all(tasks);
  }
  if (state.workspace === "export") return loadExportWorkspace();
  return Promise.resolve();
}
function collectCommandPaletteItems() {
  const items = [];
  if (state.nextStep) {
    const next = state.nextStep;
    items.push({
      group: "建议",
      label: `下一步：${next.plainText}`,
      meta: next.actionLabel,
      keywords: `next step 建议 下一步 ${next.kind} ${next.plainText} ${next.actionLabel}`,
      run: () => {
        if (next.kind === "upload") openUploadDialog();
        else if (next.kind === "review") switchWorkspace("review");
        else if (next.kind === "export") switchWorkspace("export");
        else if (next.kind === "auth") $("open-authentication")?.click();
      }
    });
  }
  for (const mode of visibleWorkspaceModes()) {
    items.push({
      group: "工作区",
      label: workspaceDisplayNames[mode] || mode,
      meta: state.workspace === mode ? "当前" : mode,
      keywords: `${workspaceDisplayNames[mode] || ""} ${mode} workspace tab`,
      run: () => switchWorkspace(mode)
    });
  }
  items.push(
    {
      group: "快捷操作",
      label: "上传文件",
      meta: "打开上传窗口",
      keywords: "upload 导入 添加文件",
      run: () => openUploadDialog()
    },
    {
      group: "快捷操作",
      label: "刷新当前列表",
      meta: workspaceDisplayNames[state.workspace] || state.workspace,
      keywords: "refresh reload 重新加载",
      run: () => refreshCurrentWorkspace()
    },
    {
      group: "快捷操作",
      label: "切换明暗主题",
      meta: `当前：${themeLabels[state.theme] || "自动"}`,
      keywords: "theme dark light auto 外观 深色 浅色",
      run: () => cycleTheme()
    }
  );
  if (isWorkbenchEnabled()) {
    items.push({
      group: "快捷操作",
      label: "诱导分类 Schema（3 轮程序筛选）",
      meta: "Topic & Task",
      keywords: "induce schema 分类 聚类 筛选",
      run: () => triggerSchemaInduction(state.workspace === "review" ? "review-feedback" : "taxonomy-induce-feedback")
    });
  }
  for (const file of state.records.slice(0, 60)) {
    items.push({
      group: "文件",
      label: file.original_name,
      meta: `${String(file.detected_type || "").toUpperCase()} · ${formatBytes(file.file_size)}`,
      keywords: `${file.original_name} ${file.detected_type} ${file.mapped_name || ""}`,
      run: () => {
        if (state.workspace !== "files") switchWorkspace("files", { load: false });
        showDetails(file.id);
      }
    });
  }
  for (const group of state.schemaGroups.slice(0, 30)) {
    const title = (group.detected_types?.join(" / ") || group.detected_type || "unknown").toUpperCase();
    items.push({
      group: "结构 Schema",
      label: title,
      meta: `${group.file_count} 个文件`,
      keywords: `${title} ${group.schema_fingerprint || ""}`,
      run: async () => {
        await switchWorkspace("structure", { load: false });
        await selectSchemaGroup(group);
      }
    });
  }
  const taxEntries = getIndexedTaxonomyEntries() || [];
  for (const entry of taxEntries.slice(0, 40)) {
    const kindLabel = entry.kind === "topics" ? "主题" : "任务";
    items.push({
      group: "分类规则",
      label: entry.rule.label_zh || entry.code,
      meta: `${kindLabel} · ${entry.code}`,
      keywords: `${entry.code} ${entry.rule.label_zh || ""} ${kindLabel}`,
      run: async () => {
        state.selectedRule = entry.key;
        await switchWorkspace("taxonomy", { load: false });
        renderTaxonomy();
      }
    });
  }
  return items;
}
function renderCommandPaletteList() {
  const list = $("command-palette-list");
  const input = $("command-palette-input");
  if (!list || !input) return;
  const query = input.value.trim();
  const all = collectCommandPaletteItems();
  const matched = query
    ? all
      .map((item) => ({ item, score: Math.max(fuzzyScore(item.label, query) * 2, fuzzyScore(`${item.group} ${item.label} ${item.meta} ${item.keywords}`, query)) }))
      .filter((entry) => entry.score > 0)
      .sort((a, b) => b.score - a.score)
      .slice(0, 24)
      .map((entry) => entry.item)
    : all.slice(0, 20);
  commandPaletteState.items = matched;
  commandPaletteState.itemNodes = [];
  commandPaletteState.activeIndex = matched.length ? Math.min(commandPaletteState.activeIndex, matched.length - 1) : 0;
  if (!matched.length) {
    replaceBatch(list, [element("li", "command-empty", "未找到匹配的命令、文件或规则")]);
    return;
  }
  const nodes = [];
  let lastGroup = null;
  matched.forEach((item, idx) => {
    if (item.group !== lastGroup) {
      const header = element("li", "command-item-group", item.group);
      header.setAttribute("role", "presentation");
      nodes.push(header);
      lastGroup = item.group;
    }
    const li = element("li", "command-item");
    li.setAttribute("role", "option");
    const active = idx === commandPaletteState.activeIndex;
    li.dataset.active = String(active);
    li.setAttribute("aria-selected", String(active));
    li.append(
      element("span", "command-item-label", item.label),
      element("span", "command-item-meta tabular-num", item.meta)
    );
    li.addEventListener("mouseenter", () => setCommandActiveIndex(idx, false));
    li.addEventListener("click", () => executeCommandItem(idx));
    commandPaletteState.itemNodes.push(li);
    nodes.push(li);
  });
  replaceBatch(list, nodes);
}
function setCommandActiveIndex(index, scroll = true) {
  const itemNodes = commandPaletteState.itemNodes || [];
  const count = commandPaletteState.items.length;
  if (!count || !itemNodes.length) return;
  const next = (index + count) % count;
  commandPaletteState.activeIndex = next;
  for (let i = 0; i < itemNodes.length; i++) {
    const active = i === next;
    itemNodes[i].dataset.active = String(active);
    itemNodes[i].setAttribute("aria-selected", String(active));
    if (active && scroll) itemNodes[i].scrollIntoView?.({ block: "nearest" });
  }
}
function closeCommandPalette() {
  const dialog = $("command-palette");
  if (dialog?.open) dialog.close();
}
function executeCommandItem(index) {
  const item = commandPaletteState.items[index];
  if (!item) return;
  closeCommandPalette();
  item.run();
}
function openCommandPalette(trigger = document.activeElement) {
  const dialog = $("command-palette");
  const input = $("command-palette-input");
  if (!dialog || !input || typeof dialog.showModal !== "function") return;
  if (dialog.open) {
    closeCommandPalette();
    return;
  }
  state.commandReturnFocus = trigger;
  input.value = "";
  commandPaletteState.activeIndex = 0;
  renderCommandPaletteList();
  dialog.showModal();
  input.focus?.();
}

function wireDialogBackdropClose(dialogId, onClose) {
  const dialog = $(dialogId);
  if (!dialog) return;
  dialog.addEventListener("click", (event) => {
    if (event.target !== dialog || typeof dialog.getBoundingClientRect !== "function") return;
    const rect = dialog.getBoundingClientRect();
    if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) {
      if (typeof onClose === "function") onClose();
      else dialog.close();
    }
  });
}

function isEditableTarget(target) {
  if (!target) return false;
  const tag = String(target.tagName || "").toUpperCase();
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
  return Boolean(target.isContentEditable);
}
function isAnyDialogOpen() {
  return Boolean($("upload-dialog")?.open || $("detail-dialog")?.open || $("command-palette")?.open);
}
function stepTableSelection(bodyId, idKey, stateKey, delta) {
  const body = $(bodyId);
  if (!body) return;
  const rows = Array.from(body.children).filter((row) => row.dataset?.[idKey]);
  if (!rows.length) return;
  const currentIdx = rows.findIndex((row) => row.dataset[idKey] === state[stateKey]);
  let nextIdx;
  if (currentIdx === -1) nextIdx = delta > 0 ? 0 : rows.length - 1;
  else nextIdx = Math.max(0, Math.min(rows.length - 1, currentIdx + delta));
  state[stateKey] = rows[nextIdx].dataset[idKey];
  if (stateKey === "selectedFileId") syncSelectedFileRows();
  else syncSelectedMemoryRows();
  rows[nextIdx].scrollIntoView?.({ block: "nearest" });
}
function focusWorkspaceSearch() {
  const map = {
    files: "search",
    memories: "memories-search",
    review: "review-search",
    structure: "schema-group-search",
    taxonomy: "taxonomy-search"
  };
  const input = $(map[state.workspace] || "search");
  if (input && typeof input.focus === "function") {
    input.focus();
    input.select?.();
  }
}

function wireGlobalDropOverlay() {
  if (!isRealDom() || typeof window === "undefined") return;
  const overlay = $("global-drop-overlay");
  if (!overlay) return;
  let dragDepth = 0;
  const hasFiles = (event) => {
    const types = event.dataTransfer?.types;
    if (!types) return false;
    return Array.from(types).includes("Files");
  };
  const hideOverlay = () => {
    dragDepth = 0;
    overlay.classList.add("hidden");
    overlay.setAttribute("aria-hidden", "true");
  };
  window.addEventListener("dragenter", (event) => {
    if (!hasFiles(event) || state.busy) return;
    dragDepth += 1;
    if (!$("upload-dialog")?.open) {
      overlay.classList.remove("hidden");
      overlay.setAttribute("aria-hidden", "false");
    }
  });
  window.addEventListener("dragover", (event) => {
    if (hasFiles(event)) event.preventDefault();
  });
  window.addEventListener("dragleave", () => {
    dragDepth = Math.max(0, dragDepth - 1);
    if (dragDepth === 0) hideOverlay();
  });
  window.addEventListener("drop", (event) => {
    const files = event.dataTransfer?.files;
    hideOverlay();
    if (!files || !files.length || state.busy) return;
    const inDropZone = typeof event.target?.closest === "function" && Boolean(event.target.closest("#drop-zone"));
    if (inDropZone) return;
    event.preventDefault();
    openUploadDialog();
    addFiles(files);
  });
  window.addEventListener("dragend", hideOverlay);
  window.addEventListener("blur", hideOverlay);
}

const reviewSplitStorageKey = "datlab.reviewSplit";
function applyReviewSplit(pct, persist = true) {
  const clamped = Math.max(28, Math.min(72, Math.round(pct * 10) / 10));
  const resizer = $("review-split-resizer");
  const split = resizer?.parentElement || (typeof document.querySelector === "function" ? document.querySelector(".review-workbench-split") : null);
  if (split?.style) split.style.setProperty("--review-split-left", `${clamped}%`);
  if (resizer) {
    resizer.setAttribute("aria-valuenow", String(Math.round(clamped)));
    resizer.setAttribute("aria-valuemin", "28");
    resizer.setAttribute("aria-valuemax", "72");
  }
  if (persist) {
    try {
      localStorage.setItem(reviewSplitStorageKey, String(clamped));
    } catch {
    }
  }
  return clamped;
}
function wireReviewSplitResizer() {
  if (!isRealDom()) return;
  const resizer = $("review-split-resizer");
  if (!resizer) return;
  let currentPct = 50;
  try {
    const stored = Number(localStorage.getItem(reviewSplitStorageKey));
    if (Number.isFinite(stored) && stored >= 28 && stored <= 72) currentPct = stored;
  } catch {
  }
  currentPct = applyReviewSplit(currentPct, false);
  let dragging = false;
  let activePointerId = null;
  resizer.addEventListener("pointerdown", (event) => {
    if (event.button !== 0) return;
    event.preventDefault();
    dragging = true;
    activePointerId = event.pointerId;
    resizer.setPointerCapture?.(event.pointerId);
    resizer.classList.add("is-dragging");
  });
  resizer.addEventListener("pointermove", (event) => {
    if (!dragging) return;
    const split = resizer.parentElement;
    const rect = split?.getBoundingClientRect?.();
    if (!rect || rect.width <= 0) return;
    currentPct = applyReviewSplit((event.clientX - rect.left) / rect.width * 100, true);
  });
  const endDrag = () => {
    if (!dragging) return;
    dragging = false;
    resizer.classList.remove("is-dragging");
    if (activePointerId !== null) {
      try {
        resizer.releasePointerCapture?.(activePointerId);
      } catch {
      }
      activePointerId = null;
    }
  };
  resizer.addEventListener("pointerup", endDrag);
  resizer.addEventListener("pointercancel", endDrag);
  resizer.addEventListener("dblclick", () => {
    currentPct = applyReviewSplit(50, true);
  });
  resizer.addEventListener("keydown", (event) => {
    const step = event.shiftKey ? 1 : 3;
    if (event.key === "ArrowLeft") {
      event.preventDefault();
      currentPct = applyReviewSplit(currentPct - step, true);
    } else if (event.key === "ArrowRight") {
      event.preventDefault();
      currentPct = applyReviewSplit(currentPct + step, true);
    } else if (event.key === "Home") {
      event.preventDefault();
      currentPct = applyReviewSplit(50, true);
    }
  });
}

let memoriesSearchTimer;
function scheduleMemoriesSearch() {
  clearTimeout(memoriesSearchTimer);
  memoriesSearchTimer = setTimeout(() => loadMemories(false, { entering: false }), 220);
}
let reviewSearchTimer;
function scheduleReviewSearch() {
  clearTimeout(reviewSearchTimer);
  reviewSearchTimer = setTimeout(() => loadReviewQueue({ entering: false }), 220);
}

wireWorkspaceTabs();
initTheme();
$("theme-toggle")?.addEventListener("click", cycleTheme);
$("next-step-action")?.addEventListener("click", (event) => {
  const kind = $("next-step")?.dataset?.kind || state.nextStep?.kind;
  if (kind === "upload") openUploadDialog(event.currentTarget);
  else if (kind === "review") switchWorkspace("review");
  else if (kind === "export") switchWorkspace("export");
  else if (kind === "auth") $("open-authentication")?.click();
});
$("export-go-review")?.addEventListener("click", () => switchWorkspace("review"));
$("open-command-palette")?.addEventListener("click", (event) => openCommandPalette(event.currentTarget));
$("command-palette-input")?.addEventListener("input", () => {
  commandPaletteState.activeIndex = 0;
  renderCommandPaletteList();
});
$("command-palette-input")?.addEventListener("keydown", (event) => {
  if (event.key === "ArrowDown") {
    event.preventDefault();
    setCommandActiveIndex(commandPaletteState.activeIndex + 1, true);
  } else if (event.key === "ArrowUp") {
    event.preventDefault();
    setCommandActiveIndex(commandPaletteState.activeIndex - 1, true);
  } else if (event.key === "Enter") {
    event.preventDefault();
    executeCommandItem(commandPaletteState.activeIndex);
  } else if (event.key === "Escape") {
    event.preventDefault();
    closeCommandPalette();
  }
});
$("command-palette")?.addEventListener("close", (event) => restoreFocus(state.commandReturnFocus, event.target));
wireDialogBackdropClose("command-palette", closeCommandPalette);

document.addEventListener("keydown", (event) => {
  if ((event.metaKey || event.ctrlKey) && !event.altKey && String(event.key || "").toLowerCase() === "k") {
    event.preventDefault();
    openCommandPalette(document.activeElement);
    return;
  }
  if (event.metaKey || event.ctrlKey || event.altKey) return;
  if (isAnyDialogOpen() || isEditableTarget(event.target)) return;
  if (event.key === "/") {
    event.preventDefault();
    focusWorkspaceSearch();
    return;
  }
  if (event.key === "j" || event.key === "k") {
    const delta = event.key === "j" ? 1 : -1;
    if (state.workspace === "files") {
      event.preventDefault();
      stepTableSelection("results-body", "fileId", "selectedFileId", delta);
    } else if (state.workspace === "memories") {
      event.preventDefault();
      stepTableSelection("memories-body", "memoryId", "selectedMemoryId", delta);
    } else if (state.workspace === "review" && state.reviewTargets.length) {
      event.preventDefault();
      selectReviewTarget(state.reviewSelectedIndex + delta);
    }
    return;
  }
  if ((event.key === "[" || event.key === "]") && state.workspace === "review" && state.reviewTargets.length) {
    event.preventDefault();
    selectReviewTarget(state.reviewSelectedIndex + (event.key === "]" ? 1 : -1));
    return;
  }
  if (event.key === "a" && state.workspace === "review" && state.reviewTargets.length) {
    const firstCard = $("review-clauses-body")?.children?.[0];
    const confirmBtn = firstCard?.querySelector?.(".clause-actions .button-primary");
    if (confirmBtn && !confirmBtn.disabled) {
      event.preventDefault();
      confirmBtn.click();
    }
    return;
  }
  if (event.key === "Enter") {
    const tag = String(event.target?.tagName || "").toUpperCase();
    if (["BUTTON", "A", "SUMMARY", "SELECT", "INPUT", "TEXTAREA"].includes(tag)) return;
    if (state.workspace === "files" && state.selectedFileId) {
      event.preventDefault();
      showDetails(state.selectedFileId);
    } else if (state.workspace === "memories" && state.selectedMemoryId) {
      event.preventDefault();
      showMemoryDetail(state.selectedMemoryId);
    }
  }
});

$("review-targets-strip")?.addEventListener("keydown", (event) => {
  const count = state.reviewTargets.length;
  if (!count) return;
  let next = null;
  if (event.key === "ArrowRight" || event.key === "ArrowDown") next = (state.reviewSelectedIndex + 1) % count;
  else if (event.key === "ArrowLeft" || event.key === "ArrowUp") next = (state.reviewSelectedIndex + count - 1) % count;
  else if (event.key === "Home") next = 0;
  else if (event.key === "End") next = count - 1;
  if (next !== null) {
    event.preventDefault();
    selectReviewTarget(next);
    $("review-targets-strip").children[next]?.focus?.();
  }
});

wireGlobalDropOverlay();
wireReviewSplitResizer();

$("refresh-schemas").addEventListener("click", loadSchemaGroups);
$("schema-group-search").addEventListener("input", renderSchemaGroups);
$("schema-files-more").addEventListener("click", () => loadSchemaFiles(true));
$("refresh-taxonomy").addEventListener("click", () => {
  const tasks = [loadTaxonomy(), loadTaxonomyFiles()];
  if (isWorkbenchEnabled()) tasks.push(loadRuleOverrides());
  return Promise.all(tasks);
});
$("taxonomy-search").addEventListener("input", renderTaxonomy);
$("taxonomy-axis").addEventListener("change", renderTaxonomy);
$("taxonomy-file-select").addEventListener("change", (event) => inspectTaxonomyFile(event.target.value));
$("taxonomy-files-more").addEventListener("click", () => loadTaxonomyFiles(true));
$("refresh-memories").addEventListener("click", () => loadMemories(false));
$("memories-more").addEventListener("click", () => loadMemories(true));
$("memories-search").addEventListener("input", scheduleMemoriesSearch);
$("memories-format").addEventListener("change", () => {
  updateMemoriesFilterMoreCount();
  return loadMemories(false);
});
$("memories-parent-filter").addEventListener("change", () => {
  const val = $("memories-parent-filter").value;
  state.memoriesParentId = val === "all" ? "" : val;
  state.memoriesParentName = "";
  updateMemoriesFilterMoreCount();
  loadMemories(false);
});
$("memories-review-filter").addEventListener("change", () => loadMemories(false));
$("clear-memories-parent").addEventListener("click", () => {
  state.memoriesParentId = "";
  state.memoriesParentName = "";
  $("memories-parent-filter").value = "all";
  updateMemoriesFilterMoreCount();
  loadMemories(false);
});
$("induce-schema-button")?.addEventListener("click", () => triggerSchemaInduction("taxonomy-induce-feedback"));
$("review-induce-schema")?.addEventListener("click", () => {
  const menu = $("review-more-menu");
  if (menu) menu.open = false;
  return triggerSchemaInduction("review-feedback");
});
$("refresh-review").addEventListener("click", () => loadReviewQueue());
$("review-search").addEventListener("input", scheduleReviewSearch);
$("review-status-filter").addEventListener("change", () => loadReviewQueue());
$("review-certainty-filter").addEventListener("change", () => {
  updateReviewFilterMoreCount();
  return loadReviewQueue();
});
$("review-target-filter").addEventListener("change", () => {
  updateReviewFilterMoreCount();
  return loadReviewQueue();
});
$("clear-review-group").addEventListener("click", () => {
  state.reviewActiveGroup = null;
  loadReviewQueue();
});
$("submit-batch-review").addEventListener("click", submitBatchReview);
$("review-prev-target").addEventListener("click", () => selectReviewTarget(state.reviewSelectedIndex - 1));
$("review-next-target").addEventListener("click", () => selectReviewTarget(state.reviewSelectedIndex + 1));
$("review-show-certain").addEventListener("change", () => selectReviewTarget(state.reviewSelectedIndex));
$("refresh-overrides").addEventListener("click", loadRuleOverrides);
$("override-axis").addEventListener("change", populateOverrideCodes);
$("create-override-button").addEventListener("click", createRuleOverride);
$("refresh-export").addEventListener("click", loadExportWorkspace);
$("download-manifest-jsonl").addEventListener("click", () => {
  const inc = $("export-include-memories").checked !== false;
  return triggerAuthenticatedDownload(`/exports/manifest?format=jsonl&include_memories=${inc}`, "dat-lab-manifest.jsonl", "export-feedback");
});
$("download-manifest-json").addEventListener("click", () => {
  const inc = $("export-include-memories").checked !== false;
  return triggerAuthenticatedDownload(`/exports/manifest?format=json&include_memories=${inc}`, "dat-lab-manifest.json", "export-feedback");
});
$("download-restored-package").addEventListener("click", () => {
  const inc = $("export-include-memories").checked !== false;
  return triggerAuthenticatedDownload(`/exports/package?include_memories=${inc}`, "dat-lab-restored-package.zip", "export-feedback");
});
$("directory-input").addEventListener("change", async (event) => {
  const files = Array.from(event.target.files);
  event.target.value = "";
  const mapping = files.find((file) => file.name === "conversation_asset_file_names.json");
  if (mapping) {
    try {
      await importMapping(mapping);
    } catch (error) {
      uploadMessage(error.message, true);
      return;
    }
  }
  addFiles(files, true);
});
$("mapping-input").addEventListener("change", async (event) => {
  try {
    if (event.target.files[0]) {
      await importMapping(event.target.files[0]);
      uploadMessage("");
    }
  } catch (error) {
    uploadMessage(error.message, true);
  } finally {
    event.target.value = "";
  }
});
for (const id of ["pause-upload", "pause-upload-compact"]) $(id).addEventListener("click", () => {
  state.pauseRequested = true;
  renderQueue();
  flushProgressUpdate();
});
$("forget-sessions").addEventListener("click", () => {
  if (state.busy) return;
  try {
    localStorage.removeItem(sessionStorageKey);
  } catch {
  }
  uploadMessage("已清除本机续传记录。服务器上的会话与已保存原件仍可保留。");
});
$("file-input").addEventListener("change", (event) => {
  addFiles(event.target.files);
  event.target.value = "";
});
for (const event of ["dragenter", "dragover"])
  $("drop-zone").addEventListener(event, (e) => {
    e.preventDefault();
    if (!state.busy) $("drop-zone").classList.add("dragging");
  });
for (const event of ["dragleave", "drop"])
  $("drop-zone").addEventListener(event, (e) => {
    e.preventDefault();
    $("drop-zone").classList.remove("dragging");
  });
$("drop-zone").addEventListener(
  "drop",
  (event) => addFiles(event.dataTransfer.files)
);
document.addEventListener("dragover", (event) => event.preventDefault());
document.addEventListener("drop", (event) => event.preventDefault());
$("clear-selection").addEventListener("click", () => {
  if (!state.busy) {
    state.queue = [];
    renderQueue();
  }
});
$("upload-button").addEventListener("click", upload);
$("refresh-button").addEventListener("click", async () => {
  if (!state.limits) await loadConfiguration();
  await loadRecords();
});
$("load-more").addEventListener("click", () => loadRecords(true));
$("search").addEventListener("input", scheduleRecordSearch);
$("type-filter").addEventListener("change", applyRecordTypeFilter);
$("topic-filter").addEventListener("change", applyRecordTypeFilter);
$("open-upload").addEventListener("click", (event) => openUploadDialog(event.currentTarget));
$("open-upload-progress").addEventListener("click", (event) => openUploadDialog(event.currentTarget));
$("open-authentication").addEventListener("click", (event) => {
  openUploadDialog(event.currentTarget);
  $("api-token").focus();
});
$("apply-api-token").addEventListener("click", applyApiToken);
$("api-token").addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    applyApiToken();
  }
});
$("close-upload").addEventListener("click", closeUploadDialog);
$("upload-dialog").addEventListener("close", (event) => restoreFocus(state.uploadReturnFocus, event.target));
wireDialogBackdropClose("upload-dialog", closeUploadDialog);
$("detail-dialog").addEventListener("close", (event) => {
  if (event.target.open) return;
  ++state.detailToken;
  abortSlot("detail");
  state.disposeDetailPreview?.();
  state.disposeDetailPreview = null;
  restoreFocus(state.detailReturnFocus, event.target);
});
$("dismiss-errors").addEventListener("click", () => renderErrors([]));
$("close-dialog").addEventListener("click", () => $("detail-dialog").close());
wireDialogBackdropClose("detail-dialog");
window.addEventListener("beforeunload", (event) => {
  if (state.busy) {
    event.preventDefault();
    event.returnValue = "";
  }
});
window.addEventListener("pagehide", () => {
  state.disposeDetailPreview?.();
  state.disposeReviewPreview?.();
});
async function applyApiToken() {
  if (state.busy || $("apply-api-token").disabled) return;
  const token = $("api-token").value.trim();
  if (!token) {
    uploadMessage("请输入访问令牌。", true);
    return;
  }
  $("apply-api-token").disabled = true;
  uploadMessage("正在验证访问令牌…");
  try {
    await api("/files?limit=1", { headers: { Authorization: `Bearer ${token}` } });
    state.apiToken = token;
    renderQueue();
    updateFlowState();
    uploadMessage("访问令牌已验证。可以查看或上传文件。");
    await Promise.all([loadRecords(), switchWorkspace(state.workspace)]);
    if (isWorkbenchEnabled()) {
      refreshReviewBadge();
      if (state.flow.memories === null) refreshFlowCounts();
    }
    updateFlowState();
  } catch (error) {
    uploadMessage(error.message, true);
  } finally {
    $("apply-api-token").disabled = false;
  }
}
function loadConfiguration() {
  if (state.configurationRequest) return state.configurationRequest;
  state.configurationRequest = (async () => {
    $("upload-limits").textContent = "正在读取上传限制…";
    try {
      state.limits = await api("/config");
      applyWorkbenchCapabilities();
      $("topic-filter").classList.toggle("hidden", !state.limits.topic_classification);
      if (state.limits.topic_classification) {
        if (!isWorkbenchEnabled()) {
          $("taxonomy-heading").textContent = "主题分类与规则";
          $("taxonomy-note").textContent = "根据转译后的正文样本匹配主题规则。展开文件状态可查看分类和判断依据。";
        }
        for (const [code, label] of Object.entries(state.limits.topic_labels || {})) {
          if (code === "OTHER" || Array.from($("topic-filter").options).some(option => option.value === code)) continue;
          const option = element("option", "", label);
          option.value = code;
          $("topic-filter").append(option);
        }
      }
      populateOverrideCodes();
      $("upload-limits").textContent = `单文件 ${state.limits.max_file_bytes ? formatBytes(state.limits.max_file_bytes) : "不限大小"}${state.limits.resumable_uploads ? " · 支持断点续传" : ""}`;
      for (const id of ["authentication", "open-authentication"]) $(id).classList.toggle("hidden", !state.limits.authentication_required);
      renderQueue();
    } catch (error) {
      $("upload-limits").textContent = "无法读取上传设置";
      uploadMessage(`${error.message} 可点击文件区的“刷新”重试。`, true);
    } finally {
      state.configurationRequest = null;
    }
  })();
  return state.configurationRequest;
}
async function initialize() {
  const mode = rememberedWorkspace();
  await switchWorkspace(mode, { load: false });
  state.initialized = true;
  await Promise.all([loadConfiguration(), api("/health").catch(() => {})]);
  if (state.limits?.authentication_required) {
    $("empty-title").textContent = "输入访问令牌后查看文件";
    $("empty-copy").textContent = "点击“访问令牌”完成验证。";
    $("showing-count").textContent = "等待验证";
    $("schema-groups-status").textContent = "验证访问令牌后可查看结构分组。";
    $("taxonomy-status").textContent = "验证访问令牌后可查看分类规则。";
    updateFlowState();
    return;
  }
  await Promise.all([switchWorkspace(mode), loadRecords(), isWorkbenchEnabled() ? refreshReviewBadge() : Promise.resolve()]);
  if (isWorkbenchEnabled() && state.flow.memories === null) await refreshFlowCounts();
  updateFlowState();
}
initialize();
