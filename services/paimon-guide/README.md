# 派蒙旅途向导同机服务

[从源码安装](../../docs/setup.md) · [问答与记忆时序](../../docs/architecture.md) · [五问演示](../../docs/demo.md) · [历史实验](EXPERIMENTS.md)

离线向导默认可用。可选服务在 `127.0.0.1:17654` 监听。源码版在 Windows x64 使用 Python 3.12。已持有独立验收包时请按[包内说明](INTEGRATED.md)启动，包内运行无需源码库的引导脚本。

## 启用和验证

1. 按[源码指南](../../docs/setup.md)安装依赖并启动 `server.py`。使用 `--mode mock` 查看固定演示。使用 `--mode chatgpt` 连接已授权模型，首次授权加 `--login`。游戏界面不处理登录。
2. 在单人世界开启「派蒙本机向导服务」。用莹右键派蒙，从「派蒙的旅途记录」点「旅途向导」。
3. 点击「智能问答」使用 v6。回车或「AI 分析」使用 v3。需要通用手册时点「查手册」。停服后仍可点「离线问答」，关闭 Mod 设置后该入口显示为「问派蒙」。

用 `Invoke-RestMethod http://127.0.0.1:17654/health` 查看服务模式、协议和 `content_rev`。确认 `content_rev` 与安装副本的 `mods/lumine/scripts/paimon/bridge_revision.lua`、服务的 `knowledge.json` 一致。回环地址应走直连。在服务终端按 Ctrl+C 可停止服务。游戏内可继续用离线问答，或把「派蒙本机向导服务」设为「关闭」。

## 智能问答

`POST /v6/agent` 的 [任务适配器](integrated.py)接受 `start`、`poll`、`observe`、`ack` 与 `cancel`。独立的[状态图](../paimon-agent/runtime.py)依照 [Skill](../paimon-agent/SKILL.md)选择下一次只读操作。手册来自 stdio MCP。库存由游戏分次读取、回传，在展示前再次比对。`ack` 才使本轮上下文可供追问。长期目标由游戏界面单独确认，随角色保存。

[服务路由](server.py)在 mock、chatgpt 和 model 模式尝试启用 v6。请同时查看 [网关配置和诊断](../../docs/operations.md)。用 `/health` 确认 `agent_protocol` 为 6，检查 MCP 和 LangGraph 依赖。旧的 `tools/paimon-chatgpt.ps1` 可以辅助已有环境授权，但它不负责配齐 MCP 与语义检索资源。

## AI 分析

「AI 分析」用 `/v3/exchange` 将原问句交给 LangGraph。模型依照 [规划 Skill](skills/plan-guide-query/SKILL.md) 选择至多三项只读查询，或澄清缺少对象的任务。Lua 校验计划并读取事实，立即显示本机核实结果。随后模型依照 [答复 Skill](skills/compose-guide-answer/SKILL.md) 选择证据顺序、分段和中文衔接语。Lua 复核事实和出处后，将证据编号换成游戏端维护的原文。库存、阈值、达成状态和历史日期均来自核实后的原文。遇到引用错误、证据缺失或模型超时，玩家仍能看到本机核实结果。规划与读取预算为 12 秒，核实结果首次返回后，生成另有最多 8 秒的显示窗口。

浏览路线只用于当前路线的进度和材料类追问。模型声明每项查询的对象来源，服务端核对登记名、上轮对象、待选项或浏览路线。若模型想用浏览页补足对象，复核只看玩家原问句。查询对象未确定时，只有经复核可以独立完成的查询才提前执行。服务端可复核多对象是并列查询还是待选项，以及待选项是否需要读取当前存档。Lua 按受校验的候选顺序显示编号，等玩家选定再执行，收到下一条 AI 请求后消耗本次澄清。切换分片、关闭窗口、重新进入存档或改用离线问答时清理对应上下文。

v3 内部的上下文契约版本 6（与智能问答协议分开编号） 增加了无参数的 `tracking` 查询，只读取存档当前的追踪目标和暂停状态。浏览页不代表追踪目标。当前页唯一对应配方时，可以用原话里的页签名称或动宾表达核对配方。唯一已确认的上轮对象可以用原话中的代词接续。

每项模型绑定包含 `anchor`、目录别名 `quote` 和前置条件 `after`。带条件的读取暂缓。可独立执行、已核实来源的读取保留，浏览页复核只审核附加的路线候选。附身形态的描述式原文可在登记的普通与附身形态间复核，复核只确认目标。比较计划仍需要全部比较对象齐备。模型可用 `plan.select` 选择候选编号并修改 `view`。已完成的读取随 `ai_followup.completed` 传到下一轮。更新时请配套更新 Mod、服务和生成的知识包。

