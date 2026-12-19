'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const practiceSrc=fs.readFileSync('static/practice.js','utf8');
const imageSrc=fs.readFileSync('static/practice-image.js','utf8');

// Syntax check both scripts without executing DOM boot.
new vm.Script(practiceSrc,{filename:'static/practice.js'});
new vm.Script(imageSrc,{filename:'static/practice-image.js'});

// Evaluate pure Practice helpers in an isolated sandbox.
const listeners={};
const sandbox={
  document:{addEventListener(n,fn){listeners[n]=fn;},querySelector:()=>null,querySelectorAll:()=>[],getElementById:()=>null},
  window:{addEventListener(){},print(){}},
  location:{pathname:'/practice',search:''},
  URLSearchParams,Map,Set,Array,Object,JSON,Number,String,Boolean,Math,Date,RegExp,Error,
  $:()=>null,$$:()=>[],
  escapeHTML:s=>String(s??'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'),
  numberText:n=>String(Number(n)),
  dateText:s=>String(s||''),
  api:async()=>({}),
  busyAction:async(_,fn)=>fn(),
  Nav:{patchURL(){}},
  state:{routeVersion:1,busy:false},
  PracticeEntry:{prepare(){},loaded(){},result(){},grading(){},chrome(){}},
  PracticeBatch:{hasDirty:()=>false},
};
vm.createContext(sandbox);
const Practice=vm.runInContext(practiceSrc+';Practice;',sandbox);

const sampleItem={
  owner_id:1,
  question:{kind:'essay',scoring_mode:'writing',points:25,context:'Write an email to Sam.',writing_config:JSON.stringify({requirements:'Write an email to Sam.'})},
  transcript:'I was responsible for water the plants. Some leaves was yellow.',
  projection:{applicability:'valid',suggested_score_cents:2000,max_points_cents:2500,component_scores_cents:{content:900,language:750,organization:350},scoring_dimensions:{content:1000,language:1000,organization:500}},
  binding:{standard:{definition:{source_metadata:{source_version:'practice-essay-bands-v2'}}}},
  comparison:{score:19,reason:'INTERNAL_TEACHER_NOTE_DO_NOT_PRINT'},
  native:{ai_result:{
    prompt_version:'practice-essay-bands-v2',
    prompt_revision:'essay-unified-20261210-v3',
    template_binding:'frozen',
    word_count:11,
    word_range:[120,150],
    word_count_penalty_enabled:false,
    feedback:'叙事完整，基础语法有两处错误。',
    next_steps:['优先订正动名词与主谓一致。'],
    component_reviews:{
      content:{band_id:'b1',score_cents:900,reason:'主题集中。'},
      language:{band_id:'b2',score_cents:750,reason:'两处基础语法错。'},
      organization:{band_id:'b2',score_cents:350,reason:'结构清晰。'},
    },
    errors:[
      {quote:'responsible for water the plants',suggestion:'responsible for watering the plants',explanation:'介词后接动名词',advanced:'in charge of watering the plants'},
      {quote:'Some leaves was yellow',suggestion:'Some leaves were yellow',explanation:'主谓一致错误'},
    ],
    radar_indicators:{relevance:90,development:85,vocabulary:78,grammar:70,variety:75,coherence:82,structure:82},
  }},
};

const fullHtml=Practice.buildStudentReportHtml(sampleItem,{includeRadar:true,includeAdvanced:true});
assert.match(fullHtml,/英语作文批改反馈（学生版）/);
assert.match(fullHtml,/20 \/ 25 分/);
assert.match(fullHtml,/内容（一档）/);
assert.match(fullHtml,/responsible for water the plants<sup>\[1\]<\/sup>/);
assert.match(fullHtml,/Some leaves was yellow<sup>\[2\]<\/sup>/);
assert.match(fullHtml,/in charge of watering the plants/);
assert.match(fullHtml,/优先订正动名词与主谓一致/);
assert.match(fullHtml,/作文三维评分雷达图/);
assert.doesNotMatch(fullHtml,/INTERNAL_TEACHER_NOTE_DO_NOT_PRINT/);
assert.doesNotMatch(fullHtml,/essay-unified-20261210-v3/);
assert.doesNotMatch(fullHtml,/template_binding/);

const compactHtml=Practice.buildStudentReportHtml(sampleItem,{includeRadar:false,includeAdvanced:false});
assert.doesNotMatch(compactHtml,/作文三维评分雷达图/);
assert.doesNotMatch(compactHtml,/in charge of watering the plants/);

// Shanghai summary student report: A-F bands, copying checks, faithfulness, compression tip, optional sample_summary.
const summaryItem={
  owner_id:1,
  question:{kind:'summary',scoring_mode:'strict',points:10,context:'Summarize in no more than 60 words.',writing_config:JSON.stringify({requirements:'Summarize in no more than 60 words.',source_passage:'Passage.'})},
  transcript:'Many people feel sad after holidays.',
  projection:{applicability:'valid',suggested_score_cents:750,max_points_cents:1000,component_scores_cents:{content:400,language:350},scoring_dimensions:{content:500,language:500}},
  binding:{standard:{definition:{source_metadata:{source_version:'practice-summary-shanghai-v1'}}}},
  native:{ai_result:{
    prompt_version:'practice-summary-shanghai-v1',
    word_count:63,word_max:60,word_range:[null,60],
    feedback:'主旨清晰，略超字数。',
    next_steps:['压缩次要细节并改写照搬短语。'],
    compression_tip:'删去冗余定语即可控制在60词以内。',
    sample_summary:'SAMPLE_REFERENCE_SUMMARY_TEXT',
    component_reviews:{
      content:{band_id:'B',score_cents:400,reason:'覆盖主要要点。'},
      language:{band_id:'B',score_cents:350,reason:'表述连贯。'},
    },
    coverage:[{requirement:'主旨概括',verdict:'met',evidence:'Many people feel sad'}],
    copying_checks:[{student_quote:'post-holiday blues',classification:'acceptable_term',explanation:'核心术语合理保留。'}],
    faithfulness_issues:[{kind:'extraneous_info',quote:'I think so.',explanation:'原文未提及个人观点。'}],
  }},
};
const sumDefault=Practice.buildStudentReportHtml(summaryItem,{});
assert.match(sumDefault,/英语概要写作批改反馈（学生版）/);
assert.match(sumDefault,/内容（B档）/);
assert.match(sumDefault,/照抄与改写建议/);
assert.match(sumDefault,/专名\/术语保留（不扣分）/);
assert.match(sumDefault,/忠实度与去冗余提示/);
assert.match(sumDefault,/超词精简建议/);
assert.doesNotMatch(sumDefault,/SAMPLE_REFERENCE_SUMMARY_TEXT/);
const sumWithSample=Practice.buildStudentReportHtml(summaryItem,{includeSample:true});
assert.match(sumWithSample,/SAMPLE_REFERENCE_SUMMARY_TEXT/);

// Ensure PracticeImage uses unified Practice helpers and print button.
assert.match(imageSrc,/Practice\.scoreBars/);
assert.match(imageSrc,/Practice\.scoreRadar/);
assert.match(imageSrc,/Practice\.openStudentReport/);
assert.match(imageSrc,/data-img-print/);
assert.match(imageSrc,/PracticeEntry\.chrome/);

console.log('20 student report & unified image UI checks passed');
