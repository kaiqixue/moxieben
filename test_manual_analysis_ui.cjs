// Run with node test_manual_analysis_ui.cjs. No server or external calls.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const root={};
const ctx=vm.createContext({document:{addEventListener(){}},state:{routeVersion:1},
  Workspace:{header:()=>'',analysisHref:()=>''},location:{search:''},URLSearchParams,
  $:()=>root,kindNames:{},numberText:String,escapeHTML:String});
vm.runInContext(fs.readFileSync(process.argv[2]||'static/analysis.js','utf8'),ctx);
async function render(ai,final){
  const q={number:1,kind:'translation',points:5,question_id:1,
    scored_count:Number(ai!=null),confirmed_count:Number(final!=null),
    avg_ai_score:ai,min_ai_score:ai,max_ai_score:ai,avg_final_score:final,
    students:ai==null&&final==null?[]:[{submission_id:1,student_code:'QA02',student_name:'样卷',ai_score:ai,final_score:final}]};
  ctx.api=async()=>({counts:{expected:2,final:q.confirmed_count,wrong_answers:0,pending_questions:1},
    writing_analysis:{questions:[q],total_scored_units:q.scored_count,total_confirmed_units:q.confirmed_count}});
  await vm.runInContext('Analysis.render(1)',ctx);
  const text=root.innerHTML.replace(/<[^>]*>/g,' ');
  assert.doesNotMatch(text,/undefined|null|NaN|请先在「成绩」页完成批量批改/);
  assert.equal(text.includes('AI 参考均分'),ai!=null);
  assert.equal(text.includes('教师最终均分'),final!=null);
  assert.equal(text.includes('QA02'),ai!=null||final!=null);
  return text;
}
(async()=>{
  for(const score of [4.5,0]){
    const text=await render(null,score);
    assert.match(text,/已计分 +1 \/ 2/);
    assert.ok(text.includes('教师最终分 '+score));
    assert.doesNotMatch(text,/尚无|最高 \/ 最低/);
  }
  assert.match(await render(3,null),/AI 建议分 3/);
  assert.match(await render(3,4.5),/AI 建议分 3.*教师最终分 4.5/);
  assert.match(await render(null,null),/尚无.*教师/);
  console.log('PASS manual, zero, AI only, mixed and empty analysis');
})().catch(e=>{console.error(e.message.slice(0,240));process.exitCode=1});
