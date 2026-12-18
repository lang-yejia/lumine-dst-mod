# 谁决定查什么，谁确认事实

[技术导航](README.md) · [五问回放](demo.md) · [安装](setup.md) · [网关与诊断](operations.md) · [局限与复盘](evaluation.md)

派蒙把三个问题分开处理。模型决定玩家在问什么、接下来读什么。手册提供版本化的玩法依据。游戏主线程读取当前角色和世界，决定哪些结果仍可显示。玩家保留保存记忆和追踪目标的决定权。

## 系统架构

```mermaid
flowchart LR
    subgraph DST["单人世界 · Lua"]
        UI["旅途向导"] --> RPC["房主权限与窗口校验"]
        RPC --> Local["离线问答"]
        RPC --> Bridge["v6 任务与展示前复核"]
        Bridge --> Facts["随身 / 营地 / 放置量"]
        RPC --> Save["角色组件与确认操作"]
    end
    subgraph Host["同机 Python"]
        API["127.0.0.1 · v6/agent"] --> Graph["LangGraph 状态图"]
        Graph --> Check["引用与数量校验"]
        Check --> API
        Graph --> MCP["stdio MCP · 手册专用"]
        MCP --> RAG["词法 + 向量 + 重排"]
        RAG --> KB["版本化手册"]
        Graph --> Trace["本机 JSONL 轨迹"]
    end
    Bridge <-->|"异步轮询和按件回传"| API
    Graph <-->|"受约束动作"| Gate["v6 模型网关"] <--> Model["指定模型或模拟提供方"]
```

左侧的离线问答独立工作。v6 的 MCP 进程只注册 `search_handbook` 和 `read_handbook`。模型看到的 `get_inventory` 由 [GameGateway](../services/paimon-guide/integrated.py) 接管，挂起等待 Lua 回传。独立 CLI 的 `before`、`after` 样本没有进入这条路径。

### 为什么保留四种协议

| 协议与入口 | 查询和决策 | 结果与权限 |
| --- | --- | --- |
| [v3](../services/paimon-guide/graph_runtime.py) `/v3/exchange` · AI 分析 | 模型先规划至多三项只读查询，Lua 可读取路线、配方、追踪、物资和支持的现场事实 | 先显示核实结果，再让模型按证据编号组织。Lua 复核引用，生成失败保留本机结果 |
| [v4](../services/paimon-guide/preparation.py) `/v4/prepare` · 织影者准备计划 | Lua 串行取快照，图中现场与库存分支并行分析、汇合，必要时补查一次营地 | SQLite 检查点与 `interrupt` 等待确认。60 秒内同一作用域可跨服务重启用 `Command(resume=...)` 接续。复核通过后由 Lua 追踪暗影主线 |
| [v5](../services/paimon-guide/handbook_answer.py) `/v5/handbook` · 查手册 | 只用问题和手册，模型挑选有支撑的原句 | Lua 比对原句与跳转。没有库存或进度工具，模型故障可显示原文 |
| [v6](../services/paimon-guide/integrated.py) `/v6/agent` · 智能问答 | 逐轮决定澄清、召回、工具、补查、结束。可问手册与 13 种物品 | 展示引用和核算结果。手册目标、偏好由玩家另行确认。图没有追踪写权限 |

v4 是任务专用图，现场与库存分支分析同一份快照。v6 是通用问答图，批量提出的独立工具请求在当前实现中依次执行。需要核实路线阶段或制作科技时仍选 v3。

## 一次问答的时序

示例为一次同时需要手册和现有库存的请求。动作顺序由模型依照 [Skill](../services/paimon-agent/SKILL.md) 选择。闲聊、澄清或单件盘点都可以跳过检索。

```mermaid
sequenceDiagram
    actor P as 玩家
    participant L as Lua 界面与房主
    participant S as v6 服务
    participant G as 状态图与模型
    participant M as 手册 MCP
    P->>L: 点击智能问答
    L->>S: start（版本、作用域、请求号、问题、确认字段）
    S-->>L: waiting 与任务令牌
    S->>G: 启动本轮工作记忆副本
    G->>M: search_handbook
    M-->>G: 候选及来源 ID
    G->>M: read_handbook
    M-->>G: 原文、版本、可用清单
    loop 模型请求核对的每件物品
        G->>S: 请求只读库存
        L->>S: poll
        S-->>L: inventory（调用号、物品 ID）
        L->>S: observe（随身、营地或未知、已放置）
        S-->>G: 本轮证据
    end
    G-->>S: 答复及本轮证据引用
    L->>S: poll
    S-->>L: final（正文、原文、物品 ID、来源类型）
    L->>L: 重新盘点，核对原文并计算缺口
    alt 仍然有效
        L->>S: ack
        L-->>P: 显示结果与手册跳转
    else 物资发生变化
        L->>S: cancel
        L-->>P: 丢弃旧结果，提示重问
    end
```