答复生成契约 v2 用 `first_ref` 选择首答，再用 `lead` 和 `refs` 组织后续段落。证据分开记录当前判断、已知缺项 `blocker`、未知 `unknown` 与可执行动作 `action`。路线摘要传当前阶段的 `action`，配方查询传成品的 `readiness`，即便制作路径正检查中间件也可以判断成品能否直接制作。服务端仍先用 `draft` 返回本机结果，随后返回 `paragraphs` 或 `answer_fallback`。Lua 重新核对快照与出处，事实变化时显示重新核实后的本机答案。

## 查手册

在向导输入问题，点「查手册」。它只查通用资料。需要核实本次存档时，改用「AI 分析」。健康检查应显示 `handbook_protocol` 为 5、`handbook.entries` 为 120，完整配置中 `dense` 和 `rerank` 均为 true。停止旧服务，再从新包启动。内容修订号只标识手册和游戏契约。

游戏通过 `POST /v5/handbook` 只发本轮问题、请求序号及版本。词法、向量检索和重排在本机执行。云端模式仅把问题和前五篇候选的标题、路径、来源 ID 与编号原句交给模型。模型按 [阅读 Skill](skills/read-handbook/SKILL.md) 判断所问属性是否有依据，编排跨条目答复或明确资料不足。Lua 按本版手册核对每个句号分隔的原句、序号和跳转，按页展示出处。没有支持证据时不作答。模型故障或模拟模式只展示标注的原文预览。它不能确认实时状态，也不能设置追踪。

### 从源码安装与重建

以下手工步骤针对 v5 阅读器，已通过源码引导安装的读者可跳过。v6 的 MCP 固定读取 `.tools/paimon-rag`，请将资源放在该目录。不要在索引打开时替换文件。

```powershell
$env:PAIMON_RAG_DIR = Join-Path $PWD '.tools\paimon-rag'
py -3.12 -m pip install --no-cache-dir --target "$env:PAIMON_RAG_DIR\python" -r services/paimon-guide/requirements-rag.txt
py -3.12 -X utf8 services/paimon-guide/handbook_rag.py --download --build
py -3.12 -X utf8 services/paimon-guide/handbook_rag.py --mode rerank --question "三座祭坛如何摆放？"
```

