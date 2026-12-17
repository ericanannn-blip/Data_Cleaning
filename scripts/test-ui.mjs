// Execute the browser upload logic with synthetic Files and a simulated API.
// This verifies control flow, not browser rendering or the real R2 service.
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import { webcrypto } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';

class Element {
  constructor(tag) {
    this.tagName = tag?.toUpperCase();
    this.value = '';
    this.open = false; this.isConnected = true;
    this.children = [];
    this.attributes = {};
    this.listeners = {};
    this.dataset = {};
    this.classes = new Set();
    this.classList = {
      toggle: (name, force) => force ? this.classes.add(name) : this.classes.delete(name),
      add: name => this.classes.add(name),
      remove: name => this.classes.delete(name),
    };
  }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  addEventListener(name, handler) { (this.listeners[name] ||= []).push(handler); }
  setAttribute(name, value) { this.attributes[name] = value; }
  getAttribute(name) { return this.attributes[name] ?? null; }
  removeAttribute(name) { delete this.attributes[name]; }
  focus() { this.focused = true; }
  contains(element) { return element === this || this.children.some(child => child.contains?.(element)); }
  showModal() { this.open = true; }
  close() { this.open = false; for(const handler of this.listeners.close||[])handler({target:this}); }
  click() { this.clicked = true; for(const handler of this.listeners.click||[])handler({target:this,currentTarget:this,preventDefault(){},stopPropagation(){}}); }
  remove() { this.removed = true; }
  get options() { return this.children; }

}

const elements = new Map();
const localValues = new Map();
const appendedBodyNodes = [];
const context = vm.createContext({
  document: {
    baseURI: 'https://dat-lab.example/preview/',
    body: { append(node) { appendedBodyNodes.push(node); } },
    addEventListener() {},
    createElement: tag => new Element(tag),
    createTextNode: text => ({ nodeType: 3, textContent: String(text), children: [] }),
    getElementById(id) {
      if (!elements.has(id)) elements.set(id, new Element());
      return elements.get(id);
    },
  },
  window: { addEventListener() {} },
  navigator: { pdfViewerEnabled: true },
  crypto: webcrypto,
  Blob, File, URL, URLSearchParams, AbortController, AbortSignal, TextDecoder, console, setTimeout, clearTimeout,
  localStorage: {
    getItem: key => localValues.get(key) || null,
    setItem: (key, value) => localValues.set(key, value),
    removeItem: key => localValues.delete(key),
  },
});
const markup = fs.readFileSync(new URL('../backend/static/index.html', import.meta.url), 'utf8');
assert.doesNotMatch(markup, /<\/(?:area|base|br|col|embed|hr|img|input|link|meta|param|source|track|wbr)\s*>/i, 'Void HTML elements must not have closing tags.');
assert.match(markup, /DAT Lab · 文件工作台/);
for (const tabId of ['tab-files', 'tab-memories', 'tab-review', 'tab-structure', 'tab-taxonomy', 'tab-export']) {
  assert.ok(markup.includes(`id="${tabId}"`), `Missing workspace tab ${tabId}`);
}
assert.doesNotMatch(markup, /\sstyle\s*=/i, 'Strict CSP forbids inline style attributes.');
assert.doesNotMatch(markup, /<script(?![^>]*\bsrc=)[^>]*>/i, 'Strict CSP forbids inline scripts.');
const styles = fs.readFileSync(new URL('../backend/static/styles.css', import.meta.url), 'utf8');
const drawerStyle = styles.match(/\.detail-drawer\s*\{([^}]+)\}/)?.[1];
assert.ok(drawerStyle, 'File drawer sizing rule must exist.');
assert.match(drawerStyle, /width:\s*min\(640px,\s*100%\)/);
assert.match(drawerStyle, /max-width:\s*100%/);
assert.doesNotMatch(drawerStyle, /100vw/, 'Drawer width must use the document containing block, excluding its scrollbar.');
const source = fs.readFileSync(new URL('../backend/static/app.js', import.meta.url), 'utf8');
assert.match(source, /initialize\(\);\s*$/);
vm.runInContext(source.replace(/initialize\(\);\s*$/, ''), context);
const run = code => vm.runInContext(code, context);
assert.equal(run('applicationUrl("/files?limit=1")'), 'https://dat-lab.example/preview/files?limit=1');
// Match the native select defaults supplied by index.html.
elements.get('taxonomy-axis').value = 'all';
elements.get('type-filter').value = 'all';

const bytes = new Uint8Array(20 * 1024 * 1024 + 10);
bytes[0] = 3;
bytes[9 * 1024 * 1024] = 7;
bytes[bytes.length - 1] = 9;
const fixture = new File([bytes], 'sample.dat', { lastModified: 100 });
context.fixture = fixture;
const session = {
  upload_id: 'synthetic-session',
  filename: fixture.name,
  size: fixture.size,
  chunk_bytes: 8 * 1024 * 1024,
  state: 'uploading',
  mapped_name: null,
  parts: [],
};
let putCount = 0;
let createCount = 0;
let completeCount = 0;
let lostPartResponse = false;
context.apiStub = async (path, options = {}) => {
  if (path === '/uploads') { createCount++; return session; }
  if (path.endsWith('/complete')) {
    completeCount++;
    session.state = 'completed';
    return { files: [{ id: session.upload_id }] };
  }
  if (options.method === 'PUT') {
    putCount++;
    const number = Number(path.split('/').pop());
    session.parts.push({
      part_number: number,
      size: options.body.size,
      sha256: options.headers['X-Chunk-SHA256'],
      etag: `synthetic-etag-${number}`,
    });
    // The server accepted part 2, but its response never arrived.
    if (number === 2 && !lostPartResponse) {
      lostPartResponse = true;
      throw new Error('Synthetic lost response');
    }
    return session;
  }
  return session;
};
run('api=apiStub; state.limits={max_file_bytes:268435456,resumable_uploads:true}; state.transferTotal=fixture.size;');
const uploaded = await run('uploadChunked(fixture,"batch")');
assert.equal(uploaded.id, session.upload_id);
assert.equal(putCount, 3, 'Lost part response must reconcile without sending the part twice.');
assert.equal(createCount, 1);
assert.equal(completeCount, 1);
assert.deepEqual(session.parts.map(p => p.size), [8388608, 8388608, 4194314]);

// A completed session can be recovered after its final response is lost.
await run('sessionKey(fixture).then(key=>saveSession(key,"synthetic-session"))');
putCount = 0;
const recovered = await run('uploadChunked(fixture,"new-batch")');
assert.equal(recovered.id, session.upload_id);
assert.equal(putCount, 0);
assert.equal(createCount, 1);

