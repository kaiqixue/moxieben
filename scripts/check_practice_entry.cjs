'use strict';
// Minimal adapter checks; full teacher flows are recorded in ENTRY-VERIFICATION.md.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const nodes=new Map(),events={};
const document={querySelector:s=>nodes.get(s),addEventListener:(name,fn)=>events[name]=fn};
const sandbox={document,window:{addEventListener(){}},console,Map,URLSearchParams,location:{pathname:'/practice'},crypto:require('node:crypto').webcrypto};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync('static/practice-entry.js','utf8')+';this.adapter=PracticeEntry;',sandbox);
nodes.set('#entry-ocr-confirm',{hidden:true});nodes.set('#entry-verified',{checked:false});nodes.set('#entry-topic',{open:false});
const field=value=>({value,focus(){this.focused=true;}});
function form(kind,answer='A student answer.',question='A task.') {return {elements:{kind:field(kind),answer:field(answer),question:field(question),source_passage:field(''),key_points:field(''),template:field('')}};}
assert.throws(()=>sandbox.adapter.validate(form('essay','')),/学生作答/);
assert.equal(sandbox.adapter.validate(form('essay','A student answer.','')),true);
assert.equal(sandbox.adapter.validate(form('translation','He reads.','他读书。')),false);
assert.throws(()=>sandbox.adapter.validate(form('translation','He reads.','')),/中文原题/);
assert.equal(nodes.get('#entry-topic').open,true);
assert.throws(()=>sandbox.adapter.validate(form('summary')),/阅读原文/);
let f=form('summary');f.elements.source_passage.value='A reading passage.';assert.equal(sandbox.adapter.validate(f),false);
f.elements.key_points.value='A core point.';assert.equal(sandbox.adapter.validate(f),false);
assert.throws(()=>sandbox.adapter.validate(form('summary_cloze')),/概要填空模板/);
f=form('summary_cloze','s1: worked');f.elements.template.value='They {{s1}} together.';assert.equal(sandbox.adapter.validate(f),false);
nodes.get('#entry-ocr-confirm').hidden=false;
assert.throws(()=>sandbox.adapter.validate(form('essay')),/对照原图/);
nodes.get('#entry-verified').checked=true;assert.equal(sandbox.adapter.validate(form('essay')),false);
const tabs=sandbox.adapter.tabMarkup('application');assert.equal((tabs.match(/data-entry-kind=/g)||[]).length,7);assert.match(tabs,/kind=application[^>]*aria-current="page"/);assert.match(tabs,/view=samples/);
assert.equal(sandbox.adapter.slotAnswers('s1: worked','They {{s1}}.').s1,'worked');
assert.throws(()=>sandbox.adapter.slotAnswers('s2: worked','They {{s1}}.'),/空号/);
assert.throws(()=>sandbox.adapter.slotAnswers('s1: worked\ns1: run','They {{s1}}.'),/空号/);
console.log('14 entry adapter checks passed (no browser, no network).');
