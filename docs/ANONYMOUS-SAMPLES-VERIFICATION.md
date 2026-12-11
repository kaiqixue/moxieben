# 免名单批量样本候选：验证记录

基线：`36fb5fd`。候选分支：`codex/anonymous-samples-20261211`。

复用主项目原有的未提交样本组实现，保留旧评分引擎。本候选补齐多图总大小、单图多作答拒绝误计、共用题目与教师要求传递、整批提交去重、人工参考零分、逐项失败信息、备注保存与真实可见导航。没有调整评分尺度。

## 已验证

- `python -m unittest test_practice_samples test_classroom_batch_import_ocr test_classroom_unified_grading test_platform_admin test_scoring_contract test_summary_bands test_practice_feedback test_workflow_optimization -v`：51 项通过，全部隔离临时 SQLite / Mock。
- `node scripts/check_practice_entry.cjs`：14 项通过，原单题切片函数签名保持。
- `node scripts/check_practice_samples.cjs`：12 项通过，标签、分隔线、空行、单列 CSV 引号/换行、提交错误提示与面包屑。
- `node --check`：practice-samples.js、practice.js、practice-image.js、practice-entry.js、app.js、workspace.js 通过。
- 匿名作文和概要文字、双图翻译可入队、保存建议、回看；教师正式分保持空；跨教师读写返回404。
- 人工参考分（含0分）、清空参考分、样本标签、分差、平均绝对分差和平均偏差计算通过；CSV有BOM与文字公式防护。
- 单张小于10MB、合计超过10MB的双图请求通过；每张仍受10MB校验。整批数量上限30张照片/50份文字。
- 同批相同提交标识重发不新增评分；缺输入、坏图片、失败/未知状态无自动付费重试。
- 三种图片题型均保留教师补充要求；明确的校验错误显示原因，网络中断提示先查历史；面包屑更新为批量样本页。
- 照片以教师提供的共用题目为准；多份作答放在一张样本图时不把第一份当整份样本成绩。

## 预览

地址：`http://127.0.0.1:55071/practice?view=samples`。

使用既有 `scripts/practice_server.py` 的合成账号：`test-practice@example.test` / `SyntheticPractice123`。

启动命令（从本候选目录执行）：

```powershell
& 'E:\工作项目\ai批改\.venv\Scripts\python.exe' -u scripts/preview_practice_samples.py --port 55071 --data-dir C:\Users\cqhep\mox-rule-audit-20261205\anonymous-samples-20261211\synthetic-data
```

预览只用合成模型，禁用外网连接；Mock计数保存在上述data-dir的`mock-calls.json`，运行日志在其上级目录。

## 尚未验证

浏览器控制工具拒绝导航，尚未完成教师页面端到端操作、控制台零错误和全组PDF打印排版检查。HTTP登录页健康可达并不等于页面交互验收。

真实模型、真实OCR、多图真实识别质量本轮均未调用、未验证。没有更新55060/5045/5000，未推送。

## 回退

候选在独立worktree和分支；原主项目已有未提交实现保留。回退本功能可停止55071候选进程并继续使用旧入口，无需修改任何数据库。需要旧源码时从`36fb5fd`另建新worktree，不在含有用户改动的目录reset/checkout覆盖。