// Same name/size/mtime/first/last bytes do not permit changed middle bytes.
const changedBytes = bytes.slice();
changedBytes[9 * 1024 * 1024] = 8;
context.changed = new File([changedBytes], 'sample.dat', { lastModified: 100 });
assert.notEqual(await run('sessionKey(changed)'), await run('sessionKey(fixture)'));
// Even tampered local session storage cannot merge different saved bytes.
await run('sessionKey(changed).then(key=>saveSession(key,"synthetic-session"))');
await assert.rejects(() => run('uploadChunked(changed,"batch")'), /内容发生变化/);

run('state.pauseRequested=true');
assert.equal(await run('uploadChunked(fixture,"batch")'), null);
assert.equal(putCount, 0);

// Changed middle content selects a separate upload when local storage is valid.
const differentSession = { ...session, upload_id: 'different-content', state: 'uploading', parts: [] };
let differentCreates = 0;
context.differentApi = async (path, options = {}) => {
  if (path === '/uploads') { differentCreates++; return differentSession; }
  if (path.endsWith('/complete')) return { files: [{ id: differentSession.upload_id }] };
  if (options.method === 'PUT') {
    differentSession.parts.push({
      part_number: Number(path.split('/').pop()), size: options.body.size,
      sha256: options.headers['X-Chunk-SHA256'],
      etag: `different-etag-${path.split('/').pop()}`,
    });
  }
  return differentSession;
};
await run('sessionKey(changed).then(key=>saveSession(key,null))');
run('state.pauseRequested=false;api=differentApi');
assert.equal((await run('uploadChunked(changed,"batch")')).id, 'different-content');
assert.equal(differentCreates, 1);
assert.equal(differentSession.parts.length, 3);

// A reserved database row is not a durable R2 acknowledgement until it has an ETag.
for (const etag of [null, '', undefined, 0, '   ']) {
  context.checkPart = { etag };
  assert.equal(run('acknowledgedPart(checkPart)'), false);
}
context.checkPart = { etag: 'valid-r2-etag' };
assert.equal(run('acknowledgedPart(checkPart)'), true);
context.pendingFile = new File([bytes], 'pending.dat', { lastModified: 100 });
const pendingSession = {
  ...session, upload_id: 'pending-session', filename: 'pending.dat', state: 'open',
  parts: session.parts.map((part, index) => ({ ...part, etag: index === 1 ? '' : null })),
};
let pendingPuts = 0;
let pendingCompletes = 0;
context.pendingApi = async (path, options = {}) => {
  assert.notEqual(path, '/uploads', 'A stored pending session should resume.');
  if (options.method === 'PUT') {
    pendingPuts++;
    const part = pendingSession.parts.find(p => p.part_number === Number(path.split('/').pop()));
    part.etag = `confirmed-${part.part_number}`;
    return part;
  }
  if (path.endsWith('/complete')) {
    assert.ok(pendingSession.parts.every(part => typeof part.etag === 'string' && part.etag));
    pendingCompletes++;
    return { files: [{ id: pendingSession.upload_id }] };
  }
  return pendingSession;
};
await run('sessionKey(pendingFile).then(key=>saveSession(key,"pending-session"))');
run('api=pendingApi');
assert.equal((await run('uploadChunked(pendingFile,"batch")')).id, 'pending-session');
assert.equal(pendingPuts, 3, 'All three reserved null/empty-ETag rows must be uploaded again.');
assert.equal(pendingCompletes, 1);

// A lost response with only a pending reservation must cause a retry, not false success.
context.reservedFile = new File(['reserved'], 'reserved.dat', { lastModified: 100 });
const reservedSession = {
  ...session, upload_id: 'reserved-session', filename: 'reserved.dat', size: 8, state: 'open',
  parts: [{ part_number: 1, size: 8, sha256: await run('digest(reservedFile)'), etag: null }],
};
let reservedPuts = 0;
context.reservedApi = async (path, options = {}) => {
  if (path === '/uploads') return reservedSession;
  if (options.method === 'PUT') {
    reservedPuts++;
    if (reservedPuts === 1) throw new Error('Synthetic failure before R2 acknowledgement');
    reservedSession.parts[0].etag = 'r2-final-etag';
    return reservedSession.parts[0];
  }
  if (path.endsWith('/complete')) {
    assert.equal(reservedSession.parts[0].etag, 'r2-final-etag');
    return { files: [{ id: reservedSession.upload_id }] };
  }
  return reservedSession;
};
run('api=reservedApi');
assert.equal((await run('uploadChunked(reservedFile,"batch")')).id, 'reserved-session');
assert.equal(reservedPuts, 2, 'A matching hash/size with null ETag must not reconcile as success.');

// Client normalization must match the authoritative server function exactly.
const serverAnalysis = await build({
  entryPoints: [fileURLToPath(new URL('../site/file-analysis.js', import.meta.url))],
  bundle: true, platform: 'node', format: 'esm', write: false,
});
const { safeName: serverSafeName } = await import(`data:text/javascript,${encodeURIComponent(serverAnalysis.outputFiles[0].text)}`);
const nameCases = [
  ['folder/source.dat', 'folder/report.pdf'],
  ['C:\\private\\source.dat', 'C:\\private\\photo.png'],
  ['control\u0000\u001f\u007f.dat', 'report\u0000\u001f\u007f.pdf'],
  ['s'.repeat(300) + '.dat', 'm'.repeat(600) + '.pdf'],
  ['😀'.repeat(260) + '.dat', 'r'.repeat(254) + '😀.pdf'],
  ['empty.dat', '\u0000\u001f\u007f'],
];
for (const [sourceName, mappingName] of nameCases) {
  context.sourceNameCase = sourceName;
  context.mappingNameCase = mappingName;
  assert.equal(run('safeFileName(sourceNameCase)'), serverSafeName(sourceName));
  assert.equal(run('safeFileName(mappingNameCase)'), serverSafeName(mappingName));
  context.namedFile = new File(['x'], sourceName, { lastModified: 200 });
  context.nameMapping = new File([JSON.stringify({ [sourceName]: mappingName })], 'mapping.json');
  await run('importMapping(nameMapping)');
  assert.equal(run('mappedName(namedFile)'), serverSafeName(mappingName));
  const nameSession = {
    ...session, upload_id: 'normalized-name', state: 'open', filename: serverSafeName(sourceName),
    mapped_name: serverSafeName(mappingName), size: 1,
    parts: [{ part_number: 1, size: 1, sha256: await run('digest(namedFile)'), etag: 'already-stored' }],
  };
  let namedPuts = 0;
  context.nameApi = async (path, options = {}) => {
    if (path === '/uploads') {
      const body = JSON.parse(options.body);
      assert.equal(body.filename, serverSafeName(sourceName));
      assert.equal(body.mapped_name, serverSafeName(mappingName));
      return nameSession;
    }
    if (options.method === 'PUT') namedPuts++;
    return path.endsWith('/complete') ? { files: [{ id: nameSession.upload_id }] } : nameSession;
  };
  run('api=nameApi');
  assert.equal((await run('uploadChunked(namedFile,"batch")')).id, nameSession.upload_id);
  await run('sessionKey(namedFile).then(key=>saveSession(key,"normalized-name"))');
  assert.equal((await run('uploadChunked(namedFile,"batch")')).id, nameSession.upload_id);
  assert.equal(namedPuts, 0, 'Valid acknowledged parts must skip PUT on normalized-name resume.');
}

