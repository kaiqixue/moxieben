'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/practice.js', 'utf8');
const start = source.indexOf('  function identifyOrdinaryTask(text){');
const end = source.indexOf('\n  let createKey=', start);
assert(start >= 0 && end > start);
const classify = vm.runInNewContext('(' + source.slice(start, end).trim() + ')');
for (const [text, expected] of [
  ['假定你是李华，请给交换生写一封英文邮件。推荐一个安静的地方。', 'essay'],
  ['Write an email to your friend about a school activity.', 'essay'],
  ['请翻译：尽管天气很冷，他还是决定步行去学校。', 'translation'],
  ['请把下面这句话翻成英文：她昨天写了一封邮件。', 'translation'],
  ['请把这句英文翻译成中文：I love reading.', 'unsupported'],
  ['请选择正确答案：太阳从哪一边升起？', 'unsupported'],
  ['请写一篇英文演讲稿，介绍一种减少浪费的方法。', 'essay'],
  ['尽管天气很冷，他还是决定步行去学校。', ''],
  ['请翻译下面句子，然后写一封邮件给朋友。', ''],
  ['Choose the correct answer.', '']
]) assert.equal(classify(text), expected, text);
console.log('9 detection cases passed');
