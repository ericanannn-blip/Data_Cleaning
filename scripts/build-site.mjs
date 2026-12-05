import fs from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { build } from 'esbuild';
const assets={
 __INDEX_HTML__:'index.html',
 __APP_JS__:'app.js',
 __STYLES_CSS__:'styles.css',
 __FAVICON_SVG__:'favicon.svg',
};
const [template,...entries]=await Promise.all([
 fs.readFile(new URL('../site/worker.template.js',import.meta.url),'utf8'),
 ...Object.entries(assets).map(async ([token,file])=>[token,JSON.stringify(await fs.readFile(new URL('../backend/static/'+file,import.meta.url),'utf8'))]),
]);
const embedded=new Map(entries);
const source=template.replace(/__INDEX_HTML__|__APP_JS__|__STYLES_CSS__|__FAVICON_SVG__/g,token=>embedded.get(token));
await fs.mkdir(new URL('../.build/',import.meta.url),{recursive:true}); await fs.writeFile(new URL('../.build/worker.js',import.meta.url),source);
await fs.mkdir(new URL('../dist/server/',import.meta.url),{recursive:true});
await build({stdin:{contents:source,resolveDir:fileURLToPath(new URL('../site/',import.meta.url)),sourcefile:'worker.js'},bundle:true,format:'esm',platform:'browser',target:'es2022',outfile:fileURLToPath(new URL('../dist/server/index.js',import.meta.url))});
console.log('Built Worker bundle at dist/server/index.js');