- [RPC 层](../mod/lumine/scripts/paimon/advisor.lua)检查单人房主、本机开关和窗口。服务检查版本、请求、令牌、物品、调用号、数据类型与范围。关闭、换分片或请求被取代，Lua 不显示迟到结果。
- [图运行时](../services/paimon-agent/runtime.py)把 `decide` 接到 `recall`、`observe` 或 `verify`，再根据结果回到决策或结束。默认单轮上限为 7 次决策、8 次工具读取、总计 65 秒，单次模型预算 18 秒，工具预算 7 秒。v6 任务服务端保留至多 75 秒。
- [证据层](../services/paimon-agent/evidence.py)校验本轮引用、来源版本与重要数字。候选标题不能作原文。证据完整而正文数字未通过时，可仅返回核算所需的来源。无证据的澄清和资料不足有独立动作。
- [Lua 展示层](../mod/lumine/scripts/paimon/integrated.lua)按 `max(0, 需求 − 随身 − 已核实放置量)` 计算缺口。营地可取数另列，未知保留未知。数量足够仍可能需要核实夜间、大门或骨架。自然语言建议仍需玩家判断。

## 记忆生命周期

```mermaid
flowchart TD
    Open["打开向导窗口"] --> Work["按加载代次、角色、窗口、分片和记忆代次隔离"]
    Work --> Turn["本轮临时上下文与新证据"]
    Turn -->|显示前核验通过并 ack| Focus["近期事件、已确认对象或待澄清任务"]
    Focus -->|下一轮只沿用指代| Turn
    Turn -->|取消、过期或证据变化| Drop["舍弃本轮副本"]
    Focus -->|关窗、换分片或服务退出| End["新请求不再沿用旧窗口"]
    Focus -->|带出处的页面| Ask["玩家选择记住本页或设置偏好"]
    Ask -->|15 秒内确认| Save["当前角色存档中的目标 ID、修订和偏好"]
    Save -->|读档并校验版本| Availability["先提供目标可用性"]
    Availability -->|明确引用时召回目标并重读| Turn
    Save -->|确认忘记或清空| New["清除相应字段，切换记忆代次"]
    New --> Work
```

[工作记忆](../services/paimon-agent/memory.py)保存至多四条精简事件和当前焦点或未决澄清。只有必要的指代上下文进入下一轮；库存必须重新盘点。服务保留至多 16 个已确认窗口。关窗使旧作用域不可复用，内存副本可留到淘汰或进程结束。长期目标可用时先标记 `unread`，模型按需召回后才收到目标标题与 ID。无有效目标时隐藏 `recall_goal`。

[游戏组件](../mod/lumine/scripts/components/lumineadvisor.lua)把玩家确认的长期字段随角色序列化。版本不符时旧目标失效。读旧档会恢复当时的记忆。独立 CLI 使用另一套按玩家和世界隔离的 SQLite；v4 的 SQLite 存准备计划检查点。两者均不负责游戏内 v6 的长期目标。

## 技术选择及代价

| 选择 | 收益 | 代价或限制 |
| --- | --- | --- |
| LangGraph 与受约束动作 | 能区分工具失败、缺证据、重复调用和正常结束，复盘每轮决策 | 多轮云端推理增加等待时间，仍会超时 |
| 同机 HTTP 与 stdio MCP | Lua 只需异步回环请求，手册工具可独立发现和复用 | 多一个 Python 子进程，需保证两个检索入口资源一致 |
| [按条目检索](../services/paimon-guide/handbook_rag.py) | 120 篇短文各自保留跳转。中文二字词与 BM25、512 维向量经 RRF 融合，再做交叉重排 | CPU 模型有下载与加载成本。精确实体保护可能偏向短别名，命中实体也不能保证资料覆盖所问属性 |
| 游戏端复核、有限工具 | 限制误读和越权，能识别展示前换物 | 只有远古织影者有结构化召唤清单，工具未覆盖的世界状态仍需现场确认 |

[回放中的真实失败与取舍](evaluation.md) · [服务和隐私设置](setup.md)
