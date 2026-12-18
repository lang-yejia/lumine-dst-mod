# 从源码使用派蒙

[分支下载与 Mod 安装](../README.md#安装) · [English](../README.en.md) · [不用安装的演示](demo.md)

以下命令面向 Windows x64 的 PowerShell，工作目录为解压或克隆后的仓库根目录。请使用当前预览分支，确认根目录含 [Dockerfile](../Dockerfile) 和 [v6 运维指南](operations.md)。以下克隆命令供分支发布后使用。

```powershell
git clone --branch codex/paimon-phase8 --single-branch https://github.com/lang-yejia/lumine-dst-mod.git
Set-Location lumine-dst-mod
```

| 目的 | 需要准备什么 |
| --- | --- |
| 玩角色或离线问答 | 自有 DST，复制 [mod/lumine](../mod/lumine) 到游戏的 `mods`。保留默认关闭的本机服务开关，无需 Python 或模型 |
| 看工具如何工作 | 安装源码依赖，运行下方 MCP 示例或模拟服务。无需登录，不会连接个人存档 |
| 在游戏内问 AI | 同一分支的 Mod 和服务、本机单人房主、可用模型授权及网络 |
| 已持有独立测试包 | 仅按[包内说明](../services/paimon-guide/INTEGRATED.md)操作。公开源码不附游戏、权重、依赖缓存、存档或授权 |

## 1. 在新目录配置依赖

使用 Python 3.12 x64、Windows `py` 启动器与 pip。下载检索模型还需要 `curl.exe`。在下列方案中任选一个。第一次安装需联网。

```powershell
# 服务、MCP、CPU 语义检索和重排
py -3.12 -I -B tools/setup-paimon.py --service --rag

# 或仅安装服务与 MCP，先用词法检索
py -3.12 -I -B tools/setup-paimon.py --service
```

[引导脚本](../tools/setup-paimon.py)只准备依赖和所选资源，不启动服务、写入游戏目录或进行登录。可随后单独加 `--rag`。已由脚本安装且依赖声明一致时复用目录。遇到现有手工安装、链接目录或中断留下的非空目录时，优先在新的源码副本配置，保留原缓存。脚本以[直接依赖约束](../tools/paimon-constraints.txt)配合下列声明安装，间接依赖尚未完全锁定。本轮仅对新引导做静态检查。

| 位置 | 内容及来源 |
| --- | --- |
| `.tools/paimon-chatgpt` | [向导与授权适配器](../services/paimon-guide/requirements-chatgpt.txt)、[LangGraph 与 SQLite](../services/paimon-guide/requirements-model.txt)、[智能体依赖](../services/paimon-agent/requirements.txt) |
| `.tools/paimon-mcp` | [MCP SDK 与验证依赖](../services/paimon-mcp/requirements.txt)，供独立子进程使用 |
| `.tools/paimon-rag/python` | [ONNX Runtime、分词器、NumPy 和 sqlite-vec](../services/paimon-guide/requirements-rag.txt) |
| `.tools/paimon-rag/model` 与 `reranker` | 分别使用 [bge-small-zh-v1.5](https://huggingface.co/Xenova/bge-small-zh-v1.5) 与 [bge-reranker-base](https://huggingface.co/Xenova/bge-reranker-base) |
| `.tools/paimon-rag/handbook.sqlite3` | 由[检索模块](../services/paimon-guide/handbook_rag.py)从[随源码提供的知识包](../services/paimon-guide/knowledge.json)构建 |

手工准备模型时，将各仓库的 `onnx/model_quantized.onnx` 和 `tokenizer.json` 平放到各自目录，文件名保留为 `model_quantized.onnx` 和 `tokenizer.json`。下载与加载都核验 SHA-256。准备好检索依赖后，若手册版本变化，停服运行 `py -3.12 -I -B tools/setup-paimon.py --rebuild`，仅重建本地索引。不要手工改哈希。

**目录要一致。** v6 的 MCP 子进程固定读仓库的 `.tools/paimon-rag`。v5 允许 `PAIMON_RAG_DIR` 覆盖。如果之前设置过这个变量，请在启动向导的当前 PowerShell 窗口指定 `$env:PAIMON_RAG_DIR = Join-Path $PWD '.tools\paimon-rag'`。仅 v5 能读到其他目录时，两个入口可能使用不同的检索模式。

## 2. 选择启动方式

**只看工具。** 以下示例通过 stdio 启动本地 MCP，检索手册、读原文，并核对两个合成样本。它不启动游戏、常驻 HTTP 服务或云端模型。[工具契约](../services/paimon-mcp/README.md)

```powershell
py -3.12 -I -S -B -X utf8 services/paimon-mcp/client.py
```

**模拟问答。** 固定演示策略读取首个手册结果和对应清单。可用来查看服务能否装载模块，不代表自然语言模型的表现。

```powershell
py -3.12 -I -S -B -X utf8 services/paimon-guide/server.py --mode mock
```

**真实模型。** 先用 Ctrl+C 停止旧服务。首次登录时执行第一条命令并按浏览器提示授权，已有授权时只执行第二条。每次只运行一个同机服务，真实调用会使用账号额度。游戏界面没有登录按钮。

```powershell
py -3.12 -I -S -B -X utf8 services/paimon-guide/server.py --mode chatgpt --login
py -3.12 -I -S -B -X utf8 services/paimon-guide/server.py --mode chatgpt
```

在未启动服务时可用 `--mode chatgpt --list-models` 查看账号可用模型。在启动命令末尾加 `--chatgpt-model 模型名` 指定已授权选项。历史验收使用 `gpt-6-luna`，其他账号的可用模型可能不同。另有[兼容接口模式](../services/paimon-guide/README.md#可选-langgraph-模型模式)可显式使用 `--mode model`，v6 要求端点支持严格 JSON Schema。详见[模型、预算、诊断及容器部署](operations.md)。

## 3. 对照版本和入口

另可通过 `/ready` 查看 v6 是否就绪，`/metrics` 查看脱敏汇总。请在另一个 PowerShell 窗口查看 `Invoke-RestMethod http://127.0.0.1:17654/health`。服务只监听本机回环地址。核对响应中的 `content_rev`、[knowledge.json](../services/paimon-guide/knowledge.json) 和已安装 Mod 的 [bridge_revision.lua](../mod/lumine/scripts/paimon/bridge_revision.lua)。同为 0.48.0 的副本也可能包含不同的功能。

| 健康字段 | 能力或排查方法 |
| --- | --- |
| `analysis_protocol = 3` | AI 分析。回车使用这个入口 |
| `preparation_protocol = 4` | 暗影主线的准备计划。缺失时检查 SQLite 检查点依赖和本机数据库写权限 |
| `handbook_protocol = 5` | 查手册。`handbook.entries` 为 120。向量或索引缺失时退回词法，缺重排器时可用混合检索 |
| `agent_protocol = 6` | 智能问答。缺失时检查启动模式、MCP 子进程、依赖版本和服务启动输出。v5 的 `dense`、`rerank` 只反映 HTTP 阅读器状态 |

在单人世界 Mod 设置开启「派蒙本机向导服务」。右键自己的派蒙进入「旅途向导」，输入问题，点击「智能问答」。要查询路线或制作科技可用「AI 分析」。无法访问服务时可点「离线问答」。关闭开关后保留「问派蒙」。详见[协议分工](architecture.md)。

## 数据边界

- 在线模式会发送玩家输入、工具说明、任务所需的有限上下文与证据。按入口可能包含手册摘录、目标、路线阶段、所查物品数量、已放置量、世界条件、带日期的历史、自报和追踪状态。v6 先提供保存目标的可用性，按需召回标题与 ID。不要在问题中输入私人信息。
- 游戏不把原始存档、角色身份、完整背包或坐标作为模型上下文。角色确认的记忆随当前存档保存。服务进程中的短期工作记忆与[独立 CLI](../services/paimon-agent/README.md)的合成样本、SQLite 长期记忆彼此分离。
- 源码服务默认在 `%LOCALAPPDATA%\LuminePaimon` 下保存授权、`preparation.sqlite3` 和 `game-agent.jsonl`。可用 `PAIMON_PREPARE_DB` 与 `--agent-trace` 分别指定检查点和轨迹。轨迹含会话摘要、工具、出处、数量和耗时，也属于私人数据。清空游戏目标不会擦除日志或旧存档。
- Ctrl+C 停止服务。要退出本机授权，执行 `py -3.12 -I -S -B -X utf8 services/paimon-guide/server.py --mode chatgpt --logout`。停服和退出登录是两项独立操作。不要公开授权目录或日志。
