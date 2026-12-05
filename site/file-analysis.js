import taxonomy from './taxonomy.json';
import { sha256 } from '@noble/hashes/sha256';
import { classifyTextTopic, collectTextValues, markupText } from './topic-classification.js';
export const SAMPLE_BYTES=65536;
const TEXT_PREVIEW_LIMIT=2048;
const dialect='https://json-schema.org/draft/2020-12/schema';
export function safeName(value) {
 const basename=String(value||'').replace(/\\/g,'/').split('/').pop();
 const cleaned=basename.replace(/[\u0000-\u001f\u007f]/g,'').replace(/\p{Surrogate}/gu,'\ufffd');
 return [...cleaned].slice(0,255).join('')||'unnamed.dat';
}
export const extOf=name=>{const i=name.lastIndexOf('.');return i>0?name.slice(i+1).toLowerCase().slice(0,32):'';};
export function classify(b,fileSize,name){
 const out={file_size:fileSize,magic_bytes:[...b.slice(0,32)].map(x=>x.toString(16).padStart(2,'0')).join(''),printable_ratio:0,sample_bytes:b.length,encoding:null,detected_type:'unknown',mime_type:'application/octet-stream',confidence:'unknown',status:'unsupported',error_message:'Unknown format. Original bytes remain available.'};
 if(!b.length)return {...out,detected_type:'empty',error_message:'Empty file.'};
 const starts=(...xs)=>xs.every((v,i)=>b[i]===v);
 const signatures=[
 [starts(37,80,68,70,45),'pdf','application/pdf'],[starts(80,75,3,4)||starts(80,75,5,6)||starts(80,75,7,8),'zip','application/zip'],
 [starts(137,80,78,71,13,10,26,10),'png','image/png'],[starts(255,216,255),'jpeg','image/jpeg'],[starts(71,73,70,56,55,97)||starts(71,73,70,56,57,97),'gif','image/gif'],[starts(31,139),'gzip','application/gzip'],[starts(55,122,188,175,39,28),'7z','application/x-7z-compressed'],[starts(82,97,114,33,26,7),'rar','application/vnd.rar'],[starts(83,81,76,105,116,101,32,102,111,114,109,97,116,32,51,0),'sqlite','application/vnd.sqlite3'],[starts(79,103,103,83),'ogg','application/ogg'],[starts(73,68,51),'mp3','audio/mpeg']];
 if(starts(66,77)&&b.length>=26){
  const header=new DataView(b.buffer,b.byteOffset,b.byteLength);
  const pixelOffset=header.getUint32(10,true),dibSize=header.getUint32(14,true);
  if(dibSize>=12&&pixelOffset>=14+dibSize&&pixelOffset<fileSize)signatures.push([true,'bmp','image/bmp']);
 }
 if(starts(82,73,70,70)&&b[8]===87&&b[9]===65&&b[10]===86&&b[11]===69)signatures.push([true,'wav','audio/wav']);
 if(starts(82,73,70,70)&&b.length>=16&&String.fromCharCode(...b.subarray(8,12))==='WEBP'&&
  ['VP8 ','VP8L','VP8X'].includes(String.fromCharCode(...b.subarray(12,16))))signatures.push([true,'webp','image/webp']);
 if(starts(208,207,17,224,161,177,26,225))signatures.push([true,'ole','application/x-ole-storage']);
 if(b.length>=12&&b[4]===102&&b[5]===116&&b[6]===121&&b[7]===112)signatures.push([true,'iso_media','application/octet-stream']);
 const sig=signatures.find(x=>x[0]);if(sig)return {...out,detected_type:sig[1],mime_type:sig[2],confidence:'signature',status:'ok',error_message:null};
 const complete=fileSize<=b.length;
 const encoding=starts(255,254)?'utf-16le':starts(254,255)?'utf-16be':'utf-8';
 let text;try{text=new TextDecoder(encoding,{fatal:true}).decode(b,{stream:!complete});}catch{return out;}
 const controls=(text.match(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f-\u009f]/g)||[]).length;
 out.printable_ratio=Number((1-controls/Math.max(1,text.length)).toFixed(4));
 if(controls/text.length>.02||text.includes('\0'))return out;
 let type='text',mime='text/plain';
 if(complete){try{JSON.parse(text);type='json';mime='application/json';}catch{}}
 if(type==='text'&&/^\s*(<!doctype\s+html|<html\b)/i.test(text)){type='html';mime='text/html';}
 if(type==='text'&&/^\s*<\?xml\b/.test(text)){type='xml';mime='application/xml';}
 if(type==='text'){
  const extension=extOf(name);
  const tabular=['csv','tsv'].includes(extension)?extension:detectedTable(text,complete);
  if(tabular){type=tabular;mime=type==='csv'?'text/csv':'text/tab-separated-values';}
 }
 return {...out,detected_type:type,mime_type:mime,encoding,confidence:'heuristic',status:'ok',error_message:null};
}
function infer(values,depth=0){
 if(depth>5)return {};
 const types=[...new Set(values.map(v=>v===null?'null':Array.isArray(v)?'array':typeof v==='object'?'object':typeof v==='number'?(Number.isInteger(v)?'integer':'number'):typeof v))];
 if(types.includes('number')&&types.includes('integer'))types.splice(types.indexOf('integer'),1);
 const out={type:types.length===1?types[0]:types.sort()};
 const objects=values.filter(v=>v&&typeof v==='object'&&!Array.isArray(v));
 if(objects.length){
  const columns=new Map();
  for(const object of objects){
   for(const [key,value] of Object.entries(object)){
    if(!columns.has(key))columns.set(key,[]);
    columns.get(key).push(value);
   }
  }
  out.properties=Object.fromEntries([...columns].map(([key,values])=>[key,infer(values,depth+1)]));
  const required=[...columns].filter(([,values])=>values.length===objects.length).map(([key])=>key).sort();
  if(required.length)out.required=required;
  out.additionalProperties=true;
 }
 const arrays=values.filter(Array.isArray);if(arrays.length){const entries=arrays.flatMap(v=>v);out.items=entries.length?infer(entries,depth+1):{};}
 return out;
}
function csv(text,delimiter,complete){
 const rows=[];
 let fields=[],cell='',state='start',valid=true;
 function finishCell(){
  fields.push(cell);
  cell='';
  state='start';
 }
 function finishRow(){
  finishCell();
  rows.push({fields,valid});
  fields=[];
  valid=true;
 }
 for(let i=0;i<text.length;i++){
  const c=text[i];
  if(state==='quoted'){
   if(c==='"'&&text[i+1]==='"'){cell+='"';i++;}
   else if(c==='"')state='closed';
   else cell+=c;
  }else if(c===delimiter)finishCell();
  else if(c==='\r'||c==='\n'){
   finishRow();
   if(c==='\r'&&text[i+1]==='\n')i++;
  }else if(c==='"'&&state==='start')state='quoted';
  else {
   if(c==='"'||state==='closed')valid=false;
   cell+=c;
   state='unquoted';
  }
 }
 const trailing=fields.length>0||state!=='start';
 const unfinished=trailing&&(!complete||state==='quoted');
 if(trailing&&!unfinished)finishRow();
 return {rows,unfinished,unterminatedQuote:complete&&state==='quoted'};
}
function uniqueHeaders(headers){
 const names=headers.map(h=>h.trim());
 return names.length>0&&names.every(Boolean)&&new Set(names).size===names.length;
}
function detectedTable(text,complete){
 const possible=[['tsv','\t'],['csv',',']].filter(([,separator])=>{
  if(!text.includes(separator))return false;
  const {rows,unterminatedQuote}=csv(text,separator,complete);
  const headers=rows[0]?.fields||[];
  return !unterminatedQuote&&rows.length>=3&&headers.length>1&&uniqueHeaders(headers)&&
   rows.every(row=>row.valid&&row.fields.length===headers.length);
 });
 return possible.length===1?possible[0][0]:null;
}
export function analysisFor(meta,sample){
 const complete=meta.file_size<=sample.length;
 const evidence={scope:'file_content',byte_start:0,byte_end:sample.length,file_bytes:meta.file_size,coverage:complete?'whole_file':'prefix_only'};
 const result={contract_version:'file-analysis-1.0.0',format:meta.detected_type,status:meta.status,evidence_scope:'file_content',sample_bytes:sample.length,evidence,review:{status:'pending'},usage:{training:'not_authorized',rag:'review_required'},extraction_note:'At most 64 KiB inspected. Whole small JSON, table cells and readable text can supply topic evidence. PDF/image/archive samples require extraction outside this Worker.'};
 let observed=null,contentSchema=null,extractStatus='unsupported',topicText=null;const rules=[];
 rules.push({rule_id:'format-v1',field:'header_or_text',operator:'signature_or_text_heuristic',expected:'recognized header, valid UTF-8, or UTF-16 with a byte order mark',result:meta.detected_type==='unknown'?'unknown':'pass',reason:`${meta.detected_type}; ${meta.confidence}`,evidence});
 if(['utf-8','utf-16le','utf-16be'].includes(meta.encoding)){
 const text=new TextDecoder(meta.encoding).decode(sample,{stream:!complete});
 if(meta.detected_type==='json'&&complete){try{observed=JSON.parse(text);contentSchema={$schema:dialect,...infer([observed])};topicText=collectTextValues(observed);extractStatus='complete';}catch{extractStatus='failed';}}
 else if(['csv','tsv'].includes(meta.detected_type)){
 const parsed=csv(text,meta.detected_type==='tsv'?'\t':',',complete),rows=parsed.rows;
 const headers=rows[0]?.fields||[],validHeader=rows[0]?.valid&&uniqueHeaders(headers);
 const data=rows.slice(1),good=data.filter(r=>r.valid&&r.fields.length===headers.length);
 const bad=data.length-good.length;
 const clean=validHeader&&bad===0&&!parsed.unterminatedQuote;
 const trailing=parsed.unterminatedQuote?'unclosed quote at end of file':parsed.unfinished?'unfinished prefix row excluded':'no unfinished row';
 rules.push({rule_id:'tabular-columns-v1',field:'header_and_rows',operator:'unique_headers_and_consistent_width',expected:'Nonempty unique headers; valid quoting and consistent column counts',result:clean?'pass':'fail',reason:`${headers.length} columns; ${bad} malformed or inconsistent sampled rows; ${trailing}`,evidence});
 if(validHeader&&good.length){observed=good.slice(0,100).map(r=>Object.fromEntries(headers.map((h,i)=>[h,r.fields[i]])));contentSchema={$schema:dialect,type:'array',items:infer(observed)};topicText=collectTextValues(good.slice(0,100).map(row=>row.fields));extractStatus=complete&&clean?'complete':'partial';result.row_sample_count=good.length;}
 else extractStatus='insufficient_data';
 }else {
  observed=text.slice(0,TEXT_PREVIEW_LIMIT).replace(/[\uD800-\uDBFF]$/u,'');
  if(observed.length<text.length)result.observed_sample_truncated=true;
  if(['html','xml'].includes(meta.detected_type))topicText=markupText(text);
  else if(/^\s*[\[{]/u.test(text)){
   const lines=text.split(/\r?\n/u);
   if(!complete)lines.pop();
   try{if(lines.filter(line=>line.trim()).length>=2)topicText=collectTextValues(lines.filter(line=>line.trim()).map(line=>JSON.parse(line)));}catch{}
  }else topicText=text;
  contentSchema={$schema:dialect,type:'string',description:`Observed ${meta.encoding.toUpperCase()} ${meta.detected_type} prefix; no semantic field extraction.`};
  extractStatus=complete?'complete':'partial';
 }
 }
 const metadataOnly=!contentSchema;
 if(metadataOnly){contentSchema={$schema:dialect,type:'object',title:`${meta.detected_type} file envelope`,description:'Metadata envelope only; no schema inferred for the binary body.',properties:{detected_type:{const:meta.detected_type},mime_type:{const:meta.mime_type},file_size:{type:'integer',minimum:0}},required:['detected_type','mime_type','file_size'],additionalProperties:false};observed={detected_type:meta.detected_type,mime_type:meta.mime_type,file_size:meta.file_size};}
 rules.push({rule_id:'coverage-v1',field:'sample_bytes',operator:'equals_file_bytes',expected:meta.file_size,result:complete?'pass':'unknown',reason:complete?'All bytes were available to bounded inspection.':'Only the prefix was inspected; unseen fields and rows remain unknown.',evidence});
 result.extraction_status=extractStatus;
 result.classification=classifyTextTopic(topicText,{kind:meta.detected_type,coverage:evidence.coverage});
 const canonical=v=>Array.isArray(v)?v.map(canonical):v&&typeof v==='object'?Object.fromEntries(Object.keys(v).sort().map(k=>[k,canonical(v[k])])):v;
 const fingerprint=[...sha256(new TextEncoder().encode(JSON.stringify(canonical(contentSchema))))].map(x=>x.toString(16).padStart(2,'0')).join('');
 result.schema={schema_fingerprint:fingerprint,candidates:[{name:'observed',purpose:metadataOnly?'Metadata envelope; no body schema inferred.':'Structure observed within inspected bytes.',json_schema:contentSchema,selection_criteria:rules,evidence,review_status:'pending'}]};
 result.selection_criteria=rules;result.observed_sample=observed;return result;
}
export const taxonomyInfo=taxonomy;
