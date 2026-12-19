const {execFileSync} = require('node:child_process');
const path = require('node:path');
const cache = new Map();
require('node:fs').mkdirSync(path.resolve(__dirname, '../outputs'), {recursive:true});
module.exports = function renderIndex(root = path.resolve(__dirname, '..')) {
  if (!cache.has(root)) {
    const python = process.env.PRACTICE_PYTHON || path.join(root, '.venv', 'Scripts', 'python.exe');
    cache.set(root, execFileSync(python, ['-c', `
from flask import Flask, render_template
app = Flask(__name__)
app.config['PRACTICE_RELEASE'] = 'fixture'
with app.test_request_context():
    print(render_template('index.html', csrf_token='test', tenant_mode=False,
                          settings_available=True, teacher_login_enabled=False))
`], {cwd:root, encoding:'utf8', env:{...process.env, PYTHONIOENCODING:'utf-8'}}));
  }
  return cache.get(root);
};
