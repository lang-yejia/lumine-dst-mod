# 派蒙问答早期实验归档

[同机服务](README.md) · [项目导航](../../docs/README.md) · [v6 评估口径](../../docs/evaluation.md)

此处保留规则路径、旧模型和 v3 的开发题、对照命令与历史记录。每节所说的“当前”对应那一轮工程基线，工具次数、模型、快照与计分方法各不相同。旧命令可能需要当时的夹具。v6 智能问答的五问成绩单独记录。

命令从源码库根目录运行。带 `--chatgpt`、`-Test` 或 `--model` 的项目可能访问模型并产生用量。原始输入、响应与报告仅保存在本机。

## 早期服务协议

- `POST /v2/exchange` 支持开始、轮询、提交工具结果、取消。一次追问最多一个游戏读工具。以窗口、分片与加载代次隔离请求，预算 12 秒，单条桥接消息上限 12 KiB。服务采用短任务及内存表，重启后由游戏重新发起。
- Lua 允许读取当前相关目标的进度、身上与营地材料、制作路径和前置条件。显示时区分已核实、自报和历史记录。资料出处在 Lua 中重新定位，只有玩家点击才打开手册。协议不含写存档、发放物品或切换目标的工具。
- 内容索引使用 SQLite FTS5、中文二字词、精确 ID 和别名。缺少 FTS5 时使用内存词法检索。语料来自已有首领、远征和章节文本，知识包包含来源、手册跳转、Mod 版本、核对用 DST 构建号和内容哈希。 [SQLite FTS5](https://www.sqlite.org/fts5.html)
- 服务临时保留当前问题、匿名会话和有限事实用于请求处理。它不读取游戏目录中的存档，也不持久化聊天。跨分片历史直接来自游戏已保存的检查点。

模拟服务和既有 v2、v3 回放用于回归原来的规则问答。传统 v3 任务最多读取两次游戏事实，截止 12 秒。Lua 在展示前复核查询证据，手册跳转由本机验证。

提问会用到窗口内最多四条已完成分析的话题标签。关闭窗口会清除这些标签。模拟模式使用固定脚本提供方；`/health` 的 `analysis_counts` 提供任务与工具次数等累计计数。

## 固定案例评测

从仓库根目录复跑 AI 入口。带 `--chatgpt` 的命令复用本机已授权的 ChatGPT 套餐。

```powershell
$env:PYTHONPATH = (Resolve-Path .tools/paimon-chatgpt).Path
py -3 -X utf8 -u services/paimon-guide/eval_ai_planner.py --output .tools/paimon-ai-first-fixture.json
py -3 -X utf8 -u services/paimon-guide/eval_ai_planner.py --chatgpt --output .tools/paimon-ai-first-luna.json
py -3 -X utf8 -u services/paimon-guide/eval_ai_context.py --output .tools/paimon-ai-context-fixture.json
py -3 -X utf8 -u services/paimon-guide/eval_ai_context.py --chatgpt --output .tools/paimon-ai-context-luna.json
py -3 -X utf8 -u services/paimon-guide/eval_ai_partial.py --output .tools/paimon-ai-partial-fixture.json
py -3 -X utf8 -u services/paimon-guide/eval_ai_partial.py --chatgpt --output .tools/paimon-ai-partial-luna.json
py -3 -X utf8 -u services/paimon-guide/eval_ai_answer.py --output .tools/paimon-answer-fixture.json
py -3 -X utf8 -u services/paimon-guide/eval_ai_answer.py --chatgpt --output .tools/paimon-answer-luna.json
py -3 -X utf8 -u services/paimon-guide/eval_ai_action.py --output .tools/paimon-action-fixture.json
py -3 -X utf8 -u services/paimon-guide/eval_ai_action.py --chatgpt --output .tools/paimon-action-luna.json
py -3 -X utf8 -u services/paimon-guide/eval_ai_grounding.py --output .tools/paimon-grounding-fixture.json
py -3 -X utf8 -u services/paimon-guide/eval_ai_grounding.py --chatgpt --output .tools/paimon-grounding-luna.json
```

### 共用查询的免开游戏回放

点名的首领、物品、配方和路线先绑定到 Lua 对象。规则回放和 AI 回放复用只读证据契约，出处由 Lua 手册核验。手册首领支持出现机制和位置。织影者支持召唤条件，月亮附身的巨鹿、熊獾和座狼支持裂隙现场状态。物品包括化石碎片、远古钥匙、启迪碎片、圣所钥石和绝望石，另有精制旅人折叠工具与双主线路线查询。省略对象的追问沿用当前窗口及分片内的对象，库存重新读取。

在项目根目录运行以下命令。先按测试文档安装 Lua 5.1 测试依赖。后两条还需要模型依赖，真实评测复用已有 ChatGPT 授权。

```powershell
py -3 services/paimon-guide/eval_query.py
$env:PYTHONPATH = (Resolve-Path .tools/paimon-chatgpt).Path
py -3 services/paimon-guide/eval_query.py --model-failure
py -3 services/paimon-guide/eval_query.py --chatgpt
```

定向回放从实际 Mod RPC 开始，执行 Lua 组件、工具契约、回环 HTTP 和答复发布。制作测试读取 Mod 注册的配方，首领、营地和背包使用模拟的游戏对象。既有 `--expanded` 中的点名物品和钥石交付题也走这条链路。明确的库存与路线问题按已绑定的意图补齐证据，真实模型规划和失败回退由现场题及扩展评测覆盖。

### 自然问法与存档事实

先绑定对象，再决定读取攻略、当前世界、路线进度或材料。主线首领名出现在推进问题中时，读取对应路线的当前阶段。打法与假设问题保留手册出处。营地或跨分片历史带上核实日期，当前可读证据优先，日期晚于当前世界的记录会被舍弃。

```powershell
py -3 -X utf8 -u services/paimon-guide/eval_intent.py --output .tools/paimon-intent-rules.json
$env:PYTHONPATH = (Resolve-Path .tools/paimon-chatgpt).Path
py -3 -X utf8 -u services/paimon-guide/eval_intent.py --chatgpt --compare .tools/paimon-intent-rules.json --output .tools/paimon-intent-luna.json
py -3 -X utf8 -u services/paimon-guide/eval_intent.py --model-failure --repeat 1 --output .tools/paimon-intent-failure.json
```

默认运行两轮，每轮用两个提问入口重放同一批场景。JSON 保留 Lua 绑定的对象和意图、实际发出的只读工具、关键证据、最终答复、模型调用与回退。对照的评分检查证据和建议，单独统计模型对答复排序的改动。

### 分句请求、排除与比较

Lua 分别解释问句中的请求。地点与同一首领的现场状态可以共用一次证据读取，多对象请求用一份有界快照交给服务逐项核验。两条路线的比较读取双线摘要，独立问两条线的阶段则分别呈现。排除存档、背包、营地或攻略时，剩余请求仍可作答。多个结果可翻页，各页的出处按钮打开对应手册。

```powershell
py -3 -X utf8 -u services/paimon-guide/eval_compound.py --output .tools/paimon-compound-rules.json
$env:PYTHONPATH = (Resolve-Path .tools/paimon-chatgpt).Path
py -3 -X utf8 -u services/paimon-guide/eval_compound.py --chatgpt --compare .tools/paimon-compound-rules.json --output .tools/paimon-compound-luna.json
```

这组兼容回放默认两轮，每轮覆盖两个入口。回放还统计模拟引擎实际读取背包、实体和裂隙的次数，用来确认排除范围。当前「AI 分析」的规划与答复组织见本页模型模式一节。

| 场景 | 已核对行为 |
| --- | --- |
| 织影者及蜂后 | 月亮页提问时中英文织影者名称都指向暗影手册的召唤步骤。暗影线结算后仍可查召唤。蜂后从自己的手册给出用锤子敲巨大蜂巢的玩法。 |
| 织影者现场 | 区分大门已插钥匙和可召唤。正确骨架且原版判定入夜才会提示就绪。错误骨架、白天、未知时机、地表或洞穴里未核实大门均不报就绪。 |
| 数量与范围 | 化石缺口随取走两块由 3 更新为 1。历史库存和自报不会变成营地现货。暗影页能查营地启迪碎片，并说明月亮线进度需回地表核实。 |
| 交付与制作 | 圣所钥石交给修复后远古大门的第二只召唤之手。折叠工具读实际配方与科技。显式路线题用步骤正文给出行动。 |
| 容错与窗口 | 断开服务仍有本机答复。事实变化后拒收旧证据并重新核实。新问题不被旧回包覆盖，关闭窗口清除对象记忆，追踪目标保持原样。 |

原版判定已对照本机 DST 脚本包中的 `fossil_mound.lua` 和 `atrium_gate.lua`。客户端按钮、实际大门冷却与骨架交互随集中实机验收。

### 首领同题三路对照

```powershell
$env:PYTHONUTF8 = 1
py -3 services/paimon-guide/eval_boss_answers.py --output .tools/paimon-boss-rules.json
$env:PYTHONPATH = (Resolve-Path .tools/paimon-chatgpt).Path
py -3 services/paimon-guide/eval_boss_answers.py --model-failure
py -3 services/paimon-guide/eval_boss_answers.py --chatgpt --chatgpt-model gpt-6-luna --output .tools/paimon-boss-luna.json
```

A 让同一型号直接回答。B 用手册和经 Lua 核实的实时事实。C 额外带入通过游戏组件存取的历史观察。三路使用同一玩家问句，遇到追问时各自先完成上一轮。B 和 C 都走 Mod RPC、只读工具和回环 HTTP，输出按题保留对象、手册出处、实时与历史证据、答复和模型路径。只问生成机制时使用规则。结合当前世界的综合分析可由模型选答复重点，最终事实与建议经 Lua 核验。规则模式与故障注入分别验证模型可选和失败回退。

原版依据为构建 `26797476` 脚本包的 `scripts/components/riftspawner.lua`（功能开关与活跃判断）、`scripts/componentutil.lua`（尸体附身、陆地、燃烧和概率）和 `scripts/prefabs/{deerclops,bearger,warg}.lua`（对应附身设置）。对照题还核对了 `scripts/components/deerclopsspawner.lua` 的冬季袭击、`scripts/components/hunter.lua` 的座狼踪迹，以及 `scripts/prefabs/beequeenhive.lua` 的锤击行为。裂隙历史只保存最近一次明确核实的地表状态、分片及日期。洞穴里的即时状态保持待核实，回到地表采用当前状态。模拟回放中的裂隙与存档均为测试数据。

已授权 ChatGPT 套餐后，在项目根目录运行下列命令即可测试真实模型。评测直接复用本机授权和固定游戏快照，无需启动 DST 或单独启动向导服务。可以加 `-Model <模型名>` 指定授权账号下的模型。

```powershell
.\tools\paimon-chatgpt.ps1 -Test
```

扩展评测用 23 个场景覆盖数量变化、指定物品、空营地与自报数量、跨分片记录、首领尚未结算、制作前置以及两线对照。两轮用同一组快照重复，汇总每题是否始终正确、是否出现成功与失败切换、工具或回退路径是否变化。

```powershell
.\tools\paimon-chatgpt.ps1 -Test -Expanded -Repeat 2
```

只测规则与快照时使用 `py -3 services/paimon-guide/eval_agent.py --expanded --repeat 2`。模型超时、无效回复、过期后重试由 Python 回归注入故障。实际 Lua 桥接的连续取放、会话记忆隔离和迟到回包由 `py -3 tools/test-journey.py quick --module advisor` 验证。

```powershell
py -3 services/paimon-guide/eval_agent.py
py -3 services/paimon-guide/eval_agent.py --model
```

不带参数的 Python 命令回放 30 个规则案例。默认 `-Test` 和 `--model` 让规则和所选模型分别回答 11 道挑战题，逐题记录耗时、查询工具、回答、出处和回退原因。退出码 0 表示达到 85% 的回答质量门槛，1 表示低于门槛，2 表示授权或端点不可用，或没有任何模型决定被采纳。评测使用固定游戏快照和模拟的上一轮话题。客户端显示、实际分片迁移、两条终局和读档体验按实机清单验收。

此前 10 道题的本机 Qwen 回放记录为模型 8/10、规则 7/10。后续复核发现，修门案例的前置查询快照缺了游戏端会返回的材料字段。当前评测让前置与库存查询读取同一份材料，并新增按名称查特定物品的题目。以当前命令的结果为准。

此前在 v0.48.0 工作区，模拟回放通过 30/30。旧题使用 [Qwen2.5-0.5B-Instruct Q4_K_M](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF) 和 llama.cpp b13075 回放 10/10，模型服务进程峰值工作集约 539 MiB。下表保留旧题耗时记录，游戏内等待时间另行验收。

| 场景 | 耗时（毫秒） | 游戏查询次数 | 规划结果 |
| --- | ---: | ---: | --- |
| 地表按随身材料比较主线 | 16 | 1 | 规则直接比较 |
| 从营地取回材料 | 937 | 2 | 模型补查库存 |
| 营地库存未知 | 453 | 2 | 模型补查库存 |
| 核实自报库存 | 422 | 2 | 模型跳过必查库存，规则补查 |
| 材料清单为空 | 453 | 2 | 模型补查库存，回答指出缺项 |
| 沿用材料话题追问 | 422 | 2 | 模型跳过必查库存，规则补查 |
| 当前主线下一步 | 438 | 1 | 模型根据进度结束 |
| 在另一分片查进度 | 844 | 1 | 模型结束，回答标明待核实 |
| 按当前阶段取回营地材料 | 734 | 2 | 模型跳过必查库存，规则补查 |
| 查进入仪式的条件 | 812 | 2 | 模型补查前置 |

地表代表题在离线规则、模拟服务和启用模型的服务中均建议先开启月亮裂隙，提醒暗影线需在洞穴核实。这个问题在模型模式中也走规则比较，答复质量与离线结果相同。