权重来自 [Xenova/bge-small-zh-v1.5](https://huggingface.co/Xenova/bge-small-zh-v1.5) 与 [Xenova/bge-reranker-base](https://huggingface.co/Xenova/bge-reranker-base)。分别下载 `onnx/model_quantized.onnx` 和 `tokenizer.json`，由 [handbook_rag.py](handbook_rag.py) 固定校验 SHA-256。手工运行时仅 `--download` 下载权重，源码引导的 `--rag` 会调用该选项。手册更新后执行 `--build` 重建 `handbook.sqlite3`。索引绑定内容哈希、Mod 版本、条目 ID 顺序、分块格式、维度和向量模型哈希。过期、缺失或加载失败时退回原词法检索。仅缺重排器时保留混合检索。使用 `tools/freeze-paimon.py` 打包时加 `--rag-assets "$env:PAIMON_RAG_DIR"`，资源哈希单列在 `rag-manifest.json`。

### 开发评测

每个首领、章节、路线概览或步骤是一个完整检索单元，保留 `source_id`、`jump` 与原文。原词法路径使用中文二字词、名称命中与 FTS5 BM25。向量路径使用 512 维归一化 CLS 和 sqlite-vec。混合搜索按 RRF 融合，常数为 30。交叉编码器重排融合前六与两路各前三的并集，优先保留明确命名的实体。检索名次与是否可作答分开评估。

在服务目录导入 `from handbook_rag import Knowledge, Retriever`，调用 `Retriever(Knowledge()).search(question, mode="rerank", limit=5)`。模式可选 `lexical`、`dense`、`hybrid`、`rerank`。结果含实际模式、排名、两路名次、余弦、RRF、重排原始分值与来源。长驻程序应复用实例，退出时关闭检索器和知识库连接。

```powershell
py -3.12 -B -X utf8 services/paimon-guide/eval_handbook.py --output .tools/handbook-report.json
py -3.12 -B -X utf8 tests/paimon_handbook.py -v
```

默认 24 道开发题。可传 `--cases` 指向 JSON 数组，每项是 `[问题, 唯一标准来源ID]`。Recall@5 统计标准来源进入前五的比例，MRR 取完整列表中标准来源名次倒数的均值，未命中记零。报告另列每题的前五、耗时和证据门槛结果。定向回放使用实际本机检索、模拟阅读器、临时回环 HTTP 和 Lua RPC，需工作区的 Lua 测试依赖。它不会使用模型授权。

## 织影者准备计划

在「暗影主线」页点「织影者准备计划」，翻页查看现场、物资与召唤步骤。需要切换或恢复目标时，点「追踪暗影主线」，核对目标后再点「确认追踪」。已在追踪或已结算时只展示计划。确认窗口为 60 秒。保持同一玩家、存档、分片和向导窗口，可在这段时间内重启向导服务。若材料、现场或追踪状态发生变化，请重新制定计划。

本机 `/health` 应包含 `preparation_protocol: 4`。与旧版共用同一手册时，单看 `content_rev` 无法区分新旧服务。ChatGPT 启动脚本会安装 SQLite 检查点依赖。手工配置时使用 `requirements-model.txt`。可在启动前设置 `$env:PAIMON_PREPARE_DB = Join-Path $env:LOCALAPPDATA 'LuminePaimon\preparation.sqlite3'`，重启时保持路径一致。Windows 默认文件在 `%LOCALAPPDATA%\LuminePaimon\preparation.sqlite3`。使用本机私有目录，勿将数据库和旁边的 WAL 文件提交或共享。

`POST /v4/prepare` 只支持远古织影者。LangGraph 在 `read` 节点中断，由 Lua 主线程串行获取快照。独立的 `site` 和 `inventory` 分支并行分析快照，汇合到 `observe`。模型依照 [准备计划 Skill](skills/prepare-boss/SKILL.md) 选择先讲现场还是物资，以及补查营地或结束。只有随身缺料且本分片营地可用时才允许补查一次。规划预算 20 秒，单次模型预算最多 8 秒。服务异常或模型输出不合法时不发放追踪许可。普通问答仍走原有入口。

云端规划只收到现场状态、缺项及对应营地数量、已用与允许的工具。SQLite 保存本轮证据、节点轨迹和匿名作用域摘要，供 `interrupt` 与 `Command(resume=...)` 恢复。已结束或超时的任务在下一次准备请求时清理。确认时服务检查一次性凭据和重新获取的证据，Lua 在回包时再次复核，只有 Lua 可以保存暗影主线目标。

在开发工作区根目录运行 `py -3.12 -B -X utf8 tests/paimon_preparation.py -v`。需要 `.tools/journey-lua` 和 `.tools/paimon-chatgpt` 的依赖。回放使用临时数据库、Lua RPC 和随机回环端口，打印节点轨迹，不访问模型账号。查看 HTTP 回包的 `trace` 可区分 `mock:` 与 `model:` 决策、`interrupt:confirm` 和 `resume:approved`。

## 可选 LangGraph 模型模式

兼容 Chat Completions 的 `--mode model` 可供 v3 至 v6 使用。v6 需要支持严格 JSON Schema 的端点，默认禁止重定向和备用模型。完成 `--service` 依赖安装后，按实际端点调整示例中的地址和模型名。若端点需要 `PAIMON_AI_API_KEY`，请在当前进程通过本机密钥管理工具提供，勿写入脚本或命令历史。

```powershell
$env:PAIMON_AI_BASE_URL = "http://127.0.0.1:8000/v1"
$env:PAIMON_AI_MODEL = "你的模型名"
py -3.12 -I -S -B -X utf8 services/paimon-guide/server.py --mode model
```

## 授权与数据

Windows 会为当前用户加密本机授权记录。用 `--mode chatgpt --logout` 断开派蒙。v3 使用云端模型时，规划阶段会发送问题、已注册对象目录、浏览路线或当前配方页签以及同窗口同分片的有限追问语境。答复阶段会发送本轮问题、已执行的只读查询描述和本轮用到的证据句，可能包含已授权范围内的随身或营地数量、世界条件、路线阶段、追踪目标与暂停状态、带日期的历史、自报和手册摘录。完整存档、玩家标识、坐标、分片标识及原始工具快照留在本机。「离线问答」只使用游戏内置手册与本机事实。 [ChatGPT 用量设置](https://chatgpt.com/settings/usage) · [套餐授权说明](https://help.openai.com/en/articles/20001542-using-your-chatgpt-plan-in-other-apps-and-sites)

v6 的有限语境、目标召回、工具证据和轨迹见[数据边界](../../docs/setup.md#数据边界)。是否能用某个模型以授权账号为准。

## 更新知识包与运行测试

改动手册资料、工具注册表或 Mod 版本后，使用项目已有的 Lua 5.1 测试依赖生成配套文件。构建号代表核对时的 DST 安装版本。

```powershell
py -3.12 tools/build-paimon-knowledge.py --dst-build 26797476
py -3.12 tools/build-paimon-knowledge.py --check
$env:PYTHONPATH = (Resolve-Path .tools/paimon-chatgpt).Path
py -3.12 -m unittest discover -s services/paimon-guide -p 'test_*.py'
py -3.12 tools/test-journey.py quick --module advisor
```

生成的 `knowledge.json` 与游戏的 `bridge_revision.lua` 应一并更新。更换知识包后重启服务。分发到游戏目录时，将同版本 Mod 和知识包配套使用。 [实机验收](../../tests/manual/paimon-advisor.md)

手册变动后还需停服重建索引。早期 `/v1/guide`、v2、规则及模型对照的原始说明已单独[归档](EXPERIMENTS.md)。
