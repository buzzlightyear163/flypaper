import {build} from 'esbuild';import {cpSync,mkdirSync,rmSync,writeFileSync} from 'node:fs';
import {pages} from './src/pages.mjs';
rmSync('dist',{recursive:true,force:true});mkdirSync('dist');cpSync('public','dist',{recursive:true});
await build({entryPoints:{home:'src/home.js',fly:'src/flypage.js',treasury:'src/treasury.js',plain:'src/plain.js'},outdir:'dist/js',bundle:true,splitting:true,format:'esm',minify:true,target:'es2022'});
for(const [f,html] of Object.entries(pages))writeFileSync(`dist/${f}.html`,html);
