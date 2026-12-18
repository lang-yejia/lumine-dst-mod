# 派蒙 v6 模型网关与本机运维

[源码安装](setup.md) · [系统架构](architecture.md) · [模型网关](../services/paimon-guide/model_gateway.py) · [任务适配](../services/paimon-guide/integrated.py) · [日志与指标](../services/paimon-guide/agent_ops.py)

本页适用于包含 `model_gateway.py` 的第八阶段源码。这里的并发、预算、缓存和熔断仅管 **v6 智能问答**。v3 至 v5 保留独立流程。第六阶段私有包未更新，[五问回放](demo.md)也不覆盖新增能力。本轮只做源码静态审查和语法检查。

## 在 Windows 上启动

使用 Python 3.12 x64，在仓库根目录打开 PowerShell。新克隆先按[安装指引](setup.md)运行 `py -3.12 -I -B tools/setup-paimon.py --service`。完整本地语义检索另加 `--rag`。同一时间只启动一种模式。

```powershell
# 固定演示动作，无需登录
py -3.12 -I -S -B -X utf8 services/paimon-guide/server.py --mode mock

# 已授权的 ChatGPT 账号。首次加 --login，可另用 --list-models 查询可用名称
py -3.12 -I -S -B -X utf8 services/paimon-guide/server.py --mode chatgpt

# 指定兼容端点。示例要求本机已有相应模型服务
$env:PAIMON_AI_BASE_URL = "http://127.0.0.1:8000/v1"
$env:PAIMON_AI_MODEL = "<端点提供的模型名>"
py -3.12 -I -S -B -X utf8 services/paimon-guide/server.py --mode model
```

需要固定套餐模型时加 `--chatgpt-model` 和账号可用名称。未指定时沿用登录适配器的启动时选择。v6 在运行中不会换模型、切换端点或自动改用模拟提供方。用 Ctrl+C 停服，再更换配置。停止服务不会注销账号。

