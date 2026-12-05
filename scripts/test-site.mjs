import { Miniflare } from 'miniflare';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';
const root=new URL('../',import.meta.url),digest=b=>createHash('sha256').update(b).digest('hex');
const mf=new Miniflare({modules:true,scriptPath:fileURLToPath(new URL('dist/server/index.js',root)),compatibilityDate:'2026-10-08',d1Databases:['DB'],r2Buckets:['BUCKET']});
const results=[];
const req=(path,options)=>mf.dispatchFetch('https://test.invalid'+path,options);
async function api(path,options,status=200){const r=await req(path,options);assert.equal(r.status,status,`${path}: ${await r.clone().text()}`);return r.json();}
async function check(name,fn){await fn();results.push(name);console.log('PASS '+name);}
const post=body=>({method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(body)});
const outputs=[];
try{
 const db=await mf.getD1Database('DB');
 const files=(await fs.readdir(new URL('drizzle/',root))).filter(x=>x.endsWith('.sql')).sort();
 for(const name of files){const sql=await fs.readFile(new URL('drizzle/'+name,root),'utf8');for(const statement of sql.split('--> statement-breakpoint')){if(statement.trim())await db.prepare(statement).run();}}
 await check('health and resumable config',async()=>{assert.equal((await api('/health')).status,'ok');const c=await api('/config');assert.equal(c.resumable_uploads,true);assert.equal(c.reprocess,true);assert.equal(c.original_preview,true);assert.equal(c.chunk_bytes,8388608);});
 await check('bundled frontend assets match source bytes',async()=>{
  for(const [path,file] of [['/','index.html'],['/static/app.js','app.js'],['/static/styles.css','styles.css'],['/static/favicon.svg','favicon.svg']]){
   const response=await req(path);
   assert.equal(response.status,200);
   if(path==='/'){
    const csp=response.headers.get('content-security-policy');
    assert.match(csp,/img-src 'self' data: blob:/);
    assert.match(csp,/frame-src blob:/);
   }
   assert.equal(await response.text(),await fs.readFile(new URL('backend/static/'+file,root),'utf8'));
  }
 });
 const batch=(await api('/batches',{method:'POST'})).batch_id;
 async function upload(name,bytes,mappedName){
  let s=await api('/uploads',post({filename:name,size:bytes.length,mapped_name:mappedName,batch_id:batch}),201);
  for(let offset=0,n=1;offset<bytes.length;offset+=s.chunk_bytes,n++){const part=bytes.subarray(offset,offset+s.chunk_bytes);await api(`/uploads/${s.upload_id}/parts/${n}`,{method:'PUT',headers:{'x-chunk-sha256':digest(part)},body:part});}
  const done=await api(`/uploads/${s.upload_id}/complete`,{method:'POST'});const f=done.files[0];assert.equal(f.sha256,digest(bytes));const downloaded=await req(`/files/${f.id}/download`);assert.equal(digest(Buffer.from(await downloaded.arrayBuffer())),digest(bytes));assert.equal(f.source_filename,name);if(mappedName)assert.equal(f.original_name,mappedName);
  const a=await api(`/files/${f.id}/analysis`),schemas=await api(`/files/${f.id}/schemas`);assert.ok(schemas.schema.candidates[0].json_schema.$schema.endsWith('/2020-12/schema'));assert.ok(schemas.selection_criteria.length>=2);assert.equal(a.analysis.review.status,'pending');assert.ok(a.analysis.classification.classifier_version);assert.deepEqual(a.analysis.classification.tasks,[]);outputs.push({name,analysis:a.analysis});return {s,f,a:a.analysis};
 }
 await check('PDF/JPEG/PNG/ZIP/unknown/empty originals and mapped DAT',async()=>{
  for(const [name,bytes,mapped,type] of [
   ['a.dat',Buffer.from('%PDF-1.4\nsynthetic fixture\n%%EOF'),'paper.pdf','pdf'],
   ['a.dat',Buffer.from([255,216,255,224,0,0]),'photo.jpg','jpeg'],
   ['img.dat',Buffer.from([137,80,78,71,13,10,26,10,0]),null,'png'],
   ['z.dat',Buffer.from([80,75,5,6,...new Array(18).fill(0)]),'bundle.zip','zip'],
   ['unknown.dat',Buffer.from([0,1,2,3,255]),null,'unknown'],
   ['empty.dat',Buffer.alloc(0),null,'empty']]){const {f}=await upload(name,bytes,mapped);assert.equal(f.detected_type,type);const alt=await req(`/files/${f.id}/download?name=detected`);assert.equal(alt.status,200);if(type==='pdf')assert.match(alt.headers.get('content-disposition'),/pdf/);}
 });
 await check('JSON nested/mixed/null/prototype keys and distinct fingerprints',async()=>{
  const x=await upload('nested.json',Buffer.from('{"__proto__":{"safe":true},"items":[{"a":1},{"a":null,"b":[true,"x"]}]}'));
  const s=x.a.schema.candidates[0].json_schema;assert.equal(Object.hasOwn(s.properties,'__proto__'),true);assert.deepEqual(s.properties.items.items.properties.a.type,['integer','null']);
  const y=await upload('nested.json',Buffer.from('{"__proto__":{"safe":true},"items":[{"a":"s"}]}'));assert.notEqual(x.a.schema.schema_fingerprint,y.a.schema.schema_fingerprint);
  const reordered=await upload('reordered.json',Buffer.from('{"items":[{"b":[true,"x"],"a":null},{"a":1}],"__proto__":{"safe":true}}'));
  assert.equal(reordered.a.schema.schema_fingerprint,x.a.schema.schema_fingerprint);
  for(const length of [100,1000]){const fixture=[...Array.from({length},(_,i)=>i),'late string'];const late=await upload(`heterogeneous-${length+1}.json`,Buffer.from(JSON.stringify(fixture)));assert.equal(late.a.extraction_status,'complete');assert.deepEqual(late.a.schema.candidates[0].json_schema.items.type,['integer','string']);assert.deepEqual(late.a.observed_sample,fixture);}
  const wide=Object.fromEntries(Array.from({length:125},(_,i)=>[`field_${i}`,i]));const wideFile=await upload('wide.json',Buffer.from(JSON.stringify(wide)));assert.equal(Object.keys(wideFile.a.schema.candidates[0].json_schema.properties).length,125);
 });
 await check('CSV quoted rows / malformed headers / large prefix explicit coverage',async()=>{
  const x=await upload('data.csv',Buffer.from('name,note\r\nA,"line 1\nline 2"\r\nB,"hello, world"\r\n'));assert.equal(x.a.row_sample_count,2);assert.equal(x.a.schema.candidates[0].json_schema.type,'array');
  const bad=await upload('bad.csv',Buffer.from('a,a\n1,2\n'));assert.equal(bad.a.extraction_status,'insufficient_data');assert.equal(bad.a.selection_criteria.find(r=>r.rule_id==='tabular-columns-v1').result,'fail');
  const large=await upload('long.json',Buffer.from(JSON.stringify({data:'x'.repeat(70000)})));assert.equal(large.a.evidence.coverage,'prefix_only');assert.notEqual(large.a.extraction_status,'complete');
  assert.equal(large.a.observed_sample.length,2048);assert.equal(large.a.observed_sample_truncated,true);
  const rescanned=await api(`/files/${large.f.id}/reprocess`,{method:'POST'});
  assert.equal(rescanned.analysis.evidence.byte_end,65536);
  assert.equal(rescanned.analysis.evidence.coverage,'prefix_only');
 });
 await check('text encoding, tabular detection from content and malformed quote evidence',async()=>{
  const records='姓名\t编号\r甲\t001\r乙\t002';
  const tsv=await upload('table.dat',Buffer.from('\ufeff'+records,'utf16le').swap16());
  assert.equal(tsv.f.detected_type,'tsv');
  assert.equal(tsv.f.encoding,'utf-16be');
  assert.deepEqual(tsv.a.observed_sample,[{姓名:'甲',编号:'001'},{姓名:'乙',编号:'002'}]);
  const csv=await upload('table.dat',Buffer.from('name,id\nA,001\nB,002\n'));
  assert.equal(csv.f.detected_type,'csv');
  const malformed=await upload('malformed.csv',Buffer.from('name,id\nA,001\nB"oops",002\nC,"unclosed'));
  assert.equal(malformed.a.extraction_status,'partial');
  assert.deepEqual(malformed.a.observed_sample,[{name:'A',id:'001'}]);
  assert.equal(malformed.a.selection_criteria.find(r=>r.rule_id==='tabular-columns-v1').result,'fail');
  const blank=await upload('blank.csv',Buffer.from('name,  \nA,001\n'));
  assert.equal(blank.a.extraction_status,'insufficient_data');
  const text=await upload('plain.dat',Buffer.from('真实文本','utf8'));
  assert.equal(text.a.observed_sample,'真实文本');
  const downloaded=await req(`/files/${text.f.id}/download?name=detected`);
  assert.match(downloaded.headers.get('content-disposition'),/plain\.txt$/);
 });
 await check('multipart interrupted/resumed/repeated chunk/conflict/missing checksum',async()=>{
  const bytes=Buffer.alloc(8388608+123,65),s=await api('/uploads',post({filename:'large.dat',size:bytes.length}),201),part=bytes.subarray(0,s.chunk_bytes),headers={'x-chunk-sha256':digest(part)};
  await api(`/uploads/${s.upload_id}/parts/1`,{method:'PUT',headers,body:part});
  const resumed=await api(`/uploads/${s.upload_id}`);assert.equal(resumed.parts.length,1);
  assert.equal((await api(`/uploads/${s.upload_id}/parts/1`,{method:'PUT',headers,body:part})).already_received,true);
  const altered=Buffer.alloc(part.length,66);await api(`/uploads/${s.upload_id}/parts/1`,{method:'PUT',headers:{'x-chunk-sha256':digest(altered)},body:altered},409);
  await api(`/uploads/${s.upload_id}/complete`,{method:'POST'},409);
  await api(`/uploads/${s.upload_id}/parts/2`,{method:'PUT',body:bytes.subarray(s.chunk_bytes)},422);
  await api(`/uploads/${s.upload_id}/parts/2`,{method:'PUT',headers:{'x-chunk-sha256':digest(bytes.subarray(s.chunk_bytes))},body:bytes.subarray(s.chunk_bytes)});
  const done=await api(`/uploads/${s.upload_id}/complete`,{method:'POST'});assert.equal(done.files[0].sha256,digest(bytes));
  const twice=await api(`/uploads/${s.upload_id}/complete`,{method:'POST'});assert.equal(twice.files[0].id,done.files[0].id);
 });
 await check('large 48 MiB file downloads exactly and reports its media preview limit',async()=>{
  const bytes=Buffer.alloc(48*1024*1024+17,84);
  bytes.set(Buffer.from('%PDF-1.4'));
  const {f}=await upload('big.dat',bytes);
  assert.equal(f.file_size,bytes.length);
  await api(`/files/${f.id}/preview`,undefined,413);
 });
 await check('original preview sniffs real bytes and serves media or inert text with bounded reads',async()=>{
  async function preview(f,kind,mime,expected,{encoding=null,truncated=false}={}){
   const response=await req(`/files/${f.id}/preview`);
   assert.equal(response.status,200);
   assert.equal(response.headers.get('content-type'),'application/octet-stream');
   assert.equal(response.headers.get('content-disposition'),'attachment');
   assert.equal(response.headers.get('cache-control'),'private, no-store');
   assert.equal(response.headers.get('x-content-type-options'),'nosniff');
   assert.equal(response.headers.get('x-preview-kind'),kind);
   assert.equal(response.headers.get('x-preview-mime'),mime);
   assert.equal(response.headers.get('x-preview-encoding'),encoding);
   assert.equal(response.headers.get('x-preview-truncated'),truncated?'1':'0');
   assert.equal(Number(response.headers.get('content-length')),expected.length);
   assert.deepEqual(Buffer.from(await response.arrayBuffer()),expected);
  }
  const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aD1sAAAAASUVORK5CYII=','base64');
  const image=await upload('original.dat',png,'confusing.json');
  await db.prepare("UPDATE files SET detected_type='unknown',mime_type='application/octet-stream' WHERE id=?").bind(image.f.id).run();
  await preview(image.f,'image','image/png',png);
  const webp=Buffer.from('UklGRh4AAABXRUJQVlA4TBEAAAAvAAAAAAfQ//73v/+BiOh/AAA=','base64');
  const webpFile=await upload('photo.dat',webp);
  assert.equal(webpFile.f.detected_type,'webp');
  await preview(webpFile.f,'image','image/webp',webp);
  const pdf=Buffer.alloc(70000,32);
  pdf.set(Buffer.from('%PDF-1.4\n'));
  const document=await upload('document.dat',pdf);
  await preview(document.f,'pdf','application/pdf',pdf);
  const html=Buffer.from('<!doctype html><html><p>源文件预览</p></html>');
  const htmlFile=await upload('page.html',html);
  await preview(htmlFile.f,'text','text/plain',html,{encoding:'utf-8'});
  const utf16=Buffer.from('\ufeff文本示例','utf16le');
  const utf16File=await upload('document.dat',utf16);
  await preview(utf16File.f,'text','text/plain',utf16,{encoding:'utf-16le'});
  const longText=Buffer.from('中文字'.repeat(8000));
  const longFile=await upload('long.dat',longText);
  await preview(longFile.f,'text','text/plain',longText.subarray(0,65536),{encoding:'utf-8',truncated:true});
  const zip=await upload('zip.dat',Buffer.from([80,75,5,6,...new Array(18).fill(0)]));
  await api(`/files/${zip.f.id}/preview`,undefined,415);
  const r2=await mf.getR2Bucket('BUCKET');
  await r2.delete(`originals/${image.f.id}`);
  await api(`/files/${image.f.id}/preview`,undefined,410);
 });
 await check('validation, safe names, abort, catalog and filtered pagination',async()=>{
  await api('/uploads',post({filename:'x',size:-1}),400);await api('/uploads',post(null),400);await api('/uploads',post({filename:'x',size:256*1024*1024+1}),400);await api('/files?limit=NaN',undefined,400);
  const s=await api('/uploads',post({filename:'../../outside.dat',mapped_name:'../safe.pdf',size:1}),201);assert.equal(s.filename,'outside.dat');assert.equal(s.mapped_name,'safe.pdf');await api(`/uploads/${s.upload_id}`,{method:'DELETE'});assert.equal((await api(`/uploads/${s.upload_id}`)).state,'aborted');
  assert.ok((await api('/schemas')).schemas.length>0);const list=await api('/files?type=pdf');assert.ok(list.files.every(f=>f.detected_type==='pdf'));const bySchema=await api('/files?schema='+outputs[0].analysis.schema.schema_fingerprint);assert.ok(bySchema.total>0);const b=await api('/batches/'+batch);assert.ok(b.succeeded>=10);
 });
 await check('interrupted abort can be retried before or after multipart cleanup',async()=>{
  const bucket=await mf.getR2Bucket('BUCKET');
  for(const cleanupFinished of [false,true]){
   const upload=await api('/uploads',post({filename:'cancel.dat',size:1}),201);
   const path=`/uploads/${upload.upload_id}`;
   await db.prepare("UPDATE upload_sessions SET state='aborting' WHERE id=?").bind(upload.upload_id).run();
   if(cleanupFinished){
    const record=await db.prepare('SELECT r2_key,multipart_id FROM upload_sessions WHERE id=?').bind(upload.upload_id).first();
    await bucket.resumeMultipartUpload(record.r2_key,record.multipart_id).abort();
   }
   await api(`${path}/complete`,{method:'POST'},409);
   assert.equal((await api(path,{method:'DELETE'})).state,'aborted');
   assert.equal((await api(path,{method:'DELETE'})).state,'aborted');
   assert.equal((await api(path)).state,'aborted');
  }
 });
 await check('mapped-name search, Unicode download names and group counts',async()=>{
  const uploadName='source_100%.dat';
  const {f}=await upload(uploadName,Buffer.from('plain sample'),'display.dat');
  for(const query of ['_100%','display.dat']){
   const result=await api('/files?q='+encodeURIComponent(query));
   assert.deepEqual(result.files.map(file=>file.id),[f.id]);
   assert.equal(result.files[0].source_filename,uploadName);
   assert.equal(result.files[0].mapped_name,'display.dat');
   assert.equal(Object.hasOwn(result.files[0],'analysis_json'),false);
  }
  const unicodeName='x'.repeat(254)+'📁';
  const unicode=await upload(unicodeName,Buffer.from('text'));
  const response=await req(`/files/${unicode.f.id}/download`);
  assert.equal(decodeURIComponent(response.headers.get('content-disposition').split("''")[1]),unicodeName);
  const catalog=await api('/schemas');
  for(const group of catalog.schemas){
   const listed=await api(group.filter_url);
   assert.equal(listed.total,group.file_count);
   assert.ok(listed.files.every(file=>file.detected_type===group.detected_type&&file.schema_fingerprint===group.schema_fingerprint));
  }
 });
 await check('rescan persists legacy analysis without altering originals or mappings',async()=>{
  const source='legacy_source.dat',mapped='legacy.csv',bytes=Buffer.from('name,id\nA,001\n');
  const {f}=await upload(source,bytes,mapped);
  await db.prepare("UPDATE files SET analysis_json='{',detected_type='unknown' WHERE id=?").bind(f.id).run();
  const unindexed=(await api('/schemas')).schemas.find(group=>group.detected_type==='unknown'&&group.schema_fingerprint===null);
  assert.ok(unindexed);
  assert.deepEqual((await api(unindexed.filter_url)).files.map(file=>file.id),[f.id]);
  const recovered=await api(`/files/${f.id}/analysis`);
  assert.equal(recovered.analysis.source_filename,source);
  assert.equal((await api(`/files/${f.id}`)).schema_fingerprint,null);
  const rerun=await api(`/files/${f.id}/reprocess`,{method:'POST'});
  assert.equal(rerun.job.state,'completed');
  assert.equal(rerun.analysis.source_sha256,digest(bytes));
  assert.equal(rerun.analysis.mapped_name,mapped);
  const metadata=await api(`/files/${f.id}`);
  assert.equal(metadata.detected_type,'csv');
  assert.equal(metadata.id,f.id);
  assert.equal(metadata.schema_fingerprint,rerun.analysis.schema.schema_fingerprint);
  assert.equal(metadata.created_at,f.created_at);
  const downloaded=await req(`/files/${f.id}/download`);
  assert.equal(digest(Buffer.from(await downloaded.arrayBuffer())),f.sha256);
  const again=await api(`/files/${f.id}/reprocess`,{method:'POST'});
  assert.deepEqual(again,rerun);
  await api(unindexed.filter_url).then(result=>assert.equal(result.total,0));
  const empty=await upload('rescan-empty.dat',Buffer.alloc(0));
  assert.equal((await api(`/files/${empty.f.id}/reprocess`,{method:'POST'})).analysis.format,'empty');
 });
 await check('upload classifies readable samples, supports topic filtering and respects user-only JSON',async()=>{
  const plain=await upload('neutral.dat',Buffer.from('以 太 坊的智能合约与链上交易涉及市场和银行。'));
  assert.deepEqual(plain.f.topic_codes,['CRYPTO_BLOCKCHAIN']);
  assert.ok(plain.a.classification.label_evidence.some(item=>item.term==='以太坊'));
  const table=await upload('table.csv',Buffer.from('name,note\nA,formative assessment\nB,lesson plan\n'));
  assert.deepEqual(table.f.topic_codes,['EDUCATION_TEACHING']);
  const chat=await upload('chat.json',Buffer.from(JSON.stringify({messages:[{role:'assistant',content:'Artificial intelligence and machine learning'},{role:'user',content:'大学申请和大学招生'}]})));
  assert.deepEqual(chat.f.topic_codes,['COLLEGE_APPLICATION']);
  const empty=await upload('blockchain.doc',Buffer.from('Ready for review.'));
  assert.deepEqual(empty.f.topic_codes,[]);
  assert.equal(empty.f.topic_status,'insufficient_evidence');
  assert.ok((await api('/files?topic=unclassified')).files.some(file=>file.id===empty.f.id));
  assert.deepEqual((await api('/files?topic=CRYPTO_BLOCKCHAIN')).files.map(file=>file.id),[plain.f.id]);
  assert.deepEqual((await api('/files?topic=CRYPTO_BLOCKCHAIN&q=missing')).files,[]);
  await api('/files?topic=wrong',undefined,400);
 });
 await check('extracted sample is hash-bound and survives reprocess without storing extract text',async()=>{
  const image=await upload('evidence.dat',Buffer.from([137,80,78,71,13,10,26,10,6]));
  assert.equal(image.f.topic_status,'unsupported');
  const path=`/files/${image.f.id}`;
  const body={source_sha256:image.f.sha256,text:'Synthetic unused marker. Sleep hygiene and medication dosage.',extractor:'image_ocr',scope:'sampled'};
  await api(`${path}/topic-evidence`,post({...body,source_sha256:'0'.repeat(64)}),409);
  await api(`${path}/topic-evidence`,post({...body,extractor:'unregistered'}),400);
  const result=await api(`${path}/topic-evidence`,post(body));
  assert.equal(result.analysis.classification.topics[0].code,'HEALTH_WELLBEING');
  assert.equal(result.analysis.classification.input.extractor,'image_ocr');
  assert.equal(result.analysis.schema.schema_fingerprint,image.a.schema.schema_fingerprint);
  assert.doesNotMatch(JSON.stringify(result),/unused marker/);
  assert.deepEqual((await api(`${path}/reprocess`,{method:'POST'})).analysis.classification,result.analysis.classification);
  assert.equal((await api(path)).topic_status,'classified');
 });
 await fs.mkdir(new URL('test-results/',root),{recursive:true});await fs.writeFile(new URL('test-results/site-analysis-fixtures.json',root),JSON.stringify(outputs,null,2));await fs.writeFile(new URL('test-results/site-api-results.json',root),JSON.stringify({status:'PASS',checks:results},null,2));
 console.log(`PASS ${results.length} integration scenarios; synthetic fixtures only.`);
}finally{await mf.dispose();}
