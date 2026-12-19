# 作文中性提示词重写计划

目标：复用已生效的10/10/5分档标准，删除预填分、高档示例与重复纠偏指令；保持一次评分、半分计分及现有安全校验，不暗示本篇应为17分。

- [x] 写失败测试：没有预填score、band_id或雷达值；原题、教师要求和学生文本完整保留。
- [x] 重写essay_bands.prompt，评分细则只从冻结数据读取一次；采用字段说明，不给已评分样例。
- [x] 跑分档、旧版兼容、存储与本地回执复核测试；原始模型判断不改写。
- [x] 验证后更新55060的提示词模块，保留备份和原调用计数；新建试批使用新提示词。
- [x] 记录真实评分质量仍需同模型对照验证；测试通过不等同模型尺度已经合格。

范围：essay_bands.py、对应测试及本说明。不开新评分引擎，不改三维预算/档位边界，不修改历史记录和正式成绩。中性提示词仍须满足现有引文和严重标记边界，不能通过放松校验凑分。

实际检查：先运行新增测试，旧提示词因预填score失败；改写后70项通过，36.539秒。指令正文1469→1048字符，三处预填score归零，预选band_id和雷达示例值去除。真正发送的正文另见 ESSAY-PROMPT-NEUTRAL-V1.md。

复跑：`python -m unittest test_essay_bands test_practice_writing_recheck test_scoring_contract test_essay_text test_practice_natural_score test_practice_workspace`。

版本：输出合同仍为practice-essay-bands-v2；提示词修订为essay-holistic-neutral-v1，新建题来源notes保留该修订，实际请求快照仍记录prompt_hash。两者分别表示“怎样解析结果”与“本次怎样向模型提问”。回退基线bee40e4（实际评分代码ce3c9ea）。

本轮未注入17分、B类或这篇的期望档位，不让程序替模型改判。多题真实评分、同模型新旧提示词A/B尚未执行；不宣称删除示例已经证明评分更准。

运行交付：提示词源码提交 `d9dc780c3db112cb4a3dce199ca402c19102c05c`。55060仅替换essay_bands.py；SOURCE与purpose同步修订。首次安装前检查发现读取编码错误，尚未替换源码；显式采用UTF-8后安装通过，无历史回执或成绩写入。

回退点：`C:/Users/cqhep/mox-rule-audit-20261205/percent-unit-live-30d65fb/before-neutral-prompt-20261208-203348/`。保存实际旧模块、SOURCE、purpose、启动文件、计数及数据库备份。若回退模块须同步对应SOURCE和purpose，无需回退数据库。

更新后：HTTP200；原账号、设置、试批、attempts、receipts、review_events、jobs行值摘要不变；累计调用计数与更新前相同（本轮模型请求0次）。从实际运行源码生成新题提示词确认含新修订且无预填分。详情：运行目录 `neutral-prompt-update.json`。5000/5045不动，不推送。
