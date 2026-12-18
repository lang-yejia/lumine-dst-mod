# 派蒙记忆与自主工具调用

这里介绍使用合成库存的独立 CLI。游戏内 v6 复用同一张图，改由 Lua 核实库存、保存长期目标，详见源码仓库的 `docs/architecture.md`。

独立 Windows x64 演示，使用 Python 3.12 x64、已有的本机派蒙 ChatGPT 授权和 `gpt-6-luna`。不需要启动游戏、HTTP 向导或注册 MCP 宿主。不会读取玩家存档。没有授权时可直接跑下方的模拟回归。真实提问会消耗套餐额度。

## 快速运行

从源码运行时先按仓库 `docs/setup.md` 安装依赖。下列命令从仓库根目录或独立 CLI 包根目录执行。首次运行需等待本地 ONNX 模型和 MCP 初始化。

```powershell
py -3.12 -I -S -B -X utf8 services/paimon-agent/cli.py --snapshot before --question "我准备挑战远古织影者，按手册和现有材料先做什么？"
```

批量输入按行处理。会话标识使用 1–64 个英文字母、数字、下划线或短横线，问题至多 600 字符。默认仅使用进程内的短期记忆。

```powershell
$OutputEncoding = [Text.Encoding]::UTF8
@(
  '{"session":"a","question":"帮我查一下化石碎片有多少"}',
  '{"session":"a","question":"那它够召唤远古织影者吗？"}',
  '{"session":"b","question":"它怎么召唤？"}'
) | py -3.12 -I -S -B -X utf8 services/paimon-agent/cli.py --snapshot after --jsonl --trace "$env:TEMP\paimon-agent\demo.jsonl"
```

宿主用 `--snapshot before`（默认）或 `--snapshot after` 绑定整个进程。切换对照时另起进程。合成库存仅记录化石碎片（随身/营地分别为 5/3 与 8/0）、远古钥匙和普通暗影中庭（各 1/0）。不能推断实际存档、世界时间、裂隙、大门或骨架的现场状态。样本不含的物品数量未知。

## 第五阶段记忆演示

启动方同时指定 `--player` 和 `--world` 开启本机 SQLite，标识格式与会话相同。请使用不含个人信息的代号。可通过 `--memory-db` 指定独立文件，默认位于 `%LOCALAPPDATA%\LuminePaimon\AgentLab\memory.sqlite3`。数据库和日志放在隔离包外。以下示例使用新的临时目录，第二次调用会另启进程。

```powershell
$OutputEncoding = [Text.Encoding]::UTF8
$d = Join-Path $env:TEMP ("paimon-" + [guid]::NewGuid().ToString("N"))
$cli = @('-3.12','-I','-S','-B','-X','utf8','services/paimon-agent/cli.py','--jsonl',
         '--player','p1','--world','w1','--memory-db',"$d\demo.sqlite3",'--trace',"$d\trace.jsonl")
@(
  '{"session":"a","question":"查手册里召唤远古织影者的条件。"}',
  '{"session":"a","op":"show"}',
  '{"session":"a","op":"save","key":"goal","value":"shadow/weaver","confirm":true}',
  '{"session":"a","op":"save","key":"style","value":"brief","confirm":true}'
) | py @cli --snapshot before
@(
  '{"session":"b","op":"show"}',
  '{"session":"b","question":"按上次保存的目标，核对我的材料，还需要回营地吗？"}',
  '{"session":"b","op":"save","key":"style","value":"detailed","confirm":true}',
  '{"session":"b","question":"再说说这个目标的召唤步骤。","use_goal":true}'
) | py @cli --snapshot after
```

首次保存前检查 `show.short_term.eligible_goals`。若本轮未实际引用 `shadow/weaver`，该保存会返回 `unverified_goal`。在同一进程、同一会话再次查阅需要的条目后才能保存。单题模式用 `--question "..." --use-goal` 显式使用长期目标。自然问法由模型判断是否召回，显式标记可跳过这次判断。找不到已保存条目会返回 `goal_unavailable`。

所有管理操作均从 JSONL 直接进入本机宿主，零模型调用，零 MCP 工具调用。提问的文字和模型都没有写入权限。写入同一键即更新，必须传 JSON 布尔值 `true` 确认。