context.mapping = new File([JSON.stringify({ 'file_0.dat': 'photo.png' })], 'mapping.json');
context.invalidMapping = new File(['[]'], 'mapping.json');
context.files = Array.from({ length: 3901 }, (_, index) => new File(['x'], `file_${index}.dat`));
context.files.push(new File(['synthetic private placeholder'], 'conversations-000.json'));
await run('importMapping(mapping)');
assert.equal(run('mappedName(files[0])'), 'photo.png');
await assert.rejects(() => run('importMapping(invalidMapping)'), /JSON 对象/);
run('state.busy=false;addFiles(files,true)');
assert.equal(run('state.queue.length'), 3901);
assert.equal(elements.get('selected-files').children.length, 101);
assert.equal(run('state.queue.some(file=>file.name.endsWith(".json"))'), false);
context.sameName = [new File(['one'], 'repeat.dat', {lastModified:1}), new File(['two'], 'repeat.dat', {lastModified:1})];
run('state.queue=[];addFiles(sameName,false)');
assert.equal(run('state.queue.length'),2,'Distinct same-name/size/mtime files must remain queued.');
assert.notEqual(await run('sessionKey(sameName[0])'),await run('sessionKey(sameName[1])'));
context.identicalCopies = [new File(['same'], 'copies.dat', {lastModified:1}), new File(['same'], 'copies.dat', {lastModified:1})];
run('state.queue=[];addFiles(identicalCopies,false)');
assert.notEqual(await run('sessionKey(identicalCopies[0])'),await run('sessionKey(identicalCopies[1])'),'Repeated identical copies need independent sessions.');
context.replacementCopy = new File(['same'], 'copies.dat', {lastModified:1});
run('state.queue.shift();addFiles([replacementCopy])');
assert.notEqual(await run('sessionKey(identicalCopies[1])'), await run('sessionKey(replacementCopy)'), 'Removing one duplicate must not reuse the session identity of the queued duplicate.');

// Workspaces use real response shapes, retain active upload state, and render distinct panels.
const textOf = element => [element.textContent || '', ...element.children.map(textOf)].join(' ');
const currentQueue = run('state.queue');
const currentProgress = run('state.progress');
run('state.busy=true;state.active.set(fixture,"uploading");state.progress.set(fixture,8388608)');
await run('switchWorkspace("structure",{load:false})');
assert.equal(elements.get('workspace-files').hidden, true);
assert.equal(elements.get('workspace-structure').hidden, false);
assert.equal(elements.get('tab-structure').attributes['aria-selected'], 'true');
assert.equal(elements.get('tab-files').tabIndex, -1);
assert.equal(elements.get('upload-dialog').open,false);
assert.equal(run('state.busy'), true);
assert.equal(run('state.queue'), currentQueue);
assert.equal(run('state.progress'), currentProgress);
assert.equal(run('state.progress.get(fixture)'), 8388608);
assert.equal(run('rememberedWorkspace()'), 'structure');
await run('switchWorkspace(rememberedWorkspace(),{load:false})');
assert.equal(run('state.workspace'), 'structure');

const schemaFile = { id: 'schema-file', original_name: 'observed.json', detected_type: 'json', confidence: 'heuristic', file_size: 40 };
const schemaResponse = {
  file_id: schemaFile.id, extraction_status: 'complete', review: { status: 'pending' },
  evidence: { byte_start: 0, byte_end: 40, file_bytes: 40, coverage: 'whole_file' },
  selection_criteria: [{ rule_id: 'coverage-v1', field: 'sample_bytes', operator: 'equals_file_bytes', expected: 40, result: 'pass', reason: 'Synthetic complete sample.' }],
  schema: { candidates: [{ purpose: 'Observed structure', json_schema: { type: 'object', properties: { count: { type: 'integer' }, names: { type: 'array', items: { type: 'string' } } }, required: ['count'] } }] },
};
const taxonomyData = JSON.parse(fs.readFileSync(new URL('../site/taxonomy.json', import.meta.url), 'utf8'));
const workspaceCalls = [];
context.workspaceApi = async path => {
  workspaceCalls.push(path);
  if (path === '/schemas') return { schemas: [{ detected_type: 'json', schema_fingerprint: 'sha256:synthetic', file_count: 1 }] };
  if (path.startsWith('/files?')) return { files: [schemaFile], total: 1 };
  if (path === '/files/schema-file/schemas') return schemaResponse;
  if (path === '/taxonomy') return taxonomyData;
  if (path === '/files/schema-file/analysis') return { analysis: { classification: { status: 'insufficient_evidence', topics: [], tasks: [], reason: 'Format evidence does not establish semantic labels.', label_evidence: [] }, review: { status: 'pending' }, evidence: schemaResponse.evidence } };
  throw new Error(`Unexpected workspace request ${path}`);
};
run('api=workspaceApi');
await run('loadSchemaGroups()');
assert.ok(workspaceCalls.includes('/files?schema=sha256%3Asynthetic&limit=100&offset=0'));
assert.equal(elements.get('schema-group-list').children.length, 1);
assert.match(textOf(elements.get('schema-inspector')), /count/);
assert.match(textOf(elements.get('schema-inspector')), /integer/);
assert.match(textOf(elements.get('schema-inspector')), /必填/);
assert.match(textOf(elements.get('schema-inspector')), /coverage-v1/);
assert.match(textOf(elements.get('schema-inspector')), /字节覆盖不等于正文提取/);
const secondSchemaFile = { ...schemaFile, id: 'second', original_name: 'second.json' };
context.schemaPaginationApi = async path => {
  if (path.startsWith('/files?')) return { files: [secondSchemaFile], total: 2 };
  return schemaResponse;
};
run('api=schemaPaginationApi;state.schemaFilesTotal=2');
await run('loadSchemaFiles(true)');
assert.equal(elements.get('schema-file-list').children[0].attributes['aria-pressed'], 'true');
assert.equal(elements.get('schema-file-list').children[1].attributes['aria-pressed'], 'false');
assert.match(textOf(elements.get('schema-inspector')), /observed\.json/);
run('api=workspaceApi');

