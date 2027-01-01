# 如何核对公开记录

本页对应 MuseAgent 1.3.1。材料均为虚构数据。以下是固定回归用例的运行结果，无法据此估算真实采购中的正确率。它们也包含开发时已知的案例和为验证具体改动而设计的对照题。

## 先区分三个过程

| 过程 | 程序做了什么 | 可检查的内容 |
| --- | --- | --- |
| 固定单价核算 | 点算原件，再运行 `csv_summary` 和 `calculate`，不请求模型 | [16 次输入、工具结果和复算依据](results/purchase.json) |
| 单表用量 | 模型选择读表工具，程序按原件复算，必要时补算，依据核验字段交付 | [包装材料用量工具记录](results/loop.json) |
| 离线回放 | 脚本给出可控回复，运行真实的权限、工具和验收逻辑 | [回放汇总](results/replay.json) |

固定单价核算使用 8 张不同的表，每张分别提供普通请求与带工具提示的请求。16 次均按顺序完成汇总和计算，答案同时给出了正确的总件数和金额，模型请求为零。异常输入、原件变化和不一致的工具结果另由 [应用测试](../tests/test_purchases.py) 检查。

包装材料示例中，模型读到三批产品（17、28、36 件），计算每件使用 23 克时的总用量。记录包含工具请求、下一轮接收到的内容和最终答复。复核程序检查顺序及数值，[明确要求计算器](results/loop.json)和[未指定工具名](results/loop-open.json)的两条实录中，千问均完成读表但没有提出计算请求，程序依据原件调用计算器并回传，再按核验字段生成最终数字。`formula_source=controller` 记录了补算，`repair=missing_formula` 说明原因。单次记录不能代表每次都会采取相同路径。

## 用独立仓库核对十项固定任务