| 输入行 | 效果 |
| --- | --- |
| `{"session":"a","op":"show"}` | 查看本会话短期摘要和当前玩家、世界的长期值 |
| `{"session":"a","op":"save","key":"goal","value":"shadow/weaver","confirm":true}` | 保存已核实且被答复引用的手册 ID，单纯搜索候选无效 |
| `{"session":"a","op":"save","key":"style","value":"detailed","confirm":true}` | `brief` 给出主答复，`detailed` 由本机附加已引用原文与库存出处，偏好不发给模型 |
| `{"session":"a","op":"forget","key":"goal","confirm":true}` | 忘记目标并使旧会话缓存失效，保留偏好。换成 `style` 只删偏好 |
| `{"session":"a","op":"reset","confirm":true}` | 清掉本会话的短期上下文，保留长期值 |
| `{"session":"a","op":"clear","confirm":true}` | 清空当前玩家、世界的长期值并清理缓存，其他范围不变 |

**短期上下文**。每进程最多 64 个会话。最近四轮只留已引用对象、物品 ID 与状态，超出窗口保留当前话题或尚未解决的澄清。闲聊不覆盖它们，明确换题用新对象替换。澄清任务的提问和反问最多各保留 240、180 字符，仅在召回时提供。退出清空。每轮模型输入的紧凑 JSON 限 12000 字符，其中 history 限 1600 字符，独立的固定 Skill 和输出 schema 另计。优先保留原问题和本轮证据，超限先压缩候选元数据，再舍弃历史，仍不够就返回 `context_budget`。

**长期边界**。SQLite 只留玩家与世界的组合摘要、变更标记、手册 ID、内容修订和枚举偏好。库存、世界状态、原聊天和模型输出均不进库。宿主隔离不等同于操作系统身份认证，SQLite 文件本身未加密。未知数据库版本拒绝打开，手册 ID 或版本失效时 `show.long_term.stale=true`，需重新查阅和确认。目标删除、替换或清空后其他正在运行的进程在下次请求检查变更。忘记操作不会擦除已有的独立日志。

**召回与日志**。初始只提供目标可用性。有效目标尚未载入时为 `unread`，只有明确引用长期目标才应读取。未启用、没有目标或来源失效时为 `unavailable`，动作列表不提供 `recall_goal`。普通代词优先承接本会话，玩家补充新对象时仍能用 `recall_context` 取回待澄清任务。已载入的目标为 `loaded`，本轮不再提供召回动作。历史只作指代依据，工具仍须重新读取事实。`context` 事件中可核对 `saved_goal_state` 和 `recall_actions`。`memory`、`recall`、`context`、`working` 记录操作、来源、是否命中、压缩轮数及上下文字符数。会话用摘要，日志不存玩家或世界明文、问题、答复正文、凭据。

## 执行与可观测性

1. CLI 通过官方 MCP SDK 启动固定的 [stdio 子进程](../paimon-mcp/README.md)，在初始化后发现工具，核对白名单、只读注解和输入输出契约。进程只授权一个样本。
2. LangGraph 的 `decide` 节点把 [Skill](SKILL.md)、问题、同会话上下文、精简工具定义、本轮观察和剩余预算交给模型。模型可直接闲聊、澄清、选择一次或多次独立读取、回答或报告证据不足。返回结构化动作，禁止额外字段。
3. `observe` 节点绑定宿主快照、校验参数并串行调用 MCP。搜索使用第二阶段手册检索，记录实际模式。仅允许读本轮候选或同会话读过的条目。按知识修订核对原文、跳转和需求，对照本轮样本计算随身缺口和营地可取量，再交回模型。混合调用跳过重复项，整批重复只给一次纠错机会。
4. `verify` 仅接受本轮已读证据编号，将其映射到手册或合成库存的 `source_id`。宿主排印材料数量，检查模型正文数字，拒绝无依据的数量和引用，至多一次答复修正。耗尽预算会返回清楚标记的本机回退，尽可能保留原文与库存。校验覆盖来源、数量和结构，无法证明所有自然语言建议的语义正确性。