**兼容条件。** 服务将 `/chat/completions` 附加到基础地址。基础路径为空或 `/v1`，远端仅允许 HTTPS，明文 HTTP 仅允许回环地址。通过进程环境传入 `PAIMON_AI_API_KEY`；未提供时使用本地占位值。无需把密钥放进脚本。v6 使用独立 HTTP 客户端，不跟随重定向，不继承代理，要求非流式 Chat Completions 支持严格 `response_format.json_schema`，返回单条 assistant 消息、`finish_reason=stop` 与结构化动作。输出上限请求为 1100 token，响应体最多 64 KiB。拒答、截断或格式不符不会自动改成宽松文本请求。云端收到的问题、证据和上下文范围见[数据边界](setup.md#数据边界)。

## 查看状态

在另一窗口执行以下只读命令。它们不会主动调用模型。

```powershell
$base = 'http://127.0.0.1:17654'
Invoke-RestMethod "$base/health"
Invoke-RestMethod "$base/ready"
Invoke-RestMethod "$base/metrics" | ConvertTo-Json -Depth 6
```

| 地址 | 如何使用 |
| --- | --- |
| `/health` | 看服务是否监听、`mode`、`agent_protocol=6` 和内容修订。`handbook` 显示 v5 阅读器加载状态 |
| `/ready` | 200 表示 v6 工作线程、最近手册工具发现、任务与推理容量及熔断状态允许接单。不可用时返回 503。半开时允许一名探测者。它不能证明模型账号可用或下一次请求一定成功 |
| `/metrics` | 本进程累计的 JSON。`events` 按固定事件名计数，`totals` 含报告用量、调用耗时、拒绝、限流和缓存次数。`active` 是仍占位的调用，`jobs` 包含等待回传或确认的任务。`log_error` 提示本次运行曾出现写日志错误 |

接口沿用单个本机 Host、无 Origin 的请求约束。不提供跨域网页接口。仅适合可信个人电脑，不能据此将服务公开到局域网或互联网。轮询仍使用请求号、窗口作用域、任务令牌和逐项调用号。

## 配置与用量

参考 [`.env.example`](../.env.example)。原生服务从进程环境读取，不自动解析文件。PowerShell 例如 `$env:PAIMON_V6_PARALLEL = '1'`。下表键名均加前缀 `PAIMON_V6_`，重启生效。非法值会阻止启动。

| 键 | 默认 | 范围与含义 |
| --- | ---: | --- |
| `PARALLEL` | 2 | 1–4，同一进程的同步模型调用上限，超时线程退出前继续占位 |
| `STARTS_PER_MIN` | 20 | 1–120，过去 60 秒接纳的 start 总数。超限返回 429，不阻断已有任务的轮询或取消 |
| `ROUNDS` / `TOOLS` | 7 / 8 | 1–7 次决策、0–8 次工具读取。命中手册缓存也占工具预算 |
| `SECONDS` / `MODEL_SECONDS` | 65 / 18 | 总时限 1–65 秒、一次决策 1–18 秒，取剩余时间较小值。单次工具 7 秒 |
| `TOKEN_BUDGET` | 0 | 0–1000000，0 停用。根据本轮已报告输入和输出之和决定是否允许下一次推理 |
| `CACHE` | 48 | 0–120，按知识修订和来源 ID 隔离的已验证手册原文 LRU 容量。0 关闭 |
| `LOG_MB` / `SPANS` | 4 / 0 | 每个日志文件 1–32 MiB，另保留两份轮转。`SPANS=1` 开启额外本地跨度文件 |

**预算不是硬性限费。** 当前请求可超过剩余 token，供应方可能不返回用量。启用预算后，真实响应缺一项用量会阻止后续推理，已能验证的答案仍可交付。ChatGPT 的 Responses 终态读取 `input_tokens` 和 `output_tokens`，兼容端点读取 `prompt_tokens` 和 `completion_tokens`。未报告为 null 或省略。`peak_input_chars` 只衡量字符长度，没有换算为 token 或货币。请另在供应方设置实际消费限制。v3–v5、登录和模型列表请求不计入这些指标。

## 从一次失败追到原因

按 `run_id` 串联本机 `%LOCALAPPDATA%\LuminePaimon\game-agent.jsonl`。可用 `--agent-trace` 指定私有目录中的文件。日志记录模型标识摘要、工具名、来源、所查数量和耗时，不写原问题、答复、完整提示、凭据、明文身份或路径。摘要与物资也属于本机数据，请勿公开上传。

1. `start`、`context` 给出预算、压缩与证据数量。`model_attempt` 是一次适配器尝试，`duration_ms` 包含等待，`usage_state` 区分 `simulation`、`not_sent`、`reported`、`incomplete`。尝试次数不能直接当成计费请求数。确知未连接时不会污染未知用量标记。迟到的可用计数另记 `late_usage`，不改已回交答案。
2. `decision`、`tool_start`、`tool_end` 记录选择和读取。只缓存通过校验的静态原文，读取前仍要验证当前可读 ID。搜索词、库存、世界状态、玩家答复与工作记忆不会作为共享缓存项。MCP 仍需正常启动。
3. `rejected`、`fallback`、`degraded` 分别定位拦截、回退和丢弃不可信正文。`finish` 是图的结果，`delivery` 的 `ack` 才表示 Lua 接受本轮证据。取消可能只看到 `aborted`。摘要针对服务层结果，游戏随后还会排印材料表。
4. `SPANS=1` 追加 `.otlp.jsonl`。每行按 OTLP JSON 的 `resourceSpans` 结构记录一次模型、工具或整轮跨度，`traceId` 为 `run_id`。这是本地文件导出，不含采集器、SDK 自动插桩、远端上报或跨进程上下文传播。文件独立轮转。

| 信号 | 机制与处理 |
| --- | --- |
| `connect_failed` | 仅在明确连接被拒绝、连接阶段重置或 DNS 临时故障且剩余时间大于 0.5 秒时，等待 150 ms 后可重试一次。整轮共享一次重试机会。HTTP 状态码、已发送请求读写错误、超时、取消和无效输出均不自动重发 |
| `model_busy` / `busy` | 调用槽或至多四个任务已满。等待在途工作退出，避免连续点击 |
| `circuit_open` | 连续三次网关失败后暂停 30 秒，含连接、模型超时和不合法的结构化计划。半开只允许一次正常用户请求探测，成功关闭，失败重开。取消、额度拒绝和之后的工具、引用、数量校验失败不计入熔断 |
| `token_budget` / `usage_unknown` | 已报告用量达到阈值或用量不完整。检查模型端点是否支持 usage |
| `model_timeout` / `total_timeout` | 保留可核实证据。游戏可显示原文或本机核算，未读的物资不得视作已核实。同步调用可能仍在收尾，取消本地等待无法撤销已被供应方接收的推理 |

## 有限容器部署

[Dockerfile](../Dockerfile) 与 [构建白名单](../.dockerignore) 只打包服务代码、Skill、知识及依赖声明。使用 Linux Python 3.12，在镜像中将依赖安装到 `/app/.tools/paimon-mcp`，供 HTTP 与 stdio 子进程在 `-I -S` 下共同加载。默认只提供词法检索，不打包 ONNX 模型、Windows 二进制、游戏、存档或登录数据。套餐登录请使用 Windows 原生模式。

```powershell
# 在仓库根目录启动默认模拟服务
docker compose up --build -d
docker compose stop

# 或先设置 PAIMON_AI_BASE_URL 和 PAIMON_AI_MODEL，再显式加载兼容模式
docker compose -f compose.yaml -f compose.model.yaml up --build -d
docker compose -f compose.yaml -f compose.model.yaml stop
```

- Compose 仅在宿主 `127.0.0.1:17654` 发布。容器内为端口转发监听所有接口，保留相同端口和 Host/Origin 验证。不要换成全网发布、host 网络或共享不可信容器网络。Docker 模式要求存在 `/.dockerenv`。容器的 localhost 指向容器自身，连接外部服务请提供可达的 HTTPS 地址。
- 默认 Compose 不传入兼容密钥。兼容覆盖文件从环境取值。具备 Docker 管理权限的人可读取容器环境，请勿公开配置展开结果。容器以非 root 身份运行，根文件系统只读。`/state` 命名卷保存轨迹和准备计划，停服保留。健康探针只访问 `/health`，另查 `/ready` 核实 v6。
- Compose 用 SIGINT 对应原生 Ctrl+C，预留 90 秒清理检查点、MCP 和后台线程。强制结束、超出宽限期或进程崩溃时不能保证清理完成。v6 窗口记忆和缓存不会跨服务重启恢复。
- [离线网关样例](../tests/paimon_gateway.py)涵盖预算、半开、动态动作和取消后占位。[原始 v6 回放](../tests/paimon_integrated.py)仍保留。此阶段未执行它们，也未构建镜像或验证端点。

## 面试讲解建议

从[五问回放](demo.md)里那次「找到召唤手册，模型超时，没能核对库存」讲起。对照 [Turn.decide](../services/paimon-agent/runtime.py)、[ModelGateway](../services/paimon-guide/model_gateway.py) 与 [Lua 展示层](../mod/lumine/scripts/paimon/integrated.lua)，说明三个取舍。

1. 连接未建立和模型已接单的风险不同。后者超时仍可能计费，所以停止等待后继续占用并发名额，避免重复推理。
2. 手册可按修订复用，库存必须重读。原文存在时可以保留部分结果，但不能据此宣称玩家材料已齐。
3. 模型请求结束、图生成答案、Lua 接受结果是三个不同事件。逐个对照 `model_attempt`、`finish` 和 `delivery`，避免把调用成功率当成任务完成率。