await run('switchWorkspace("taxonomy")');
assert.equal(elements.get('workspace-structure').hidden, true);
assert.equal(elements.get('workspace-taxonomy').hidden, false);
const ruleCount = Object.keys(taxonomyData.topics).length + Object.keys(taxonomyData.tasks).length;
assert.equal(elements.get('taxonomy-cards').children.length, ruleCount);
assert.doesNotMatch(textOf(elements.get('taxonomy-cards')), /纳入标准/,'Rules list must stay concise.');
assert.match(textOf(elements.get('taxonomy-rule-detail')), /纳入标准/);
assert.match(textOf(elements.get('taxonomy-rule-detail')), /排除标准/);
assert.match(textOf(elements.get('taxonomy-rule-detail')), /边界说明/);
const firstRuleText=textOf(elements.get('taxonomy-rule-detail'));
elements.get('taxonomy-cards').children[1].listeners.click[0]();
assert.notEqual(textOf(elements.get('taxonomy-rule-detail')),firstRuleText,'Selecting a different rule must update its detail.');

assert.match(textOf(elements.get('taxonomy-file-status')), /证据不足，尚未分类/);
const classified = { status: 'classified', classifier_version: 'topic-rules-1.0.0', topics: [{ code: 'STEM' }],
  label_evidence: [{ code: 'STEM', term: '微积分', start: 4, end: 7 }], input: { extractor: 'pdf_sample' } };
context.classified = classified;
const topicPanel = run('topicResult(classified)');
assert.match(textOf(topicPanel), /已生成主题，待复核/);
assert.match(textOf(topicPanel), /PDF 页样本/);
assert.match(textOf(topicPanel), /微积分/);
assert.equal(run('state.busy'), true, 'Workspace loading must not stop an upload.');
elements.get('taxonomy-axis').value = 'tasks';
run('renderTaxonomy()');
assert.equal(elements.get('taxonomy-cards').children.length, Object.keys(taxonomyData.tasks).length);
elements.get('taxonomy-search').value = 'a definitely unmatched rule';
run('renderTaxonomy()');
assert.equal(elements.get('taxonomy-cards').children.length, 0);
assert.match(elements.get('taxonomy-status').textContent, /没有匹配/);
elements.get('taxonomy-axis').value = 'all';
elements.get('taxonomy-search').value = '';

// Older group-file responses cannot replace a newer selection.
await run('switchWorkspace("structure",{load:false})');
let releaseOld;
context.raceApi = path => {
  if (path.includes('schema=old')) return new Promise(resolve => { releaseOld = resolve; });
  if (path.includes('schema=new')) return Promise.resolve({ files: [{ ...schemaFile, id: 'new-file', original_name: 'new.json' }], total: 1 });
  if (path === '/files/new-file/schemas') return Promise.resolve(schemaResponse);
  throw new Error(`Unexpected race request ${path}`);
};
run('api=raceApi');
const oldSelection = run('selectSchemaGroup({detected_type:"json",schema_fingerprint:"old"})');
await run('selectSchemaGroup({detected_type:"json",schema_fingerprint:"new"})');
releaseOld({ files: [schemaFile], total: 1 });
await oldSelection;
assert.equal(run('state.schemaFiles[0].id'), 'new-file');
assert.match(textOf(elements.get('schema-inspector')), /new.json/);

// Keyboard navigation uses roving focus and selected-tab state.
run('api=workspaceApi');
let prevented = false;
elements.get('tab-structure').listeners.keydown[0]({ key: 'End', preventDefault() { prevented = true; } });
await new Promise(resolve => setImmediate(resolve));
assert.equal(prevented, true);
assert.equal(elements.get('tab-taxonomy').focused, true);
assert.equal(elements.get('tab-taxonomy').tabIndex, 0);
assert.equal(elements.get('workspace-taxonomy').hidden, false);
assert.equal(run('state.queue'), currentQueue);
assert.equal(run('state.progress'), currentProgress);

// The upload dialog is a persistent shell: close/reopen never loses File objects or progress.
const uploadTrigger=new Element();context.uploadTrigger=uploadTrigger;
run('openUploadDialog(uploadTrigger)');
assert.equal(elements.get('upload-dialog').open,true);
run('closeUploadDialog()');
assert.equal(elements.get('upload-dialog').open,false);
assert.equal(uploadTrigger.focused,true);
assert.equal(run('state.queue'),currentQueue);
assert.equal(run('state.progress'),currentProgress);
run('openUploadDialog(uploadTrigger)');
await run('switchWorkspace("files",{load:false})');
assert.equal(elements.get('upload-dialog').open,true,'View changes must not destroy an open upload.');
run('closeUploadDialog()');

// Main file filtering and pagination are performed by the server, not the loaded subset.
const recordCalls=[];
context.recordsApi=async path=>{recordCalls.push(path);return {files:[schemaFile],total:201};};
run('api=recordsApi;state.busy=false');
elements.get('search').value='计算 & report';elements.get('type-filter').value='json';
await run('loadRecords()');
assert.equal(recordCalls[0],'/files?limit=100&offset=0&q=%E8%AE%A1%E7%AE%97%20%26%20report&type=json');
assert.equal(run('state.total'),201);
assert.match(elements.get('showing-count').textContent,/匹配文件/);
await run('loadRecords(true)');
assert.match(recordCalls[1],/offset=1/);
assert.equal(elements.get('results-body').children[0].children.length,5,'File table should have only five essential columns.');

let releaseOldRecords;
context.recordsRace=path=>path.includes('q=old')?new Promise(resolve=>{releaseOldRecords=resolve;}):Promise.resolve({files:[{...schemaFile,id:'new',original_name:'new.json'}],total:1});
run('api=recordsRace');elements.get('search').value='old';const oldRecords=run('loadRecords()');
elements.get('search').value='new';await run('loadRecords()');releaseOldRecords({files:[schemaFile],total:1});await oldRecords;
assert.equal(run('state.records[0].id'),'new','Old search results must not overwrite a newer query.');