标准输出每行一个 JSON。`run_id` 关联日志，`session` 为输入标识，`provider` 与 `model` 标明来源，`snapshot` 为授权样本，`answer` 是答复，`sources` 为出处列表，`usage` 记录模型轮数、真实工具调用次数和毫秒数。`status` 可取 `chat`、`clarify`、`answer`、`insufficient`、`fallback` 或 `rejected`。发生工具失败后即使保留部分证据，`error` 仍可显示最近错误。真实 CLI 使用 `chatgpt`，模拟测试使用 `simulation`。模型不可用时不会偷偷切换到模拟模型。

本轮引用完整覆盖一份需求清单和每件材料时，`assessment` 给出随身缺口、营地可取数和取料结论。`ready` 仅代表随身材料已齐，`collect` 需回营地取料，`partial` 表示营地只能补一部分，`missing` 表示营地也无法补齐。引用不足时没有整份清单结论。若模型正文数字校验失败且清单证据完整，宿主丢弃正文，仅展示已核对的材料结论，记录 `degraded`、`answer_origin=verified_evidence` 和 `error=unverified_quantity`。

日志默认追加到 `%TEMP%\paimon-agent\trace.jsonl`，可用 `--trace` 指定包外的 JSONL 文件。事件包括 `start`、`decision`、`tool_start`、`tool_end`、`skipped`、`rejected`、`fallback` 和 `finish`。按 `run_id` 筛选，用 `finish.answer_sha256` 核对标准输出的 UTF-8 答复。会话标识和检索词只记摘要。日志包含工具名、手册 ID、合成物品和数量、耗时及错误码，不保存问题原文、密钥、完整提示、原始模型输出或思维链。

真实模型会收到玩家输入、有限历史、上述工具定义与所需手册内容、合成事实和错误码。不要输入私人资料。授权由原 `LocalAccount` 适配器使用，独立包不带授权文件。若授权失效，使用源码库原有派蒙向导登录流程重新授权。客户端无需自行处理令牌。

## 验证与故障复现

```powershell
# 仅对含 agent-manifest.json 的 CLI 独立包校验文件
py -3.12 -I -S -B -X utf8 tools/freeze-paimon-mcp.py --verify .
py -3.12 -I -S -B -X utf8 tests/paimon_memory.py
py -3.12 -I -S -B -X utf8 tests/paimon_agent.py
py -3.12 -I -S -B -X utf8 tests/paimon_mcp.py
```

三套测试都使用真实 stdio 子进程和本地手册模型，不联网。记忆回归使用临时 SQLite 和模拟模型动作。智能体回归复现越权、重复、会话隔离、数量或引用错误、超时及恢复。MCP 回归覆盖协议、工具和取消。正常参数和主动缩短预算的方式如下。

| 参数 | 默认值 | 演示 |
| --- | --- | --- |
| `--max-rounds` | 7 | 设 1，首次查询后无法再调用模型时保留已查事实 |
| `--max-tools` | 8 | 设 0，模型提出读取时触发 `tool_budget` |
| `--tool-timeout-ms` | 5000 | 设 1，检索重排超时后模型可报告缺项 |
| `--model-timeout-s` | 18 | 设 0.05 模拟模型等待超时 |
| `--timeout-s` | 75 | 设 0.1 触发本轮总时限 |

时限按单轮问答计算，启动发现和进程退出单列。超时丢弃迟到结果，已开始的同步网络或 ONNX 计算可能在后台收尾。真实模型自主选择工具，精确复现某条分支请运行模拟测试。

## 从源码冻结

沿用第三阶段的独立 MCP 和 RAG 资源。源码工作区还需在 `.tools/paimon-chatgpt` 准备 LangGraph 及授权适配器依赖，已有完整目录时跳过安装。对空目录可执行下列命令。

```powershell
py -3.12 -m pip install --no-cache-dir --target .tools/paimon-chatgpt -r services/paimon-agent/requirements.txt
py -3.12 -I -S -B -X utf8 tools/freeze-paimon-mcp.py --agent --output (Join-Path $env:TEMP "paimon-agent-new-build")
```

只接受新目标目录。包内 `agent-manifest.json` 记录版本和 SHA-256，校验也检查额外文件。把测试输出与日志留在包外。
