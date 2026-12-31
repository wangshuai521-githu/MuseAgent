# MuseAgent

**能回查原件、复算采购明细、在写入前让你改稿的本地助手。**

[在线试算](https://wangshuai521-githu.github.io/MuseAgent/) · [下载 1.2.0 源码包](https://github.com/wangshuai521-githu/MuseAgent/releases/download/v1.2.0/MuseAgent-1.2.0.zip) · [版本说明与校验值](https://github.com/wangshuai521-githu/MuseAgent/releases/tag/v1.2.0) · [操作手册](使用说明.md) · [运行原理](docs/architecture.md) · [复现记录](docs/evaluation.md) · [MIT](LICENSE)

[![MuseAgent 批次核算，示例 73 件共 1,971 元](docs/images/cover.png)](https://wangshuai521-githu.github.io/MuseAgent/)

A local-first Python agent for checking supplier claims, verifying purchase totals and reviewing file writes. The [browser demo](https://wangshuai521-githu.github.io/MuseAgent/) works without an account, a model or an API key.

## 从一张采购表开始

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
| 核查原件中的承诺 | 默认本机配置即使未装模型也能用。模型可辅助排序，判断依据来自原件 |
| 多轮问答、工具选择、起草跟进消息 | 双击 **安装本地模型.cmd**，或在设置中配置兼容的模型服务 |

可选本机组合是 Qwen3.5-2B Q4_K_M 和 llama.cpp，首次下载约 1.31 GB，建议留出 3 GB 空间。本机模式不需要 API 密钥。切换到远程模型时，任务和相关资料会发给所选服务商。网页读取默认关闭。

## 从核查到审批

试着询问“哪家展商书面承诺划痕检测准确率达到 99.9%，且 7 天内完成试用？”随附的虚构笔记只提到可以寄样，试用安排待确认。旧稿和历史回答不能补足这份证据。

如果在审批时把“已书面承诺 99.9%”加回跟进稿，保存前会再次检查依据。下图截自本机应用的审批流程。

[![写入确认时检测到缺少同一原件、同一条件下的依据](docs/images/approval-detail.png)](docs/images/approval.png)

[只查原件](docs/images/sources.png) → [查看行号](docs/images/quote.png) → [审核改稿](docs/images/approval.png) → [保存后回读](docs/images/saved.png)

- **保留原文。** 核查会区分产品型号、版本、计价单位、含税口径、起算点和相邻的适用限制。找到匹配措辞后仍要核对签署、完整条件和实际效力。
- **由你批准。** 模型请求写入时，可以修改、拒绝或确认。普通保存后会回读核对。允许例外保留的草稿会单独标记。应用不会替你发消息或下订单。
- **保存在本机。** 会话、资料和成果位于 `data/`，本机模型位于 `runtime/`。两个目录均被 Git 忽略。导出的验收记录可能包含原文和业务信息，分享前请检查。

## 开发与复现

```powershell
python -B -X utf8 -m unittest discover -s tests
python -B -X utf8 examples/quickstart.py
python -B -X utf8 examples/check_records.py
```

第一条命令运行应用测试。第二条用脚本代替模型，真实执行工具。第三条核验合成数据和网站示例。要查看模型自主选择工具的示例，见[本机推理记录](docs/results/loop.json)与[复现步骤](docs/evaluation.md)。

[版本说明](CHANGELOG.md) · [组件与许可](组件与许可.md) · [提交问题](https://github.com/wangshuai521-githu/MuseAgent/issues)

自有代码采用 MIT 许可。第三方组件、可选模型与推理引擎各自保留原许可。提交问题时请使用虚构或脱敏材料。