// Legacy Python ignores q/type: filter only the loaded records and retain unfiltered paging.
const legacyCalls=[];
const legacyRows=[{...schemaFile,id:'legacy-json',original_name:'report.json'}, {...schemaFile,id:'legacy-csv',original_name:'other.csv',detected_type:'csv'}];
context.legacyApi=async path=>{legacyCalls.push(path);return {files:path.includes('offset=2')?[{...schemaFile,id:'legacy-later',original_name:'later.json'}]:legacyRows,total:201};};
run('api=legacyApi;state.limits={max_file_bytes:1000000};state.records=[]');
elements.get('search').value='';elements.get('type-filter').value='json';
await run('loadRecords()');
assert.equal(legacyCalls[0],'/files?limit=100&offset=0');
assert.equal(run('state.records.length'),2);
assert.equal(elements.get('results-body').children.length,1,'Python response may include CSV; it must not be shown as a JSON match.');
assert.match(textOf(elements.get('results-body')),/report.json/);
assert.doesNotMatch(textOf(elements.get('results-body')),/other.csv/);
assert.match(elements.get('showing-count').textContent,/已加载 2 \/ 全部 201，当前筛选显示 1/);
assert.equal(elements.get('search').attributes['aria-label'],'搜索已加载文件名');
assert.equal(elements.get('search').placeholder,'搜索已加载文件名');
const legacyLoaded=run('state.records');
elements.get('search').value='missing';run('scheduleRecordSearch()');
assert.equal(legacyCalls.length,1,'Legacy search should render immediately without resetting loaded pages.');
assert.equal(run('state.records'),legacyLoaded);
assert.equal(elements.get('results-body').children.length,0);
assert.equal(elements.get('empty-title').textContent,'已加载文件中无匹配');
elements.get('search').value='';elements.get('type-filter').value='all';run('applyRecordTypeFilter()');
assert.equal(legacyCalls.length,1);
assert.equal(elements.get('results-body').children.length,2);
elements.get('type-filter').value='json';run('applyRecordTypeFilter()');
await run('loadRecords(true)');
assert.equal(legacyCalls[1],'/files?limit=100&offset=2','Legacy pagination offsets count every loaded row, not visible matches.');
assert.equal(run('state.records.length'),3);
assert.equal(elements.get('results-body').children.length,2);
assert.match(elements.get('showing-count').textContent,/已加载 3 \/ 全部 201，当前筛选显示 2/);
assert.equal(run('supportsServerFileFilters()'),false);
run('state.limits={resumable_uploads:true}');run('renderRecords()');
assert.equal(elements.get('search').attributes['aria-label'],'搜索全部文件名');
assert.equal(elements.get('search').placeholder,'搜索文件名');

// A loaded file opens the drawer and returns keyboard focus on close.
context.detailTrigger=new Element();
context.drawerApi=async path=>path.endsWith('/analysis')?{analysis:{...schemaResponse,classification:{status:'insufficient_evidence',topics:[],tasks:[]},schema:schemaResponse.schema}}:{...schemaFile,source_filename:'source.dat',extension:'json',mime_type:'application/json',created_at:'2026-10-22T00:00:00Z'};
run('api=drawerApi');
await run('showDetails("schema-file",detailTrigger)');
assert.equal(elements.get('detail-dialog').open,true);
assert.match(textOf(elements.get('detail-body')),/下载原件/);
assert.match(textOf(elements.get('detail-body')),/尚未分类/);
run('$("detail-dialog").close()');
assert.equal(context.detailTrigger.focused,true);

// A queued close event must not steal focus from the user's next control.
await run('showDetails("schema-file",detailTrigger)');
context.document.activeElement = elements.get('search');
context.detailTrigger.focused = false;
run('$("detail-dialog").close()');
assert.equal(context.detailTrigger.focused, false);
delete context.document.activeElement;

// A failed analysis leaves original metadata and downloads available.
context.partialDetailApi = async path => {
  if (path.endsWith('/analysis')) throw new Error('Synthetic broken analysis');
  return schemaFile;
};
run('api=partialDetailApi');
await run('showDetails("schema-file",detailTrigger)');
assert.match(textOf(elements.get('detail-body')), /下载原件/);
assert.match(textOf(elements.get('detail-body')), /Synthetic broken analysis/);
assert.equal(elements.get('detail-title').textContent, schemaFile.original_name);
run('$("detail-dialog").close()');

// Original previews are lazy, authenticated, inert for text and bounded to supported media types.
function findElement(root, predicate) {
  if (predicate(root)) return root;
  for (const child of root.children) {
    const match = findElement(child, predicate);
    if (match) return match;
  }
}
const previewNodes = () => {
  const detail = elements.get('detail-body');
  return {
    button: findElement(detail, item => item.id === 'toggle-original-preview'),
    panel: findElement(detail, item => item.id === 'original-preview'),
  };
};
const click = button => button.listeners.click[0]();
const previewResponse = (kind, mime, body, headers = {}) => new Response(body, {
  headers: { 'X-Preview-Kind': kind, 'X-Preview-Mime': mime, 'X-Preview-Truncated': '0', ...headers },
});
const originalText = '<script>document.title = "unexpected"</script>';
let nextPreview = () => previewResponse('text', 'text/plain', Buffer.concat([Buffer.from(originalText), Buffer.from([0xe4])]), {
  'X-Preview-Encoding': 'utf-8', 'X-Preview-Truncated': '1',
});
const previewRequests = [];
context.fetch = (url, init) => {
  previewRequests.push({ url, init });
  return Promise.resolve(nextPreview());
};
run('api=drawerApi;state.limits={original_preview:true};state.apiToken="preview-token"');
await run('showDetails("schema-file",detailTrigger)');
let { button: previewToggle, panel: previewPanel } = previewNodes();
assert.equal(previewPanel.hidden, true);
assert.equal(previewRequests.length, 0, 'Opening details must not fetch original bytes.');
await click(previewToggle);
assert.equal(previewToggle.getAttribute('aria-expanded'), 'true');
assert.equal(previewRequests[0].url, 'https://dat-lab.example/preview/files/schema-file/preview');
assert.equal(previewRequests[0].init.headers.Authorization, 'Bearer preview-token');
const previewPre = findElement(previewPanel, item => item.tagName === 'PRE');
assert.equal(previewPre.textContent, originalText);
assert.match(textOf(previewPanel), /仅展示原件开头/);
assert.equal(findElement(previewPanel, item => item.tagName === 'SCRIPT'), undefined);
click(previewToggle);
assert.equal(previewPanel.hidden, true);
assert.equal(previewToggle.getAttribute('aria-expanded'), 'false');

nextPreview = () => previewResponse('image', 'image/png', new Uint8Array([1, 2, 3]));
await click(previewToggle);
const previewImage = findElement(previewPanel, item => item.tagName === 'IMG');
assert.ok(previewImage?.src.startsWith('blob:'));
assert.equal((await (await fetch(previewImage.src)).blob()).type, 'image/png');
await run('showDetails("next-file",detailTrigger)');
await assert.rejects(() => fetch(previewImage.src));
assert.equal(previewPanel.hidden, true, 'Switching records must discard the previous preview.');
({ button: previewToggle, panel: previewPanel } = previewNodes());

nextPreview = () => previewResponse('pdf', 'application/pdf', new Uint8Array([1, 2, 3]));
await click(previewToggle);
const previewFrame = findElement(previewPanel, item => item.tagName === 'IFRAME');
assert.equal((await (await fetch(previewFrame.src)).blob()).type, 'application/pdf');
click(previewToggle);
context.navigator.pdfViewerEnabled = false;
await click(previewToggle);
assert.equal(findElement(previewPanel, item => item.tagName === 'IFRAME'), undefined);
assert.match(textOf(previewPanel), /无法在页面中显示 PDF/);
click(previewToggle);
context.navigator.pdfViewerEnabled = true;
nextPreview = () => previewResponse('image', 'image/svg+xml', '<svg onload="alert(1)"></svg>');
await click(previewToggle);
assert.equal(findElement(previewPanel, item => item.tagName === 'IMG'), undefined);
assert.match(textOf(previewPanel), /预览失败/);
click(previewToggle);

