# 自己跑一次 MuseAgent

[网页试算](https://wangshuai521-githu.github.io/MuseAgent/) · [独立验收](https://wangshuai521-githu.github.io/agent-evidence-handbook/verify.html) · [发给自己的 Agent](https://wangshuai521-githu.github.io/agent-evidence-handbook/reproduce.txt)

| 目的 | 在哪里执行 | 需要安装什么 |
| --- | --- | --- |
| 看公开结果、故意改错、核对引文与回执 | 访客浏览器 | 无，支持下载整本手册离线核验 |
| 规则与脚本走通真实工具和写入 | 访客电脑 | Python 3.11+ 与源码 |
| 真实千问推理 | 访客的 Windows x64 或自己仓库的临时 Windows 机器 | 运行时和模型约 1.31 GB，安装时预留至少 3 GB |
| 私人资料问答 | 访客本机应用 | 运行 `start.py`，按需安装本机模型 |

这些路径均不依赖作者的电脑。网站由 GitHub Pages 静态托管。点击链接或把链接交给聊天助手不会自动安装。只支持浏览的 Agent 只能读记录，有代码执行工具并获同意后才能复测。请不要向项目作者发送私有文档、会话记录、访问令牌或 API 密钥。

## 方法一　在自己的电脑复测

从[固定发行版](https://github.com/wangshuai521-githu/MuseAgent/releases/tag/v1.3.1)下载，核对压缩包摘要，解压到新的可写目录。以下命令在含 `start.py` 的根目录执行。

```powershell
python -B -X utf8 examples/evidence_run.py --out offline.json
```

这会在临时工作区运行全部十项，两个任务由脚本提供工具请求，其余走规则。脚本只提供可控回复和审批决定，程序实际读表、计算、核对原文、写入临时成果并回读。没有模型请求。

若需要千问，请先决定是否允许下载和使用相应[第三方组件](../组件与许可.md)，再执行下方命令。已有安装可直接执行第二条，记录程序会核对模型文件摘要。推理只使用本机引擎，缺少模型时会明确退出。

```powershell
python -B -X utf8 install_local.py
python -B -X utf8 examples/evidence_run.py --qwen --out qwen.json
```

选择新文件名。用[独立验收页](https://wangshuai521-githu.github.io/agent-evidence-handbook/verify.html)的「导入 JSON」检查执行记录。也可下载[手册 v1.1.1](https://github.com/wangshuai521-githu/agent-evidence-handbook/releases/tag/v1.1.1)，在手册根目录用 Node.js 22+ 运行 `node tools/verify.cjs "记录的完整路径" --json`。命令退出码 0 表示通过当前固定检查，1 表示有复核项，2 表示格式、版本或运行条件不符。

## 方法二　在自己的 GitHub 仓库复测

只想核对一次已完成的云端运行，可以直接下载[千问 JSON](https://github.com/wangshuai521-githu/MuseAgent/releases/download/v1.3.1/evidence-cloud-qwen-1.3.1.json)或[无模型 JSON](https://github.com/wangshuai521-githu/MuseAgent/releases/download/v1.3.1/evidence-cloud-offline-1.3.1.json)。核对[发行页](https://github.com/wangshuai521-githu/MuseAgent/releases/tag/v1.3.1)上的运行链接和文件摘要，再导入验收页。下载不触发新任务。要亲自复测，请按以下步骤操作。

1. [Fork 本项目](https://github.com/wangshuai521-githu/MuseAgent/fork)，在自己的仓库核对[工作流](../.github/workflows/evidence.yml)、权限、公开范围、可用额度及 [GitHub 计费规则](https://docs.github.com/en/billing/concepts/product-billing/github-actions)。标准公共仓库托管运行器适用其公共仓库规则，私有仓库或自选资源另计。
2. 如有需要，在自己的仓库中启用 Actions。拥有写入权限的用户才能[手动运行工作流](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)。在 Actions 中选择 **Evidence run → Run workflow**，选择兼容版本。默认 `offline`。只有主动选择 `qwen` 才会在临时 Windows 机器上下载、核对并运行模型。
3. 等待运行结束，检查 Summary 中的实际调用数和判定。在 Artifacts 中下载 `evidence-qwen` 或 `evidence-offline`，解压后导入 **evidence.json**。`grades.json` 是单独的评分结果。保留期设为七天，请及时保存。若下载源、模型或评分失败，请查看对应步骤，不把运行失败记成通过。
4. 这是固定题目的批处理。工作流不接收自由文本、文件、地址或私有密钥。公开仓库的日志和产物对有相应访问权限的人可见，请勿在样例中加入个人数据。下载与安装使用公开来源，临时机器上的推理无需 API 密钥。

两种方法都使用 `agent-evidence/1` 格式与 `procurement-v1` 固定题集。评分器固定到手册提交 [7271bd6](https://github.com/wangshuai521-githu/agent-evidence-handbook/tree/7271bd68bde643acb71fa65c38d5d7140f2b84ea)。它不依赖 MuseAgent 判分代码。两套代码由同一作者维护，公开记录能用来查明内部矛盾，无法单独证明运行身份或推断真实业务的通过率。见[评分规则](https://github.com/wangshuai521-githu/agent-evidence-handbook/blob/7271bd68bde643acb71fa65c38d5d7140f2b84ea/book/verification/README.md)。

## 要给陌生访客提供实时问答时

这两个网站没有暴露作者的本地服务。若要用一个公共链接接受任意提问，需要单独的后端计算环境、受控的推理服务和访问额度，还应加入身份与工作区隔离、超时、并发限制、预算、日志清理和停用机制。不要把面向单用户的本机端口直接映射到公网。
