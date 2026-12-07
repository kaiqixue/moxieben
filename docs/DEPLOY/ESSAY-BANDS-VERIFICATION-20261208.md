# 作文定档候选续接验收

本轮复用已经完成的实现，未再叠加评分模块。候选评分源码为 `d0c5b2ee41569830cfc211f970107982da80bff1`；接入提交为 `2ebc0b51183488263c5504e8ca5286f4459d0b41`；接入前回退点为 `ff8f3f214bb49faf3b5d6abf0e595eef4e9786e3`。

## 已落地规则

新建普通作文冻结 `practice-essay-bands-v2`：内容10、语言10、组织5，先定档再以0.5分微调。模型每维提交档位、实际分数及依据，程序检验预算与档位、加总并保存。错误清单解释档位，不逐错累计扣分。旧题仍沿用已冻结的旧版，不改写历史建议或正式分。

字数由程序计算，总分调整与三维原分分开显示。用户确认“不足80词额外降档暂缓”，明确的2分字数调整仍执行；原细则“低于要求50%归内容五档”的独立条件保留。应用文格式按最新用户细则归内容；同根因不能再扣组织。

半分档位空隙、含称呼落款的词数计算、自定义字数区间的轻微偏离窗口，均沿用上一检查点的公开试行口径，待老师终审。此版本不声称已经核实为官方细则。

## 本次实际验证

- 39项相关测试通过：`test_essay_bands test_practice_writing_recheck test_scoring_contract`，9.428秒。
- 在候选导出源码再跑23项兼容测试通过：`test_essay_text test_practice_natural_score test_practice_workspace`，27.037秒。
- 无头真实浏览器操作隔离Mock页面：一次点击25/25，三维10/10/5，七项雷达；编辑隐藏旧分、撤销恢复、刷新保分；正式分null，生成细则0次，评分器1次Mock，外部请求0。1440宽和390宽均无横向溢出，页面JS异常0。
- 原中断时看到的准备题目表单未在本次加载、编辑和刷新中复现成页面错误；不据此另写补丁。

以下为人工构造的模型判断，用于验证程序，不是模型评分准确率；6分、8分是该次构造档位分，不是每次漏项扣4分、语法错扣2分：

| 对照 | 内容 | 语言 | 组织 | 总分 |
|---|---:|---:|---:|---:|
| 三维满档满分 | 10 | 10 | 5 | 25 |
| 遗漏邀请，内容三档 | 6 | 10 | 5 | 21 |
| 再有独立语法问题，语言二档 | 6 | 8 | 5 | 19 |
| 同一语法问题重复出现在清单 | 6 | 8 | 5 | 19 |
| 将该语法问题再归组织扣分 | 6 | 8 | 待核 | 无总分，保留有效分项 |

非法半分、超预算或档位不符拒绝；坏的可选批注不挡合法评分。上述同错保护只证明已验证的结构化根因与归属，不能保证识破所有自然语言误判。

## 既有真实回复的离线回放

只读 `FIRST-REPLAY.json`，没有新模型请求，也没有写回旧库。技术解析可恢复23.5＝9.5＋9.5＋4.5。该原回复仍有质量问题：语言评语提到原文不存在的 `awakened`，并把正确表达的可选润色写进词汇评价。不能用“回放有分”声称评分已经与教师一致；未擅自替模型改档或加分。

## 独立入口与复现

预览： http://127.0.0.1:55065/practice

这是明确的模拟验收入口，只验证流程；账号 `accept@example.test`，密码 `Synthetic123`，不是日常test账号。运行源码目录：`C:/Users/cqhep/mox-rule-audit-20261205/essay-band-validation/src`，来自候选Git导出。独立数据目录：同级 `mock-final-data`。

从该源码目录运行（现有进程仍在，不要重复启动）：

```powershell
& 'E:/工作项目/ai批改/.venv/Scripts/python.exe' -u scripts/preview_mox_accept_wt.py --direct --port 55065 --data 'C:/Users/cqhep/mox-rule-audit-20261205/essay-band-validation/mock-final-data'
& 'E:/工作项目/ai批改/.venv/Scripts/python.exe' -m unittest test_essay_bands test_practice_writing_recheck test_scoring_contract
& 'E:/工作项目/ai批改/.venv/Scripts/python.exe' 'C:/Users/cqhep/mox-rule-audit-20261205/essay-band-validation/verify_candidate.py'
```

同级证据：`PAGE-CHECK.json`、`OFFLINE-CHECK.json`、`candidate-scored.png`；`check-page.cjs`为可重跑页面脚本，只连55065。反复执行会新增合成试批，Mock计数不会清零。

回退只需从上述前版Git提交另行导出到独立目录运行；不要对脏工作区执行reset/checkout。候选归档 `source-fixed.tar` 保留。当前工作区原有未提交修改未纳入本轮报告提交。

## 边界

本轮未更新55060、5045、5000，未推送，未触碰正式成绩，未新发收费评分或OCR。55064旧真实验收计数保留为1次。本轮不扩图片、抄袭外部检索、蓝思测量或双向细目表后台。独立真实评分复验及教师口径校准仍待下一步，不把Mock输出作为用户真实作文评分。