nextPreview = () => new Response('{"detail":"gone"}', { status: 410 });
await click(previewToggle);
assert.match(textOf(previewPanel), /原件已无法读取/);
const retryPreview = findElement(previewPanel, item => item.className?.includes('preview-retry'));
let finishPreview;
nextPreview = () => new Promise(resolve => { finishPreview = resolve; });
click(retryPreview);
const pendingPreview = previewRequests.at(-1);
run('$("detail-dialog").close()');
assert.equal(pendingPreview.init.signal.aborted, true);
finishPreview(previewResponse('text', 'text/plain', 'old preview'));
await new Promise(resolve => setImmediate(resolve));
assert.equal(previewPanel.hidden, true);
assert.doesNotMatch(textOf(previewPanel), /old preview/);

// Python raw uploads return the current result alongside older batch results.
const rawFiles = ['first.dat', 'failure.dat', 'last.dat'].map(name => new File([name], name));
const rawRequests = [];
context.rawFiles = rawFiles;
context.rawBatchApi = async path => path === '/batches' ? { batch_id: 'raw' } : { files: [], total: 0 };
context.XMLHttpRequest = class {
  upload = {};
  open(method, url) { this.url = new URL(url); assert.equal(method, 'POST'); }
  setRequestHeader() {}
  send(file) {
    rawRequests.push(file.name);
    const records = [{ id: 'previous-raw-file' }];
    this.status = file.name === 'failure.dat' ? 413 : 200;
    this.response = this.status === 200 ? { files: records, uploaded_file: { id: file.name } } : { files: records, detail: 'raw request failed' };
    assert.equal(this.url.pathname, '/preview/files');
    assert.equal(this.url.searchParams.get('filename'), file.name);
    assert.equal(this.url.searchParams.get('include_batch'), 'false');
    this.onload();
  }
};
run('api=rawBatchApi;state.limits={max_file_bytes:10000};state.queue=rawFiles;state.busy=false');
await run('upload()');
assert.deepEqual(rawRequests, rawFiles.map(file => file.name));
assert.deepEqual(Array.from(run('state.queue'), file => file.name), ['failure.dat']);
assert.match(textOf(elements.get('upload-error-list')), /failure\.dat：raw request failed/);
assert.match(elements.get('upload-feedback').textContent, /已保存 2 个文件/);
assert.ok(elements.get('upload-progress').classes.has('hidden'), 'Finished transfers must not report uploading.');

// === Workbench: Memories, All-Format Rich Previews, Split-Screen Review, Rule Overrides & Dual-Track Exports ===
run('state.limits={memory_workbench:true,review_queue:true,dual_export:true,original_preview:true,topic_classification:true,topic_labels:{STEM:"数理与自然科学",SOFTWARE:"软件工程"}};applyWorkbenchCapabilities();');
assert.equal(elements.get('tab-memories').classes.has('hidden'), false);
assert.equal(elements.get('tab-review').classes.has('hidden'), false);
assert.equal(elements.get('tab-export').classes.has('hidden'), false);
// Roving focus across all 6 tabs when memory_workbench is enabled (flow-first order ends on tab-taxonomy):
let wbPrevented = false;
elements.get('tab-files').listeners.keydown[0]({ key: 'End', preventDefault() { wbPrevented = true; } });
await new Promise(resolve => setImmediate(resolve));
assert.equal(wbPrevented, true);
assert.equal(elements.get('tab-taxonomy').focused, true);

