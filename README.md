# MuseAgent

**能回查原件、复算采购明细、在写入前让你改稿的本地助手。**

[在线试算](https://wangshuai521-githu.github.io/MuseAgent/) · [独立验收](https://wangshuai521-githu.github.io/agent-evidence-handbook/verify.html) · [下载 1.3.1 源码包](https://github.com/wangshuai521-githu/MuseAgent/releases/download/v1.3.1/MuseAgent-1.3.1.zip) · [版本说明与校验值](https://github.com/wangshuai521-githu/MuseAgent/releases/tag/v1.3.1) · [操作手册](使用说明.md) · [运行原理](docs/architecture.md) · [复现记录](docs/evaluation.md) · [MIT](LICENSE)

[![MuseAgent 批次核算，示例 73 件共 1,971 元](docs/images/cover.png)](https://wangshuai521-githu.github.io/MuseAgent/)

A local-first Python agent for checking supplier claims, verifying purchase totals and reviewing file writes. The [browser demo](https://wangshuai521-githu.github.io/MuseAgent/) works without an account, a model or an API key.

## 从一条可复测的记录开始

打开 **[《可核验的 Agent》独立验收页](https://wangshuai521-githu.github.io/agent-evidence-handbook/verify.html)**，试着把 1,863 克写成 1,813 克，或删掉报价过期的那一行。验收代码在另一个仓库，对照预先保存的原件、算式与回执重新计算。浏览网页无需安装，不会唤起作者的电脑。

- **核验已有记录**。网页版和离线手册都能打开十项固定虚构任务。千问实录有 4 项共 6 次模型请求，5 项由规则处理，1 项由脚本驱动。审批动作由脚本模拟。
- **自己执行**。在空目录解压本项目，在项目根目录运行 `python -B -X utf8 examples/evidence_run.py --out offline.json`，把生成的文件导入验收页。装好模型后，改用 `python -B -X utf8 examples/evidence_run.py --qwen --out qwen.json` 进行实际推理。详细说明见[复测协议](docs/reproduce.md)。
- **不用在自己的电脑装模型**。Fork 本公开仓库，检查工作流与账户额度后，在自己的 Actions 页面手动运行 **Evidence run**，明确选择 `qwen` 才安装模型。只执行固定虚构样例，不接收外部任务。也可把[复测指令](https://wangshuai521-githu.github.io/agent-evidence-handbook/reproduce.txt)交给有执行权限的 Agent。

## 从一张采购表开始

[先看五条误判](https://wangshuai521-githu.github.io/agent-evidence-handbook/verify.html#comparison)。上一版把“晴岑仪表”与“望岑仪表”的同价报价混淆。修订后，20 条追加报价的预期处置由 15 条改善到 20 条。该批样本已参与修复，只作回归对照。另有 40 张正常表和 10 张异常表，两版均正确处理。

供应商发来三批货，数量依次是 13、26、34 件，每件 27 元。你可以直接在[网页](https://wangshuai521-githu.github.io/MuseAgent/)修改数字、查看每批小计，确认后下载 TXT 明细。页面在浏览器内计算，切换原件时展示随版本保存的核查记录。

要核对自己的文件，请在 **Windows x64** 本机使用。安装 [Python 3.11 或更高版本](https://www.python.org/downloads/windows/)，解压源码到可写目录，双击 **启动 Muse.cmd**。也可以在项目根目录执行以下命令。

```powershell
python -B -X utf8 start.py
```

1. 在首页选 **核算采购批次**。使用示例，或先在资料库导入自己的 CSV / TSV，再选原件。
2. 填单价并发送只读任务。示例会得到 **73 件，1,971 元**。在执行详情中可查看原件版本、行数、算式和正文摘要。
3. 试着重复一条批次或留空件数后重新导入。程序会指出需要复核的记录，不会悄悄跳行。

[示例采购.csv](samples/示例采购.csv) 采用“批次、件数”两列。当前只支持统一人民币单价的整表核算。折扣、运费、税费和多表合并需要另行处理。

## 哪些操作需要模型？

| 操作 | 运行方式 |
| --- | --- |
| 网页改数、核对、下载 | 浏览器直接试算。不会访问本机工作区 |
| 本机核算批次 | 无需模型。实际调用 `csv_summary` 和 `calculate`，再和逐行复算结果核对 |
| 按每件用量算包装材料 | 支持限定的单表任务。模型选择读表方法，程序核对数量和乘数，必要时补算，最终数字来自核验字段 |
| 核查原件中的承诺 | 默认本机配置即使未装模型也能用。模型可辅助排序，判断依据来自原件 |
| 多轮问答、工具选择、起草跟进消息 | 双击 **安装本地模型.cmd**，或在设置中配置兼容的模型服务 |

可选本机组合是 Qwen3.5-2B Q4_K_M 和 llama.cpp，首次下载约 1.31 GB，建议留出 3 GB 空间。本机模式不需要 API 密钥。切换到远程模型时，任务和相关资料会发给所选服务商。网页读取默认关闭。

## 从核查到审批

试着询问“哪家展商书面承诺划痕检测准确率达到 99.9%，且 7 天内完成试用？”随附的虚构笔记只提到可以寄样，试用安排待确认。旧稿和历史回答不能补足这份证据。

如果在审批时把“已书面承诺 99.9%”加回跟进稿，保存前会再次检查依据。下图截自本机应用的审批流程。

[![写入确认时检测到缺少同一原件、同一条件下的依据](docs/images/approval-detail.png)](docs/images/approval.png)

[只查原件](docs/images/sources.png) → [查看行号](docs/images/quote.png) → [审核改稿](docs/images/approval.png) → [保存后回读](docs/images/saved.png)

- **保留原文。** 核查会区分产品型号、版本、计价单位、含税口径、起算点、币种、过期或尚未生效的说明和相邻的适用限制。找到匹配措辞后仍要核对签署、完整条件和实际效力。
- **由你批准。** 模型请求写入时，可以修改、拒绝或确认。审批时与实际写入时会核对关联原件的版本和摘要。普通保存后会回读核对审批稿。允许例外保留的草稿会单独标记。应用不会替你发消息或下订单。
- **保存在本机。** 会话、资料和成果位于 `data/`，本机模型位于 `runtime/`。两个目录均被 Git 忽略。导出的验收记录可能包含原文和业务信息，分享前请检查。

## 开发与复现

```powershell
python -B -X utf8 -m unittest discover -s tests
python -B -X utf8 examples/quickstart.py
python -B -X utf8 examples/check_records.py
python -B -X utf8 examples/scope_regression.py --check
```

第一条命令运行应用测试。第二条用脚本代替模型，真实执行工具。第三条核验合成数据和网站示例。[本机推理记录](docs/results/loop.json)中，千问读取整表后跳过了计算器，程序按原件补算。详见[复现步骤](docs/evaluation.md)和[历史失误](https://wangshuai521-githu.github.io/agent-evidence-handbook/verify.html#failures)。

50 个已知场景各运行三次，首次符合预期 140/150，最终符合预期 150/150，含 7 次自动修订和 3 次脚本模拟改稿。111 次任务实际请求模型。固定题集包含拒绝和恢复，不代表陌生任务的成功率。应用面向个人本机使用，尚未做多租户隔离、外部交易对账或真实流量下的服务承诺。

[版本说明](CHANGELOG.md) · [组件与许可](组件与许可.md) · [提交问题](https://github.com/wangshuai521-githu/MuseAgent/issues)

自有代码采用 MIT 许可。第三方组件、可选模型与推理引擎各自保留原许可。提交问题时请使用虚构或脱敏材料。
