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
  selectedRule: null,
  detailReturnFocus: null,
  uploadReturnFocus: null,
  nameMap: /* @__PURE__ */ Object.create(null),
  pauseRequested: false,
  progress: /* @__PURE__ */ new Map(),
  transferred: 0,
  active: /* @__PURE__ */ new Map(),
  transferTotal: 0,
  queueOccurrence: /* @__PURE__ */ new WeakMap(),
  workspace: "files",
  schemaGroups: [],
  schemaGroup: null,
  schemaFiles: [],
  schemaFilesTotal: 0,
  schemaFileId: null,
  schemaGroupsRequest: 0,
  schemaFilesRequest: 0,
  schemaDetailRequest: 0,
  taxonomy: null,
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
  exportRequest: 0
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
function notice(id, text, error = false) {
  $(id).textContent = text;
  $(id).className = `notice${error ? " error" : ""}${text ? "" : " hidden"}`;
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
    const response = await fetch(applicationUrl(path), {
      ...init,
      headers: { ...authHeaders(), ...init.headers },
      signal: init.signal || AbortSignal.timeout(timeout)
    });
    if (!response.ok) throw responseError(response.status, await response.json().catch(() => null));
    connection(true);
    return response;
  } catch (error) {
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
  list.replaceChildren();
  state.queue.slice(0, 100).forEach((file, index) => {
    const item = element("li");
    const label = element("div", "queue-file", file.webkitRelativePath || file.name);
    label.append(element("span", "queue-size", formatBytes(file.size)));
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
    list.append(item);
  });
  if (state.queue.length > 100) list.append(element("li", "queue-more", `另有 ${state.queue.length - 100} 个文件；为保持流畅，仅预览前 100 个。`));
  $("selection").classList.toggle("hidden", !state.queue.length);
  const valid = state.queue.filter((f) => !queueError(f));
  if (!state.busy) $("compact-upload-status").textContent = state.queue.length ? `${state.queue.length} 个文件待上传 / 续传` : "没有待上传文件";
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
    $(id).replaceChildren(...visible.map(({ original_name, error_message }) => element("li", "", `${original_name}：${error_message}`)));
    if (visible.length < errors.length) $(id).append(element("li", "", `另有 ${errors.length - visible.length} 个文件需处理。`));
  }
  $("upload-error-list").classList.toggle("hidden", !errors.length);
  $("batch-errors").classList.toggle("hidden", !errors.length);
}
function updateProgress() {
  const bytes = state.transferred;
  const percent = state.transferTotal ? Math.min(100, Math.round(bytes / state.transferTotal * 100)) : 0;
  $("progress-bar").value = percent;
  $("progress-label").textContent = `${state.pauseRequested ? "正在暂停" : "上传中"} · ${percent}% · ${formatBytes(bytes)} / ${formatBytes(state.transferTotal)}`;
  $("compact-upload-status").textContent = state.busy ? `${state.pauseRequested ? "正在暂停" : "上传中"} ${percent}% · ${state.active.size} 个文件处理中` : state.queue.length ? `${state.queue.length} 个文件待上传 / 续传` : "没有待上传文件";
  $("active-uploads").replaceChildren(...[...state.active].map(([file, status]) => element("li", "", `${file.name} · ${status}`)));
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
  updateProgress();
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
    updateProgress();
    renderQueue();
  }
  if (saved.size) {
    await loadRecords();
    if (state.workspace === "structure") await loadSchemaGroups();
    if (state.workspace === "taxonomy") await loadTaxonomyFiles();
    if (state.workspace === "memories") await loadMemories();
    if (state.workspace === "review") await loadReviewQueue();
    if (state.workspace === "export") await loadExportWorkspace();
    if (isWorkbenchEnabled()) refreshReviewBadge();
  }
}
function isWorkbenchEnabled() {
  return state.limits?.memory_workbench === true;
}
function badge(file) {
  let group = "";
  if (["pdf", "json", "xml", "html", "sqlite", "docx", "xlsx", "pptx"].includes(file.detected_type))
    group = "document";
  if (["zip", "gzip", "bzip2", "xz", "zlib", "7z", "rar", "tar"].includes(
    file.detected_type
  ))
    group = "archive";
  if (["mp3", "mp4", "wav", "flac", "ogg", "webm", "mov", "mkv", "avi"].includes(file.detected_type))
    group = "media";
  if (file.confidence === "unknown") group = "unknown";
  return element(
    "span",
    `type-badge ${group}`,
    file.detected_type.toUpperCase() + (file.confidence === "heuristic" ? " ≈" : "")
  );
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
  $("results-body").replaceChildren();
  for (const file of visible) {
    const row = element("tr");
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
    row.append(name, detected, element("td", "", formatBytes(file.file_size)), status, action);
    $("results-body").append(row);
  }
  $("table-wrapper").classList.toggle("hidden", !visible.length);
  $("empty-state").classList.toggle("hidden", !!visible.length);
  const filtered = !!filter.query || filter.type !== "all" || filter.topic !== "all";
  $("empty-title").textContent = filtered ? (serverFilters ? "没有匹配的文件" : "已加载文件中无匹配") : "还没有文件";
  $("empty-copy").textContent = filtered ? (serverFilters ? "换一个名称或格式再试。" : "可加载更多文件，或更换名称和格式。") : "点击右上角“上传文件”开始。";
  $("showing-count").textContent = serverFilters ? `已显示 ${state.records.length} / ${state.total} 个${filtered ? "匹配文件" : "文件"}` : `已加载 ${state.records.length} / 全部 ${state.total}，当前筛选显示 ${visible.length}`;
  $("load-more").classList.toggle("hidden", state.records.length >= state.total);
}
async function loadRecords(append = false) {
  const token = ++state.recordsRequest, filter = fileFilter(), serverFilters = supportsServerFileFilters();
  const filterKey = serverFilters ? JSON.stringify(filter) : "local";
  append = append && state.recordsFilter === filterKey;
  state.loading = true;
  $("refresh-button").disabled = true;
  $("load-more").disabled = true;
  $("list-error").classList.add("hidden");
  try {
    const params = `limit=100&offset=${append ? state.records.length : 0}${serverFilters && filter.query ? `&q=${encodeURIComponent(filter.query)}` : ""}${serverFilters && filter.type !== "all" ? `&type=${encodeURIComponent(filter.type)}` : ""}${filter.topic !== "all" ? `&topic=${encodeURIComponent(filter.topic)}` : ""}${isWorkbenchEnabled() ? "&include_workbench=true" : ""}`;
    const data = await api(`/files?${params}`);
    if (token !== state.recordsRequest || (serverFilters && JSON.stringify(filter) !== JSON.stringify(fileFilter()))) return;
    state.records = append ? [...state.records, ...data.files] : data.files;
    state.recordsFilter = filterKey;
    state.total = data.total;
    $("record-count").textContent = data.total;
    const select = $("type-filter");
    for (const type of new Set(state.records.map((file) => file.detected_type))) {
      if (!Array.from(select.options || []).some((option) => option.value === type)) {
        const option = element("option", "", type.toUpperCase());
        option.value = type;
        select.append(option);
      }
    }
    renderRecords();
  } catch (error) {
    if (token !== state.recordsRequest) return;
    $("list-error").textContent = `${error.message} 点击“刷新”重试。`;
    $("list-error").classList.remove("hidden");
    if (!state.records.length) {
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
  searchTimer = setTimeout(() => loadRecords(), 250);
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
    for (const h of headers) {
      const th = element("th");
      appendHighlightedText(th, h == null ? "" : String(h), terms);
      tr.append(th);
    }
    thead.append(tr);
    table.append(thead);
  }
  const tbody = element("tbody");
  for (const row of rows || []) {
    const tr = element("tr");
    const cells = Array.isArray(row) ? row : [row];
    for (const cell of cells) {
      const td = element("td");
      appendHighlightedText(td, cell == null ? "" : String(cell), terms);
      tr.append(td);
    }
    tbody.append(tr);
  }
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
    list.append(card);
  }
  return list;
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
    for (const block of sp.blocks || []) {
      const bType = block?.type || "paragraph";
      const node = element(bType === "heading" ? "h4" : "p", bType === "heading" ? "doc-heading" : "doc-paragraph");
      appendHighlightedText(node, block?.text ?? "", terms);
      blocksWrap.append(node);
    }
    if (!sp.blocks?.length && sp.text) {
      const p = element("p", "doc-paragraph");
      appendHighlightedText(p, sp.text, terms);
      blocksWrap.append(p);
    }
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
      const meta = element("p", "workspace-status");
      const sheetHost = element("div");
      const showSheet = (idx) => {
        const sheet = sheets[idx] || sheets[0];
        for (let i = 0; i < tabs.children.length; i++) tabs.children[i].setAttribute("aria-selected", String(i === idx));
        meta.textContent = `工作表：${sheet.name || `Sheet ${idx + 1}`} · 共 ${sheet.total_rows ?? sheet.rows?.length ?? 0} 行 × ${sheet.total_cols ?? sheet.headers?.length ?? 0} 列`;
        sheetHost.replaceChildren(buildPreviewTable(sheet.headers || [], sheet.rows || [], terms));
      };
      sheets.forEach((sheet, idx) => {
        const btn = element("button", "rich-tab-btn", sheet.name || `Sheet ${idx + 1}`);
        btn.type = "button";
        btn.setAttribute("aria-selected", String(idx === 0));
        btn.addEventListener("click", () => showSheet(idx));
        tabs.append(btn);
      });
      root.append(tabs, meta, sheetHost);
      showSheet(0);
    }
  } else if (kind === "presentation") {
    const slides = Array.isArray(sp.slides) ? sp.slides : [];
    if (!slides.length) {
      root.append(element("p", "workspace-status", "未提取到幻灯片内容。"));
    } else {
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
        root.append(card);
      }
    }
  } else if (kind === "pdf") {
    const tabs = element("div", "rich-preview-tabs");
    const pdfBtn = element("button", "rich-tab-btn", "PDF 页面预览");
    pdfBtn.type = "button";
    pdfBtn.setAttribute("aria-selected", "true");
    const ocrBtn = element("button", "rich-tab-btn", `提取 / OCR 文本 (${(sp.pages_preview || []).length} 页)`);
    ocrBtn.type = "button";
    ocrBtn.setAttribute("aria-selected", "false");
    tabs.append(pdfBtn, ocrBtn);
    const pdfHost = element("div");
    const ocrHost = element("div", "doc-blocks");
    ocrHost.hidden = true;
    for (const page of sp.pages_preview || []) {
      const card = element("article", "slide-card");
      card.append(element("strong", "", `第 ${page.page ?? "?"} 页${page.source ? ` · ${page.source}` : ""}`));
      const p = element("p", "doc-paragraph");
      appendHighlightedText(p, page.text || "", terms);
      card.append(p);
      ocrHost.append(card);
    }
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
    pdfBtn.addEventListener("click", () => {
      pdfBtn.setAttribute("aria-selected", "true");
      ocrBtn.setAttribute("aria-selected", "false");
      pdfHost.hidden = false;
      ocrHost.hidden = true;
    });
    ocrBtn.addEventListener("click", () => {
      pdfBtn.setAttribute("aria-selected", "false");
      ocrBtn.setAttribute("aria-selected", "true");
      pdfHost.hidden = true;
      ocrHost.hidden = false;
    });
    root.append(tabs, pdfHost, ocrHost);
    loadPdfFrame();
  } else if (kind === "image") {
    const imgHost = element("div");
    const metaPills = element("div", "pill-row");
    if (sp.subtype) metaPills.append(element("span", "pill", `图片子类型：${sp.subtype}`));
    if (sp.width && sp.height) metaPills.append(element("span", "pill", `${sp.width} × ${sp.height}`));
    if (sp.phash) metaPills.append(element("span", "pill mono", `pHash: ${sp.phash}`));
    if (sp.ocr_confidence != null) metaPills.append(element("span", "pill", `OCR 置信度：${sp.ocr_confidence}`));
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
    if (sp.item_count != null) info.append(element("span", "pill", `拆解记忆条目：${sp.item_count} 条`));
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
    for (const entry of entries) {
      const itemPath = String(entry?.path || entry?.name || entry || "");
      const depth = Math.max(0, itemPath.split("/").filter(Boolean).length - 1);
      const row = element("div", "archive-entry");
      const nameNode = element("span");
      appendHighlightedText(nameNode, `${"  ".repeat(depth)}${itemPath}`, terms);
      const sizeText = entry?.size != null ? `${formatBytes(entry.size)}${entry.compressed_size != null ? ` (压缩 ${formatBytes(entry.compressed_size)})` : ""}` : "";
      row.append(nameNode, element("span", "workspace-status", sizeText));
      tree.append(row);
    }
    root.append(tree);
  } else if (kind === "hex") {
    const stats = element("div", "pill-row");
    if (sp.entropy != null) stats.append(element("span", "pill", `信息熵：${sp.entropy}`));
    if (sp.printable_ratio != null) stats.append(element("span", "pill", `可打印比例：${Math.round(sp.printable_ratio * 100)}%`));
    if (sp.file_size != null) stats.append(element("span", "pill", `总大小：${formatBytes(sp.file_size)}`));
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
  const button = element("button", "button button-secondary", "预览原件");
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
async function showDetails(id, trigger = document.activeElement) {
  state.disposeDetailPreview?.();
  state.disposeDetailPreview = null;
  const token = ++state.detailToken;
  state.detailReturnFocus = trigger;
  $("detail-title").textContent = "文件详情";
  $("detail-body").replaceChildren(element("p", "dialog-message", "正在读取…"));
  if (!$("detail-dialog").open) $("detail-dialog").showModal();
  const isCurrent = () => token === state.detailToken && $("detail-dialog").open;
  const path = `/files/${encodeURIComponent(id)}`;
  try {
    const file = await api(isWorkbenchEnabled() ? `${path}?include_workbench=true` : path);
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
    for (const [label, suffix, fallback] of [["下载原件", "/download", file.original_name], ["按格式下载", "/download?name=detected", file.original_name], ["下载 Schema", "/schemas?download=1", `${id}.schema.json`]]) {
      actions.append(downloadLink(label, path + suffix, fallback, feedback));
    }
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
      analysisPanel.replaceChildren(element("p", "detail-notice", runAgain ? "正在重新分析…" : "正在读取分析…"));
      let hasAnalysis = false;
      try {
        const reading = runAgain ? await api(`${path}/reprocess`, { method: "POST" }) : await api(`${path}/analysis`);
        hasAnalysis = Boolean(reading?.analysis);
        if (isCurrent()) renderFileAnalysis(analysisPanel, file, reading);
      } catch (error) {
        if (isCurrent()) analysisPanel.replaceChildren(element("p", "detail-notice", `分析读取失败：${error.message}`));
      } finally {
        refresh.disabled = false;
        reprocess.disabled = false;
      }
      if (isWorkbenchEnabled() && isCurrent()) {
        try {
          const clauseData = await api(`${path}/clauses`);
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
        } catch {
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
    if (token === state.detailToken && $("detail-dialog").open) $("detail-body").replaceChildren(element("p", "dialog-message", error.message));
  }
}
const workspaceModes = ["files", "memories", "review", "structure", "taxonomy", "export"];
const legacyWorkspaceModes = ["files", "structure", "taxonomy"];
const workspacePreferenceKey = "dat-lab-workspace-v1";
function visibleWorkspaceModes() {
  return isWorkbenchEnabled() ? workspaceModes : legacyWorkspaceModes;
}
function applyWorkbenchCapabilities() {
  const enabled = isWorkbenchEnabled();
  for (const id of ["tab-memories", "tab-review", "tab-export", "rule-overrides-section", "induce-schema-button"]) {
    $(id)?.classList.toggle("hidden", !enabled);
  }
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
  if (state.workspace === "review" && mode !== "review") {
    state.disposeReviewPreview?.();
    state.disposeReviewPreview = null;
  }
  state.workspace = mode;
  for (const value of workspaceModes) {
    const selected = value === mode, tab = $(`tab-${value}`), panel = $(`workspace-${value}`);
    tab.setAttribute("aria-selected", String(selected));
    tab.tabIndex = selected ? 0 : -1;
    panel.hidden = !selected;
  }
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
  $("schema-group-list").replaceChildren();
  for (const group of groups) {
    const button = element("button", "schema-group");
    button.type = "button";
    button.dataset.groupKey = groupKey(group);
    const selected = state.schemaGroup && groupKey(group) === groupKey(state.schemaGroup);
    button.setAttribute("aria-pressed", String(!!selected));
    button.append(element("strong", "", (group.detected_types?.join(" / ") || group.detected_type || "unknown").toUpperCase()), element("span", "", `${group.file_count} 个`));
    button.addEventListener("click", () => selectSchemaGroup(group));
    $("schema-group-list").append(button);
  }
  if (!groups.length && state.schemaGroups.length) $("schema-group-list").append(element("p", "workspace-status", "没有匹配的结构分组，请更换关键词。"));
}
async function loadSchemaGroups() {
  const token = ++state.schemaGroupsRequest;
  $("schema-groups-status").textContent = "正在读取真实文件的结构分组…";
  $("refresh-schemas").disabled = true;
  try {
    const data = await api("/schemas");
    if (token !== state.schemaGroupsRequest || state.workspace !== "structure") return;
    state.schemaGroups = Array.isArray(data.schemas) ? data.schemas : [];
    $("schema-group-count").textContent = `${state.schemaGroups.length} 组`;
    $("schema-groups-status").textContent = state.schemaGroups.length ? "选择分组查看文件。" : "暂无可用的结构分组。文件分析完成后可刷新查看。";
    const previous = state.schemaGroup;
    const selected = state.schemaGroups.find((group) => previous && groupKey(group) === groupKey(previous)) || state.schemaGroups[0];
    renderSchemaGroups();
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
  $("schema-inspector").replaceChildren(element("p", "workspace-status", "正在加载关联文件…"));
  await loadSchemaFiles();
}
async function loadSchemaFiles(append = false) {
  const group = state.schemaGroup;
  if (!group) return;
  const token = ++state.schemaFilesRequest, key = groupKey(group);
  $("schema-files-status").textContent = "正在筛选关联文件…";
  $("schema-files-more").disabled = true;
  try {
    const fallback = group.schema_fingerprint ? `schema=${encodeURIComponent(group.schema_fingerprint)}` : `type=${encodeURIComponent(group.detected_type)}`;
    const filter = typeof group.filter_url === "string" && group.filter_url.startsWith("/files?") ? group.filter_url : `/files?${fallback}`;
    const data = await api(`${filter}&limit=100&offset=${append ? state.schemaFiles.length : 0}`);
    if (token !== state.schemaFilesRequest || state.workspace !== "structure" || !state.schemaGroup || groupKey(state.schemaGroup) !== key) return;
    state.schemaFiles = append ? [...state.schemaFiles, ...data.files] : data.files;
    state.schemaFilesTotal = data.total;
    $("schema-files-count").textContent = `${data.total} 个文件`;
    $("schema-files-status").textContent = `已显示 ${state.schemaFiles.length} / ${data.total} 个文件${group.schema_fingerprint ? "" : "（旧记录按格式分组）"}`;
    renderSchemaFiles();
    if (!append && state.schemaFiles.length) await inspectSchemaFile(state.schemaFiles.find((file) => file.id === state.schemaFileId) || state.schemaFiles[0]);
    if (!state.schemaFiles.length) $("schema-inspector").replaceChildren(element("p", "workspace-status", "这个分组暂时没有关联文件。请刷新分组。"));
  } catch (error) {
    if (token === state.schemaFilesRequest && state.workspace === "structure") {
      $("schema-files-status").textContent = `加载失败：${error.message} 重新选择分组可重试。`;
      if (!append) $("schema-inspector").replaceChildren(element("p", "workspace-status", "无法读取这个分组的文件。"));
    }
  } finally {
    if (token === state.schemaFilesRequest) $("schema-files-more").disabled = false;
  }
}
function renderSchemaFiles() {
  $("schema-file-list").replaceChildren();
  for (const file of state.schemaFiles) {
    const button = element("button", "schema-file");
    button.type = "button";
    button.dataset.fileId = file.id;
    button.setAttribute("aria-pressed", String(file.id === state.schemaFileId));
    button.append(element("span", "", file.original_name), element("small", "", `${formatBytes(file.file_size)} · ${file.detected_type}`));
    button.addEventListener("click", () => inspectSchemaFile(file));
    $("schema-file-list").append(button);
  }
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
  state.schemaFileId = file.id;
  for (const button of $("schema-file-list").children) button.setAttribute("aria-pressed", String(button.dataset.fileId === file.id));
  $("schema-inspector").replaceChildren(element("p", "workspace-status", "正在读取该文件的 Schema 与证据…"));
  try {
    const data = await api(`/files/${encodeURIComponent(file.id)}/schemas`);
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
function renderTaxonomy() {
  const query = $("taxonomy-search").value.trim().toLocaleLowerCase(), axis = $("taxonomy-axis").value;
  let entries = [];
  if (isWorkbenchEnabled()) {
    const topicCats = state.inducedSchemas?.topic?.categories || [];
    const taskCats = state.inducedSchemas?.task?.categories || [];
    entries = [
      ...topicCats.map((cat) => ({ kind: "topics", code: cat.code, rule: cat, key: `topics:${cat.code}` })),
      ...taskCats.map((cat) => ({ kind: "tasks", code: cat.code, rule: cat, key: `tasks:${cat.code}` }))
    ];
    renderInducedPassesSummary();
  } else {
    const taxonomy = state.taxonomy;
    if (!taxonomy) return;
    entries = ["topics", "tasks"].flatMap((kind) => Object.entries(taxonomy[kind] || {}).map(([code, rule]) => ({ kind, code, rule, key: `${kind}:${code}` })));
  }
  const visible = entries.filter(({ kind, code, rule }) => (axis === "all" || axis === kind) && `${code} ${JSON.stringify(rule)}`.toLocaleLowerCase().includes(query));
  if (!visible.some((entry) => entry.key === state.selectedRule)) state.selectedRule = visible[0]?.key || null;
  $("taxonomy-cards").replaceChildren();
  for (const { kind, code, rule, key } of visible) {
    const button = element("button", "taxonomy-rule");
    button.type = "button";
    button.dataset.ruleKey = key;
    button.setAttribute("aria-pressed", String(key === state.selectedRule));
    const countSuffix = rule.assigned_count != null ? ` · ${rule.assigned_count} 项` : "";
    button.append(element("span", "", rule.label_zh || code), element("span", "", `${kind === "topics" ? "主题" : "任务"}${countSuffix}`));
    button.addEventListener("click", () => {
      state.selectedRule = key;
      for (const item of $("taxonomy-cards").children) item.setAttribute("aria-pressed", String(item.dataset.ruleKey === key));
      renderTaxonomyRule(visible.find((entry) => entry.key === key));
    });
    $("taxonomy-cards").append(button);
  }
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
  $("taxonomy-status").textContent = isWorkbenchEnabled() ? "正在读取 3 轮程序筛选生成的 Schema…" : "正在读取设计 Schema 的分类词表…";
  $("refresh-taxonomy").disabled = true;
  try {
    if (isWorkbenchEnabled()) {
      const data = await api("/schemas/classification");
      if (token !== state.taxonomyRequest || state.workspace !== "taxonomy") return;
      state.inducedSchemas = { topic: data?.topic || null, task: data?.task || null };
      const ver = state.inducedSchemas.topic?.schema_version || state.inducedSchemas.task?.schema_version || "待生成";
      $("taxonomy-version").textContent = ver;
      populateOverrideCodes();
      renderTaxonomy();
    } else {
      const data = await api("/taxonomy");
      if (token !== state.taxonomyRequest || state.workspace !== "taxonomy") return;
      state.taxonomy = data;
      $("taxonomy-version").textContent = `v${data.reference?.version || "未声明"}`;
      renderTaxonomy();
    }
  } catch (error) {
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
  $("taxonomy-files-status").textContent = "正在读取已保存文件…";
  $("taxonomy-files-more").disabled = true;
  try {
    const data = await api(`/files?limit=100&offset=${append ? state.taxonomyFiles.length : 0}`);
    if (token !== state.taxonomyFilesRequest || state.workspace !== "taxonomy") return;
    const selected = $("taxonomy-file-select").value;
    state.taxonomyFiles = append ? [...state.taxonomyFiles, ...data.files] : data.files;
    state.taxonomyFilesTotal = data.total;
    const select = $("taxonomy-file-select");
    select.replaceChildren();
    for (const file2 of state.taxonomyFiles) {
      const option = element("option", "", file2.original_name);
      option.value = file2.id;
      select.append(option);
    }
    $("taxonomy-files-count").textContent = `${data.total} 个文件`;
    $("taxonomy-files-status").textContent = data.total ? `已显示 ${state.taxonomyFiles.length} / ${data.total} 个文件` : "还没有文件。";
    $("taxonomy-files-more").classList.toggle("hidden", state.taxonomyFiles.length >= data.total);
    const file = state.taxonomyFiles.find((item) => item.id === selected) || state.taxonomyFiles[0];
    if (file) {
      select.value = file.id;
      await inspectTaxonomyFile(file.id);
    } else {
      const option = element("option", "", "暂无文件");
      option.value = "";
      select.append(option);
      $("taxonomy-file-status").replaceChildren();
    }
  } catch (error) {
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
  $("taxonomy-file-status").replaceChildren(element("p", "workspace-status", "正在读取真实分类状态…"));
  try {
    const data = await api(`/files/${encodeURIComponent(id)}/analysis`);
    if (token !== state.taxonomyDetailRequest || state.workspace !== "taxonomy") return;
    renderTaxonomyFile(file, data.analysis);
  } catch (error) {
    if (token === state.taxonomyDetailRequest && state.workspace === "taxonomy") $("taxonomy-file-status").replaceChildren(element("p", "workspace-status", `读取失败：${error.message} 再次选择文件可重试。`));
  }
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
  }
  await switchWorkspace("memories");
}
function renderMemories() {
  const body = $("memories-body");
  body.replaceChildren();
  const hasParent = !!state.memoriesParentId;
  $("memories-parent-banner").classList.toggle("hidden", !hasParent);
  if (hasParent) $("memories-parent-label").textContent = `正在按来源文件筛选：${state.memoriesParentName || state.memoriesParentId}`;
  for (const item of state.memories) {
    const row = element("tr");
    const titleCell = element("td");
    const title = element("span", "filename-text", item.title || `条目 #${item.item_index ?? item.id}`);
    title.title = item.title || item.id;
    titleCell.append(title);
    if (item.text_excerpt) titleCell.append(element("span", "memory-excerpt", item.text_excerpt));

    const sourceCell = element("td");
    sourceCell.append(element("span", "type-badge document", sourceFormatLabels[item.source_format] || item.source_format || "JSON"));
    if (item.parent_original_name) sourceCell.append(element("span", "file-topic", item.parent_original_name));

    const sizeCell = element("td", "", `${item.turn_count ?? 0} 轮 · ${item.user_char_count ?? 0} 字`);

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
    body.append(row);
  }
  $("memories-table-wrapper").classList.toggle("hidden", !state.memories.length);
  $("memories-empty").classList.toggle("hidden", !!state.memories.length);
  $("memories-showing").textContent = `已显示 ${state.memories.length} / ${state.memoriesTotal} 条记忆`;
  $("memories-more").classList.toggle("hidden", state.memories.length >= state.memoriesTotal);
}
async function loadMemories(append = false) {
  const token = ++state.memoriesRequest;
  $("refresh-memories").disabled = true;
  $("memories-more").disabled = true;
  $("memories-error").classList.add("hidden");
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
    const data = await api(`/memories?${params}`);
    if (token !== state.memoriesRequest) return;
    const incoming = Array.isArray(data.items) ? data.items : [];
    state.memories = append ? [...state.memories, ...incoming] : incoming;
    state.memoriesTotal = data.total ?? state.memories.length;
    $("memories-count").textContent = state.memoriesTotal;
    const parentSelect = $("memories-parent-filter");
    for (const item of state.memories) {
      if (item.parent_file_id && !Array.from(parentSelect.options || []).some((opt) => opt.value === item.parent_file_id)) {
        const opt = element("option", "", item.parent_original_name || item.parent_file_id);
        opt.value = item.parent_file_id;
        parentSelect.append(opt);
      }
    }
    renderMemories();
  } catch (error) {
    if (token !== state.memoriesRequest) return;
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
  state.detailReturnFocus = trigger;
  $("detail-title").textContent = "记忆条目详情";
  $("detail-body").replaceChildren(element("p", "dialog-message", "正在读取记忆条目…"));
  if (!$("detail-dialog").open) $("detail-dialog").showModal();
  const isCurrent = () => token === state.detailToken && $("detail-dialog").open;
  try {
    const encoded = encodeURIComponent(itemId);
    const [item, clauseData] = await Promise.all([
      api(`/memories/${encoded}`),
      api(`/memories/${encoded}/clauses`).catch(() => ({ clauses: [] }))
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
    if (isCurrent()) $("detail-body").replaceChildren(element("p", "dialog-message", `读取失败：${error.message}`));
  }
}

function updateReviewPendingBadge(count) {
  const badgeNode = $("review-pending-badge");
  const numeric = Number(count) || 0;
  badgeNode.textContent = String(numeric);
  badgeNode.classList.toggle("hidden", numeric <= 0);
}
async function refreshReviewBadge() {
  if (!isWorkbenchEnabled()) return;
  try {
    const data = await api("/reviews/queue?limit=1&offset=0&status=pending");
    updateReviewPendingBadge(data.summary?.pending ?? data.total ?? 0);
  } catch {
  }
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
  host.replaceChildren();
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
    host.append(btn);
  }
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
async function submitClauseDecision(payload) {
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
  }));
  const overrideBtn = element("button", "button button-secondary", "改判");
  overrideBtn.type = "button";
  overrideBtn.addEventListener("click", () => {
    const parsed = parseOverrideValue(valueInput.value || valueSelect.value);
    if (parsed == null) {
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
    });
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
  }));
  actions.append(approveBtn, overrideBtn, unclassBtn);
  card.append(overrideForm, learnPanel, actions);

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
  for (let i = 0; i < $("review-targets-strip").children.length; i++) {
    $("review-targets-strip").children[i].setAttribute("aria-selected", String(i === clamped));
  }

  state.disposeReviewPreview?.();
  state.disposeReviewPreview = null;
  const previewToken = ++state.reviewPreviewToken;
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
      const full = await api(endpoint);
      if (!isCurrent()) return;
      const allClauses = full.clauses || [...(full.universal || []), ...(full.type_specific || [])];
      if (allClauses.length) {
        displayClauses = allClauses.map((c) => ({ ...c, target_type: target.target_type, target_id: target.target_id }));
      }
    } catch {
    }
  }
  for (const clause of displayClauses) clausesBody.append(buildReviewClauseCard(clause));

  const terms = extractEvidenceTerms(displayClauses);
  const previewBody = $("review-preview-body");
  previewBody.replaceChildren(element("p", "workspace-status", "正在加载安全还原预览…"));
  try {
    if (target.target_type === "memory_item") {
      const mem = await api(`/memories/${encodeURIComponent(target.target_id)}`);
      if (!isCurrent()) return;
      previewBody.replaceChildren(buildConversationCards(mem.preview?.messages || mem.messages || [], terms));
    } else {
      const rich = await api(`/files/${encodeURIComponent(target.target_id)}/rich-preview`);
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
    if (isCurrent()) previewBody.replaceChildren(element("p", "workspace-status", `预览加载失败：${error.message}`));
  }
}
function renderReviewTargets() {
  const targets = state.reviewTargets || [];
  $("review-empty").classList.toggle("hidden", targets.length > 0);
  $("review-workbench").classList.toggle("hidden", targets.length === 0);
  const strip = $("review-targets-strip");
  strip.replaceChildren();
  targets.forEach((target, idx) => {
    const chip = element("button", "review-target-chip");
    chip.type = "button";
    chip.setAttribute("role", "option");
    chip.setAttribute("aria-selected", String(idx === state.reviewSelectedIndex));
    chip.append(element("span", "", target.title), element("span", "count-badge", String(target.clauses.length)));
    chip.addEventListener("click", () => selectReviewTarget(idx));
    strip.append(chip);
  });
  if (targets.length) {
    selectReviewTarget(Math.min(state.reviewSelectedIndex, targets.length - 1));
  } else {
    state.disposeReviewPreview?.();
    state.disposeReviewPreview = null;
  }
}
async function loadReviewQueue() {
  const token = ++state.reviewRequest;
  $("refresh-review").disabled = true;
  try {
    if (isWorkbenchEnabled()) await loadInducedSchemas();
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
    const data = await api(`/reviews/queue?${params}`);
    if (token !== state.reviewRequest) return;
    state.reviewItems = Array.isArray(data.items) ? data.items : [];
    state.reviewGroups = Array.isArray(data.groups) ? data.groups : [];
    state.reviewSummary = data.summary || null;
    state.reviewTotal = data.total ?? state.reviewItems.length;
    state.reviewTargets = groupReviewTargets(state.reviewItems);
    $("review-total-count").textContent = state.reviewTotal;
    if (status === "pending" || data.summary?.pending != null) {
      updateReviewPendingBadge(data.summary?.pending ?? state.reviewTotal);
    }
    renderReviewGroups();
    renderReviewTargets();
  } catch (error) {
    if (token === state.reviewRequest) notice("review-feedback", `待审核队列加载失败：${error.message}`, true);
  } finally {
    if (token === state.reviewRequest) $("refresh-review").disabled = false;
  }
}

function populateOverrideCodes() {
  const axis = $("override-axis").value || "topic";
  const select = $("override-code");
  const current = select.value;
  select.replaceChildren();
  const choices = codeChoicesForAxis(axis);
  if (!choices.length) {
    const emptyOpt = element("option", "", "请先运行 3 轮筛选生成 Schema");
    emptyOpt.value = "";
    select.append(emptyOpt);
    return;
  }
  for (const [code, label] of choices) {
    const opt = element("option", "", label);
    opt.value = code;
    select.append(opt);
  }
  if (current && Array.from(select.options || []).some((opt) => opt.value === current)) select.value = current;
}
function renderRuleOverrides() {
  const list = $("overrides-list");
  list.replaceChildren();
  $("overrides-count").textContent = String(state.overrides.length);
  if (!state.overrides.length) {
    list.append(element("p", "workspace-status", "尚未添加本地规则补丁。"));
    return;
  }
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
    list.append(row);
  }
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
    const overrides = Array.isArray(overrideData.overrides) ? overrideData.overrides : Array.isArray(overrideData.items) ? overrideData.items : [];
    const activeOverrides = overrides.filter((o) => o.enabled !== false && o.enabled !== 0).length;
    const stats = [
      ["源文件总数", filesData.total ?? 0],
      ["拆解记忆条目", memData.total ?? 0],
      ["待审核条款", reviewData.summary?.pending ?? reviewData.total ?? 0],
      ["启用规则补丁", activeOverrides]
    ];
    const grid = $("export-summary-cards");
    grid.replaceChildren();
    for (const [label, value] of stats) {
      const card = element("div", "data-surface export-stat-card");
      card.append(element("span", "workspace-status", label), element("strong", "export-stat-value", String(value)));
      grid.append(card);
    }
    updateReviewPendingBadge(reviewData.summary?.pending ?? reviewData.total ?? 0);
  } finally {
    if (token === state.exportRequest) $("refresh-export").disabled = false;
  }
}

wireWorkspaceTabs();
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
$("memories-search").addEventListener("input", () => loadMemories(false));
$("memories-format").addEventListener("change", () => loadMemories(false));
$("memories-parent-filter").addEventListener("change", () => {
  const val = $("memories-parent-filter").value;
  state.memoriesParentId = val === "all" ? "" : val;
  state.memoriesParentName = "";
  loadMemories(false);
});
$("memories-review-filter").addEventListener("change", () => loadMemories(false));
$("clear-memories-parent").addEventListener("click", () => {
  state.memoriesParentId = "";
  state.memoriesParentName = "";
  $("memories-parent-filter").value = "all";
  loadMemories(false);
});
$("induce-schema-button")?.addEventListener("click", () => triggerSchemaInduction("taxonomy-induce-feedback"));
$("review-induce-schema")?.addEventListener("click", () => triggerSchemaInduction("review-feedback"));
$("refresh-review").addEventListener("click", loadReviewQueue);
$("review-search").addEventListener("input", loadReviewQueue);
$("review-status-filter").addEventListener("change", loadReviewQueue);
$("review-certainty-filter").addEventListener("change", loadReviewQueue);
$("review-target-filter").addEventListener("change", loadReviewQueue);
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
  updateProgress();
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
$("detail-dialog").addEventListener("close", (event) => {
  if (event.target.open) return;
  ++state.detailToken;
  state.disposeDetailPreview?.();
  state.disposeDetailPreview = null;
  restoreFocus(state.detailReturnFocus, event.target);
});
$("dismiss-errors").addEventListener("click", () => renderErrors([]));
$("close-dialog").addEventListener("click", () => $("detail-dialog").close());
$("detail-dialog").addEventListener("click", (event) => {
  if (event.target === $("detail-dialog")) {
    const rect = event.target.getBoundingClientRect();
    if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom)
      event.target.close();
  }
});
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
    uploadMessage("访问令牌已验证。可以查看或上传文件。");
    await Promise.all([loadRecords(), switchWorkspace(state.workspace)]);
    if (isWorkbenchEnabled()) refreshReviewBadge();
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
        $("taxonomy-heading").textContent = "主题分类与规则";
        $("taxonomy-note").textContent = "根据转译后的正文样本匹配主题规则。展开文件状态可查看分类和判断依据。";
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
  await Promise.all([loadConfiguration(), api("/health").catch(() => {})]);
  if (state.limits?.authentication_required) {
    $("empty-title").textContent = "输入访问令牌后查看文件";
    $("empty-copy").textContent = "点击“访问令牌”完成验证。";
    $("showing-count").textContent = "等待验证";
    $("schema-groups-status").textContent = "验证访问令牌后可查看结构分组。";
    $("taxonomy-status").textContent = "验证访问令牌后可查看分类规则。";
    return;
  }
  await Promise.all([switchWorkspace(mode), loadRecords(), isWorkbenchEnabled() ? refreshReviewBadge() : Promise.resolve()]);
}
initialize();