// 1) All 9 rich preview kinds + safe evidence keyword highlighting (zero unsafe HTML / <script>)
function findAllElements(root, predicate, acc = []) {
  if (predicate(root)) acc.push(root);
  for (const child of root.children || []) findAllElements(child, predicate, acc);
  return acc;
}
const richHost = new Element('div');
context.richHost = richHost;
const previewCases = [
  {
    name: 'document',
    data: {
      detected_type: 'docx',
      reverse: { applied: false, status: 'not_needed', steps: [] },
      structured_preview: {
        kind: 'document',
        blocks: [
          { type: 'heading', text: '微积分复习提纲 <script>alert(1)</script>' },
          { type: 'paragraph', text: '重点包含梯度下降与傅里叶变换推导。' }
        ],
        tables: [{ headers: ['章节', '关键词'], rows: [['第1章', '微积分']] }]
      }
    },
    terms: ['微积分', '梯度下降'],
    assertFn: () => {
      assert.equal(findElement(richHost, n => n.tagName === 'SCRIPT'), undefined);
      const marks = findAllElements(richHost, n => n.tagName === 'MARK');
      assert.ok(marks.length >= 3, 'Document blocks and tables must highlight evidence terms with <mark>.');
      assert.match(textOf(richHost), /微积分\s+复习提纲 <script>alert\(1\)<\/script>/);
    }
  },
  {
    name: 'spreadsheet',
    data: {
      detected_type: 'xlsx',
      structured_preview: {
        kind: 'spreadsheet',
        sheets: [
          { name: 'Summary', headers: ['Metric', 'Value'], rows: [['Revenue', '100']], total_rows: 1, total_cols: 2 },
          { name: 'Detail', headers: ['Item', 'Note'], rows: [['GPU', 'CUDA kernel']], total_rows: 1, total_cols: 2 }
        ]
      }
    },
    terms: ['CUDA'],
    assertFn: () => {
      const sheetTabs = findAllElements(richHost, n => n.className === 'rich-tab-btn');
      assert.equal(sheetTabs.length, 2);
      assert.match(textOf(richHost), /Revenue/);
      sheetTabs[1].click();
      assert.match(textOf(richHost), /CUDA\s+kernel/);
      assert.ok(findAllElements(richHost, n => n.tagName === 'MARK').length >= 1);
    }
  },
  {
    name: 'presentation',
    data: {
      detected_type: 'pptx',
      structured_preview: {
        kind: 'presentation',
        slides: [{ slide_number: 1, title: '架构设计', texts: ['确定性规则引擎'], notes: '无大模型' }]
      }
    },
    terms: ['规则引擎'],
    assertFn: () => {
      assert.match(textOf(richHost), /第 1 页 · 架构设计/);
      assert.match(textOf(richHost), /备注：无大模型/);
      assert.ok(findAllElements(richHost, n => n.tagName === 'MARK').length >= 1);
    }
  },
  {
    name: 'pdf',
    data: {
      detected_type: 'pdf',
      media_preview_url: '/files/pdf-1/preview?reversed=1',
      structured_preview: { kind: 'pdf', pages_preview: [{ page: 1, source: 'tesseract', text: '扫描件正文：线性代数' }] }
    },
    terms: ['线性代数'],
    fetchBody: () => previewResponse('pdf', 'application/pdf', new Uint8Array([37, 80, 68, 70])),
    assertFn: async () => {
      await new Promise(resolve => setImmediate(resolve));
      assert.ok(findElement(richHost, n => n.tagName === 'IFRAME'));
      const ocrTab = findAllElements(richHost, n => n.className === 'rich-tab-btn')[1];
      ocrTab.click();
      assert.match(textOf(richHost), /扫描件正文：\s*线性代数/);
    }
  },
  {
    name: 'image',
    data: {
      detected_type: 'jpeg',
      sub_type: 'screenshot',
      reverse: { applied: true, status: 'reversed', steps: [{ op: 'xor', key: '0x2a' }], extension: 'jpg', mime_type: 'image/jpeg' },
      media_preview_url: '/files/img-1/preview?reversed=1',
      structured_preview: {
        kind: 'image', subtype: 'screenshot', width: 1280, height: 720, phash: 'aabbccdd11223344',
        ocr_confidence: 91, ocr_text: 'Traceback error in kernel', qr_codes: [{ type: 'QRCODE', data: 'https://example.invalid/qr' }],
        exif: { Make: 'TestCam' }, png_text: { Software: 'UnitTest' }
      }
    },
    terms: ['Traceback'],
    fetchBody: () => previewResponse('image', 'image/jpeg', new Uint8Array([0xff, 0xd8, 0xff])),
    assertFn: async () => {
      await new Promise(resolve => setImmediate(resolve));
      assert.ok(findElement(richHost, n => n.tagName === 'IMG')?.src.startsWith('blob:'));
      const txt = textOf(richHost);
      assert.match(txt, /XOR 还原\(key=0x2a\) → JPG/);
      assert.match(txt, /aabbccdd11223344/);
      assert.match(txt, /https:\/\/example\.invalid\/qr/);
      assert.match(txt, /TestCam/);
      assert.ok(findAllElements(richHost, n => n.tagName === 'MARK').length >= 1);
    }
  },
  {
    name: 'json_memory',
    data: {
      detected_type: 'json',
      structured_preview: {
        kind: 'json_memory', source_format: 'chatgpt_mapping', item_count: 12,
        messages: [{ role: 'user', text: '解释反向传播' }, { role: 'assistant', text: '反向传播利用链式法则。' }]
      }
    },
    terms: ['反向传播'],
    assertFn: () => {
      assert.match(textOf(richHost), /ChatGPT 对话树/);
      assert.match(textOf(richHost), /拆解记忆条目：12 条/);
      assert.ok(findAllElements(richHost, n => n.className?.includes('conversation-card')).length === 2);
    }
  },
  {
    name: 'media',
    data: {
      detected_type: 'mp3',
      media_preview_url: '/files/aud-1/preview?reversed=1',
      structured_preview: {
        kind: 'media', media_type: 'audio',
        streams: [{ codec_type: 'audio', codec_name: 'mp3', sample_rate: 44100, duration: 12.5, bit_rate: 128000 }]
      }
    },
    terms: [],
    fetchBody: () => new Response(new Uint8Array([0x49, 0x44, 0x33]), { headers: { 'Content-Type': 'audio/mpeg' } }),
    assertFn: async () => {
      await new Promise(resolve => setImmediate(resolve));
      assert.ok(findElement(richHost, n => n.tagName === 'AUDIO')?.controls === true);
      assert.match(textOf(richHost), /44100 Hz/);
    }
  },
  {
    name: 'archive',
    data: {
      detected_type: 'zip',
      structured_preview: {
        kind: 'archive', total_entries: 2,
        entries: [{ path: 'docs/readme.txt', size: 512, compressed_size: 256 }, { path: 'data/a.csv', size: 1024 }]
      }
    },
    terms: ['readme'],
    assertFn: () => {
      assert.match(textOf(richHost), /docs\/\s*readme\s*\.txt/);
      assert.match(textOf(richHost), /512 B/);
    }
  },
  {
    name: 'hex',
    data: {
      detected_type: 'unknown',
      structured_preview: {
        kind: 'hex', entropy: 7.42, printable_ratio: 0.25, file_size: 64,
        rows: [{ offset: '00000000', hex: 'de ad be ef', ascii: '....' }]
      }
    },
    terms: [],
    assertFn: () => {
      const txt = textOf(richHost);
      assert.match(txt, /信息熵：7\.42/);
      assert.match(txt, /de ad be ef/);
    }
  }
];
for (const tc of previewCases) {
  context.tcData = tc.data;
  context.tcTerms = tc.terms;
  if (tc.fetchBody) context.fetch = () => Promise.resolve(tc.fetchBody());
  const dispose = run('renderRichPreview(richHost, tcData, { fileId: "f-1", fileName: "demo", highlightTerms: tcTerms })');
  await tc.assertFn();
  dispose();
}

// 2) Memories workspace, Split-Screen Review Queue (decision + learn_rule + batch), Rule Overrides, and Dual-Track Exports
const wbApiCalls = [];
const wbMemoryItem = {
  id: 'mem-1', parent_file_id: 'file-json-1', parent_original_name: 'conversations.json',
  item_index: 0, title: '微积分与梯度讨论', source_format: 'chatgpt_mapping',
  turn_count: 2, user_char_count: 42, content_sha256: 'abc1234567890def',
  text_excerpt: '请推导梯度下降', topic_codes: ['STEM'], pending_clause_count: 1, review_status: 'pending',
  preview: { messages: [{ role: 'user', text: '请推导梯度下降 <script>evil()</script>' }, { role: 'assistant', text: '使用偏导数更新参数。' }] }
};
const wbReviewQueue = {
  total: 2,
  summary: { pending: 2, reviewed: 0 },
  groups: [{ batch_group_key: 'phash:cluster-1', label: 'pHash 相似图簇 #1', clause_key: 'image.subtype', count: 2 }],
  items: [
    {
      target_type: 'file', target_id: 'img-xor-1', target_title: 'secret.dat', detected_type: 'jpeg',
      clause_key: 'image.subtype', certainty: 'uncertain', value: 'unknown', rule_id: 'image-subtype-v1', rule_version: '1.0',
      batch_group_key: 'phash:cluster-1', evidence: { matched_terms: ['Traceback'] }
    },
    {
      target_type: 'memory_item', target_id: 'mem-1', target_title: '微积分与梯度讨论', source_format: 'chatgpt_mapping',
      clause_key: 'topic.classification', certainty: 'conflicting', value: 'STEM', rule_id: 'topic-rules-v1', rule_version: '1.0',
      batch_group_key: 'rule:topic:conflict', evidence: { matched_terms: ['梯度下降'] }
    }
  ]
};
const wbOverrides = [{ id: 'ovr-1', axis: 'topic', code: 'STEM', strength: 'strong', term: '梯度下降', enabled: true }];
context.wbApi = async (path, options = {}) => {
  wbApiCalls.push({ path, method: options.method || 'GET', body: options.body ? JSON.parse(options.body) : null });
  if (path.startsWith('/memories?')) return { items: [wbMemoryItem], total: 1, limit: 100, offset: 0 };
  if (path === '/memories/mem-1') return wbMemoryItem;
  if (path === '/memories/mem-1/clauses') return { clauses: [{ clause_key: 'topic.classification', certainty: 'uncertain', value: 'STEM', rule_id: 'topic-rules-v1', rule_version: '1.0', evidence: { matched_terms: ['梯度下降'] } }] };
  if (path.startsWith('/reviews/queue?')) return wbReviewQueue;
  if (path === '/files/img-xor-1/rich-preview') return previewCases.find(c => c.name === 'image').data;
  if (path === '/reviews/decision') return { ok: true, rerun: { updated_targets: 3 } };
  if (path === '/reviews/batch') return { ok: true, reviewed_count: 2 };
  if (path === '/rules/overrides' && (!options.method || options.method === 'GET')) return { overrides: wbOverrides };
  if (path === '/rules/overrides' && options.method === 'POST') {
    const created = { id: 'ovr-2', ...JSON.parse(options.body), enabled: true };
    wbOverrides.push(created);
    return { override: created, rerun: { updated_targets: 4 } };
  }
  if (path.startsWith('/rules/overrides/') && options.method === 'PATCH') {
    wbOverrides[0].enabled = JSON.parse(options.body).enabled;
    return { override: wbOverrides[0] };
  }
  if (path.startsWith('/files?')) return { files: [schemaFile], total: 5 };
  if (path === '/taxonomy') return taxonomyData;
  throw new Error(`Unexpected workbench request ${path}`);
};
context.fetch = () => Promise.resolve(previewResponse('image', 'image/jpeg', new Uint8Array([0xff, 0xd8, 0xff])));
run('api=wbApi;state.apiToken="wb-token";');

