(() => {
  const form = document.querySelector('#register-form, #login-form');
  const submitButton = form ? form.querySelector('button[type="submit"]') : null;
  const submitLabel = submitButton ? submitButton.textContent : '';

  document.querySelectorAll('.password-toggle').forEach((button) => {
    button.addEventListener('click', () => {
      const input = document.getElementById(button.getAttribute('aria-controls'));
      if (!input) return;
      const visible = input.type === 'password';
      input.type = visible ? 'text' : 'password';
      button.textContent = visible ? '隐藏' : '显示';
      button.setAttribute('aria-pressed', String(visible));
      button.setAttribute('aria-label', `${visible ? '隐藏' : '显示'}${input.name === 'confirm_password' ? '确认密码' : '密码'}`);
    });
  });

  if (form && submitButton) {
    form.addEventListener('submit', () => {
      submitButton.disabled = true;
      submitButton.setAttribute('aria-busy', 'true');
      submitButton.textContent = form.id === 'register-form' ? '正在注册…' : '正在登录…';
    });

    window.addEventListener('pageshow', () => {
      submitButton.disabled = false;
      submitButton.removeAttribute('aria-busy');
      submitButton.textContent = submitLabel;
    });
  }

  // 左侧精密阅卷题型切换（静默交互，不抢占登录注意力）
  const tabs = Array.from(document.querySelectorAll('.type-tab'));
  if (!tabs.length) return;

  const CASES = [
    {
      stat: '原卷手写识别 · OCR 98.6%',
      ocr: 'Not only the activity enriched our campus life, but it also made a stronger sense of teamwork.',
      band: '第五档（13–15分）',
      score: '13.5 <small>/ 15</small>',
      diff: 'Not only <del>the activity enriched</del> <ins>did the activity enrich</ins> our campus life, but it also <del>made</del> <ins>fostered</ins> a stronger sense of teamwork.',
      points: [
        { cls: 'is-fix', title: '语病定位 · 部分倒装', text: 'Not only 置于句首时，助动词 did 需提前且实义动词还原为 enrich。' },
        { cls: 'is-good', title: '表达建议 · 动宾搭配', text: '用 fostered 替代泛用动词 made，与 sense of teamwork 搭配更地道。' }
      ],
      rubric: [['内容', '4.5/5', 90], ['语言', '4.5/5', 90], ['组织', '4.5/5', 90]]
    },
    {
      stat: '原卷手写识别 · OCR 97.9%',
      ocr: 'Hearing the news, she stood freezing at the doorway, her eyes full of unexpected relief.',
      band: '第五档（21–25分）',
      score: '22.0 <small>/ 25</small>',
      diff: 'Hearing the news, she stood <del>freezing</del> <ins>frozen</ins> at the doorway, her eyes <del>full of</del> <ins>brimming with</ins> unexpected relief.',
      points: [
        { cls: 'is-fix', title: '语病定位 · 分词辨析', text: '描述主语“愣住”的状态应用过去分词 frozen，freezing 意为“极冷的”。' },
        { cls: 'is-good', title: '表达建议 · 情感描写', text: '用 brimming with 替代平庸表达 full of，更贴合续写画面与情绪张力。' }
      ],
      rubric: [['内容', '9.0/10', 90], ['语言', '8.5/10', 85], ['组织', '4.5/5', 90]]
    },
    {
      stat: '原卷手写识别 · OCR 99.1%',
      ocr: 'It is consistent practice what helps students turning complex grammar into natural expression.',
      band: '结构需核对',
      score: '4.0 <small>/ 5</small>',
      diff: 'It is consistent practice <del>what</del> <ins>that</ins> helps students <del>turning</del> <ins>turn</ins> complex grammar into natural expression.',
      points: [
        { cls: 'is-fix', title: '语病定位 · 强调句型', text: 'It is ... that ... 为固定强调结构，不可用 what 替代引导词 that。' },
        { cls: 'is-fix', title: '语病定位 · 动词搭配', text: 'help sb. (to) do sth. 后接不定式原形 turn，不可接动名词 turning。' }
      ],
      rubric: [['句型', '1.5/2', 75], ['语义', '1.5/2', 75], ['拼写', '1.0/1', 100]]
    }
  ];

  const statEl = document.getElementById('ocr-stat');
  const ocrEl = document.getElementById('ocr-text');
  const bandEl = document.getElementById('band-text');
  const scoreEl = document.getElementById('score-num');
  const diffEl = document.getElementById('diff-sentence');
  const pointsEl = document.getElementById('points-grid');
  const rubricEl = document.getElementById('rubric-inline');

  tabs.forEach((tab) => {
    tab.addEventListener('click', () => {
      const c = CASES[Number(tab.dataset.sample)];
      if (!c) return;
      tabs.forEach((t) => t.setAttribute('aria-selected', String(t === tab)));
      if (statEl) statEl.textContent = c.stat;
      if (ocrEl) ocrEl.textContent = c.ocr;
      if (bandEl) bandEl.textContent = c.band;
      if (scoreEl) scoreEl.innerHTML = c.score;
      if (diffEl) diffEl.innerHTML = c.diff;
      if (pointsEl) {
        pointsEl.innerHTML = c.points.map((p) => (
          `<div class="note-col"><span class="note-title ${p.cls}">${p.title}</span><span class="note-desc">${p.text}</span></div>`
        )).join('');
      }
      if (rubricEl) {
        rubricEl.innerHTML = c.rubric.map((r) => (
          `<div class="rubric-chip"><span>${r[0]}</span><strong>${r[1]}</strong><i style="width:${r[2]}%"></i></div>`
        )).join('');
      }
    });
  });
})();