[打开验收页](https://wangshuai521-githu.github.io/agent-evidence-handbook/verify.html) · [千问记录](results/evidence-qwen.json) · [无模型记录](results/evidence-offline.json) · [复测方法](reproduce.md)

十项检查覆盖包装用量、小数单价、重复批次、承诺与过期、审批改稿、拒绝、模拟写入失败和移除依据。程序在临时目录运行，每项使用独立 SQLite 工作区。千问版有 4 项请求模型，实际共请求 6 次。其余 5 项走规则、1 项脚本驱动。无模型版的请求数为 0。两份记录在手册的独立评分程序下均为 10/10。审批决定均为脚本模拟。此处不使用下方 50 场景成绩作分母，也不把两套数据相加。

## 50 个工作流，各运行 3 轮

测试环境为 Windows x64、Python 3.14、本机 llama.cpp b13691 CPU、Qwen3.5-2B Q4_K_M。运行时间与硬件、推理进程是否预热和同时运行的任务有关。

| 指标 | 本机应用，按需调用 Qwen | 脚本回放 |
| --- | ---: | ---: |
| 最终符合预期 | 150 / 150 | 150 / 150 |
| 首次通过 | 140 / 150 | 141 / 150 |
| 三轮都首次通过的场景 | 46 / 50 | 47 / 50 |
| 三轮都最终通过的场景 | 50 / 50 | 50 / 50 |
| 自动修订次数 | 7 | 6 |
| 测试脚本模拟人工修改次数 | 3 | 3 |
| 实际请求模型的任务 | 111 | 0 |
| 模型请求次数 | 114 | 0 |
| 单次流程耗时中位数 | 1.348 秒 | 0.030 秒 |
| 单次流程耗时 P95 | 5.430 秒 | 0.110 秒 |

[本机汇总](results/local.json) · [本机逐条记录](results/local.jsonl) · [回放汇总](results/replay.json) · [回放逐条记录](results/replay.jsonl) · [用例定义](../eval_cases.py) · [判定逻辑](../evaluate.py)

同一套 50 个场景重复 3 次，涵盖正常检索、资料缺失、长文定位、业务变体、条款与数值方向、条件冲突、拒绝写入、中断恢复和交付验收。首次通过要求判定无误且无自动修订和模拟人工改动。最终符合预期包含正确拒绝、要求补充材料和恢复等结果。审批由测试脚本在临时工作区执行，无法代表真实人工复核的时间成本。

本机这轮首次通过比脚本回放少 1 次。脚本预设了响应和若干故障，适合检查程序能否按预期处理。这个对照无法判断千问能否提高真实业务的成功率。若要比较收益，应先留出未参加开发的同一批业务样本，再让现行人工流程、纯规则方案和模型辅助方案在相同条件下处理，由不了解版本的审核人对照原件及实际结果评分，同时记录处理时间与返工成本。

## 承诺核查与消息草稿

- [30 组对照](results/terms.json)有 26 组正反材料，另 4 组用于检查无关邻行是否干扰结论。60 条均符合当前预期。判定读取报告首段，区分“找到匹配措辞”和“需要复核”，不测法律效力，也不保证全文没有其他问题。[额外反例](../tests/test_terms.py)检查单价与运费混淆、相邻限制、正文加粗、不同型号和收件人身份等场景。
- [会后跟进](results/six.json)使用 3 份虚构笔记，以两个会话完成 6 个任务，重复 3 轮。18 次符合定义的检查项，包含 6 份审批草稿。对真实文本仍要复核时间、语气、身份和业务条件，尤其是生成模型补写的上下文。
- 复读中间版本的一份跟进稿时，发现“您好！澄光视觉这边有少量样品想寄给您做验证，方便安排吗？”把收件方写成寄件人。原有检查只覆盖明确的自我介绍，给了通过。现在程序与展商题评分器分别检查主语，另测“感谢澄光视觉的演示，我们想寄几件样品给您验证，方便吗？”等正确说法。见[这次错误的回归测试](../tests/test_terms.py)。
- 规则覆盖有限，长文、扫描件、多个主体和复杂的条件例外可能需要人工定位。未检出某一表述无法证明现实中不存在该承诺。

## 为什么换一批材料后还要再修

十项验收通过后再准备 70 个虚构场景。1.3.0 的原始报价判定中，有五条应复核却被标记为措辞匹配，分别涉及港币结算、等待签署、报价草案、相似商号和订货量门槛。未要求模型参与。经修订，1.3.1 通过全部 20 条。它们已参与规则开发，只能用来检查已知行为。

| 题型 | 1.3.0 | 1.3.1 | 判定方法 |
| --- | ---: | ---: | --- |
| 报价措辞 | 15 / 20 | 20 / 20 | 5 条相关措辞和 15 条应复核的材料，逐条核对是否应提示匹配 |
| 正常批次 | 40 / 40 | 40 / 40 | 比较件数和整数分，允许末尾零省略 |
| 异常批次 | 10 / 10 | 10 / 10 | 空值、负数、小数件数、重复批次和空批次各两张，应停止合计 |

[固定材料与目标](../examples/scope_cases.json) · [修订前](results/scope-1.3.0.json) · [修订后](results/scope-1.3.1.json) · [对照原文](https://wangshuai521-githu.github.io/agent-evidence-handbook/verify.html#comparison)

执行 `python -B -X utf8 examples/scope_regression.py --check` 重跑并和当前版本记录逐项比较。要复核旧版，在一个空目录解压 1.3.0 源码，只复制新版的 `examples/scope_cases.json` 和 `examples/scope_regression.py` 到旧版的 examples 目录，运行 `python -B -X utf8 examples/scope_regression.py --out previous.json`。预期列出五条 REVIEW 并以 1 退出。手册的 `tools/scope.py` 独立检查题目与数值，未引用执行侧的通过标志。

核查只识别有限的自然语言结构。关联范围可以延伸到前后三行，遇到其他明确主体或章节会收窄。上下文远距离引用、别名、图片印章、后续变更和合同生效均需人工回查。

## 在项目根目录复现

无模型可运行 Python 单元测试、固定表格任务和离线回放。Windows 可直接双击 **运行离线验收.cmd**。测试与示例使用临时目录，结果默认写入 `eval-results/`。指定输出文件的脚本要求使用尚不存在的文件，避免覆盖已有记录。

```powershell
python -B -X utf8 -m unittest discover -s tests -v
python -B -X utf8 evaluate.py --repeat 3
python -B -X utf8 examples/purchase_suite.py --local --out eval-results/purchase.json
python -B -X utf8 examples/contrast.py
python -B -X utf8 examples/check_records.py
```

安装 Node.js 22 或更新版本后，可单独检查网页计算逻辑。打开网页版无需安装 Node.js。

```powershell
node --test tests/test_site.cjs
```

安装本机模型后可重新执行真实推理。不同硬件或采样过程可能改变用词和工具顺序。若单次实录不满足脚本要求，脚本会报告 `REVIEW`，请直接检查生成的记录。

```powershell
python -B -X utf8 evaluate.py --local --repeat 3
python -B -X utf8 examples/loop_trace.py --local --out eval-results/loop.json
python -B -X utf8 examples/loop_trace.py --local --open-task --out eval-results/loop-open.json
python -B -X utf8 examples/study_six.py --rounds 3 --out eval-results/six.json
```

## 记录维护

`examples/check_records.py` 重算汇总，检查工作流与运行指纹、批次输入摘要、工具结果、会话顺序和公开演示数据。汇总检查通过只说明记录内部一致。修改规则后应重新生成相关记录，审阅脱敏内容，再用 `python -B examples/site_records.py` 刷新网页数据。请勿提交个人工作区或原始业务日志。
