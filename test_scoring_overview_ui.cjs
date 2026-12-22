const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const ctx = vm.createContext({document: {addEventListener() {}}, escapeHTML: String, badge: String});
vm.runInContext(fs.readFileSync('static/scoring.js', 'utf8'), ctx);

function render({state = 'confirmed', final = 500, suggested = null, adoptedRun = null, ai = null} = {}) {
  const question = {question_id: 1, number: 1, kind: 'translation', state,
    score_v2: {teacher_final_score_cents: final, suggested_score_cents: suggested},
    native: {ai_result: ai, teacher_confirmation: {source_ai_run_id: adoptedRun}}};
  ctx.data = {assignment: {id: 1}, jobs: [], questions: [], student_count: 1,
    students: [{submission_id: 1, name: '样卷', student_code: 'QA01', questions: [question]}]};
  return vm.runInContext('Scoring.overviewHTML(data)', ctx);
}

const ai = {ai_run_id: 7, stale: true, suggested_score: 4.5};
const confirmed = render({adoptedRun: 7, ai, final: 450});
assert.match(confirmed, /已采纳 AI 建议 <strong>4\.5<\/strong> \/ 最终 <strong>4\.5/);
assert.doesNotMatch(confirmed, /data-score-select="1:1"|data-score-action="(?:adopt|batch-adopt)"/);
assert.match(render({adoptedRun: 7, ai: {...ai, suggested_score: 0}, final: 0}), /已采纳 AI 建议 <strong>0/);
assert.match(render({ai}), /AI <strong>—<\/strong> \/ 最终 <strong>5/);
assert.match(render({adoptedRun: 6, ai}), /AI <strong>—/);
const pending = render({state: 'succeeded', final: null, suggested: 450});
assert.match(pending, /AI <strong>4\.5<\/strong> \/ 最终 <strong>—/);
assert.match(pending, /data-score-select="1:1"/);
console.log('PASS translation overview: adopted, zero, manual, different run, pending');