// Memories tab & detail drawer
await run('switchWorkspace("memories")');
assert.equal(elements.get('memories-body').children.length, 1);
assert.match(textOf(elements.get('memories-body')), /微积分与梯度讨论/);
await run('showMemoryDetail("mem-1", detailTrigger)');
assert.equal(elements.get('detail-dialog').open, true);
assert.equal(findElement(elements.get('detail-body'), n => n.tagName === 'SCRIPT'), undefined);
assert.match(textOf(elements.get('detail-body')), /请推导\s*梯度下降/);
run('$("detail-dialog").close()');

// Split-screen Review tab: left preview + right clause decision + learn_rule + batch adjudication
await run('switchWorkspace("review")');
assert.equal(elements.get('review-pending-badge').textContent, '2');
assert.equal(elements.get('review-pending-badge').classes.has('hidden'), false);
assert.equal(elements.get('review-workbench').classes.has('hidden'), false);
await new Promise(resolve => setImmediate(resolve));
assert.match(textOf(elements.get('review-preview-body')), /XOR 还原\(key=0x2a\) → JPG/);
assert.ok(findAllElements(elements.get('review-preview-body'), n => n.tagName === 'MARK').length >= 1);

// Submit override + learn_rule on first clause card
const firstClauseCard = elements.get('review-clauses-body').children[0];
const cardInputs = findAllElements(firstClauseCard, n => n.tagName === 'INPUT');
const [valInput, noteInput, learnCheckbox, learnTermInput] = cardInputs;
valInput.value = 'screenshot';
noteInput.value = '明显是终端截图';
learnCheckbox.checked = true;
learnTermInput.value = 'Traceback';
const overrideButton = findAllElements(firstClauseCard, n => n.tagName === 'BUTTON').find(b => b.textContent === '改判');
await click(overrideButton);
const decisionCall = wbApiCalls.find(c => c.path === '/reviews/decision');
assert.ok(decisionCall, 'Expected POST /reviews/decision');
assert.equal(decisionCall.body.decision, 'overridden');
assert.equal(decisionCall.body.final_value, 'screenshot');
assert.equal(decisionCall.body.learn_rule.term, 'Traceback');
assert.equal(decisionCall.body.learn_rule.rerun_uncertain, true);

const el = id => context.document.getElementById(id);
// Select pHash batch group & execute batch review
const groupPill = el('review-groups-list').children[0];
await click(groupPill);
assert.equal(el('review-batch-bar').classes.has('hidden'), false);
el('review-batch-decision').value = 'overridden';
el('review-batch-value').value = 'screenshot';
el('review-batch-note').value = '整组截图';
await click(el('submit-batch-review'));
const batchCall = wbApiCalls.find(c => c.path === '/reviews/batch');
assert.ok(batchCall, 'Expected POST /reviews/batch');
assert.equal(batchCall.body.batch_group_key, 'phash:cluster-1');
assert.equal(batchCall.body.final_value, 'screenshot');

// Rule overrides panel (GET, POST, PATCH)
await run('loadRuleOverrides()');
assert.equal(el('overrides-count').textContent, '1');
el('override-axis').value = 'topic';
el('override-code').value = 'STEM';
el('override-strength').value = 'strong';
el('override-term').value = '拉普拉斯变换';
el('override-rerun').checked = true;
await click(el('create-override-button'));
assert.ok(wbApiCalls.some(c => c.path === '/rules/overrides' && c.method === 'POST' && c.body.term === '拉普拉斯变换'));
const toggleBtn = findElement(el('overrides-list'), n => n.tagName === 'BUTTON');
await click(toggleBtn);
assert.ok(wbApiCalls.some(c => c.path === '/rules/overrides/ovr-1' && c.method === 'PATCH' && c.body.enabled === false));

// Dual-track finalized export authenticated downloads
const exportRequests = [];
context.fetch = (url, init) => {
  exportRequests.push({ url, auth: init.headers.Authorization });
  return Promise.resolve(new Response('{"ok":true}\n', {
    headers: { 'Content-Disposition': 'attachment; filename="final-export.jsonl"' }
  }));
};
await run('switchWorkspace("export")');
assert.equal(el('export-summary-cards').children.length, 4);
el('export-include-memories').checked = true;
await click(el('download-manifest-jsonl'));
await click(el('download-manifest-json'));
await click(el('download-restored-package'));
assert.deepEqual(
  exportRequests.map(r => r.url),
  [
    'https://dat-lab.example/preview/exports/manifest?format=jsonl&include_memories=true',
    'https://dat-lab.example/preview/exports/manifest?format=json&include_memories=true',
    'https://dat-lab.example/preview/exports/package?include_memories=true'
  ]
);
assert.ok(exportRequests.every(r => r.auth === 'Bearer wb-token'), 'Export downloads must send Bearer token.');

console.log('PASS: prefixed routes, details and lazy original previews, server filters, schema pagination, bounded chunk resume, duplicate identities, raw upload partial results, memories workspace, all 9 rich preview kinds, split-screen review/batch/learn_rule, rule overrides, and dual-track exports.');
