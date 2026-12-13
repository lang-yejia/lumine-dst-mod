# 派蒙旅途向导同机服务

本机单人世界默认使用游戏内的离线向导。可选 AI 服务只监听游戏使用的同机回环地址 `127.0.0.1:17654`。服务需 Python 3.10 或更新版本，ChatGPT 模式的依赖由启动脚本安装。

## 启用和验证

1. 将同一修订的 `mod/lumine` 安装到游戏的 `mods/lumine`，保留同批 `services/paimon-guide`、`knowledge.json` 和 `tools/paimon-chatgpt.ps1`，按项目目录结构解压。在运行 DST 的同一台电脑上，从项目根目录启动服务。首次连接 ChatGPT 套餐时加 `-Login`。

   ```powershell
   .\tools\paimon-chatgpt.ps1
   ```

2. 在世界的 Mod 设置开启「派蒙本机向导服务」，进入单人世界。用莹右键派蒙，从「派蒙的旅途记录」点「旅途向导」。
3. 点击「AI 分析」或在输入框按回车提交 AI。点「离线问答」直接查询游戏内资料。关闭 Mod 设置后，离线入口显示为「问派蒙」。按「打开出处」跳到手册对应页。

用 `Invoke-RestMethod http://127.0.0.1:17654/health` 查看服务模式、协议和 `content_rev`。确认 `content_rev` 与安装副本的 `mods/lumine/scripts/paimon/bridge_revision.lua`、服务的 `knowledge.json` 一致。回环地址应走直连。在服务终端按 Ctrl+C 可停止服务。游戏内可继续用离线问答，或把「派蒙本机向导服务」设为「关闭」。

## 本期能力

- `POST /v2/exchange` 支持开始、轮询、提交工具结果、取消。一次追问最多一个游戏读工具。以窗口、分片与加载代次隔离请求，预算 12 秒，单条桥接消息上限 12 KiB。服务采用短任务及内存表，重启后由游戏重新发起。
- Lua 允许读取当前相关目标的进度、身上与营地材料、制作路径和前置条件。显示时区分已核实、自报和历史记录。资料出处在 Lua 中重新定位，只有玩家点击才打开手册。协议不含写存档、发放物品或切换目标的工具。
- 内容索引使用 SQLite FTS5、中文二字词、精确 ID 和别名。缺少 FTS5 时使用内存词法检索。语料来自已有首领、远征和章节文本，知识包包含来源、手册跳转、Mod 版本、核对用 DST 构建号和内容哈希。 [SQLite FTS5](https://www.sqlite.org/fts5.html)
- 服务临时保留当前问题、匿名会话和有限事实用于请求处理。它不读取游戏目录中的存档，也不持久化聊天。跨分片历史直接来自游戏已保存的检查点。

## 兼容协议和模拟回放

模拟服务和既有 v2、v3 回放用于回归原来的规则问答。传统 v3 任务最多读取两次游戏事实，截止 12 秒。Lua 在展示前复核查询证据，手册跳转由本机验证。

提问会用到窗口内最多四条已完成分析的话题标签。关闭窗口会清除这些标签。模拟模式使用固定脚本提供方；`/health` 的 `analysis_counts` 提供任务与工具次数等累计计数。

## 可选 LangGraph 模型模式

在服务所在的 Python 环境安装依赖，并设置兼容 Chat Completions 的模型地址与名称。模型服务可以在同机运行，云模型需由玩家自行选择和配置。密钥只在 Python 进程环境中使用。

```powershell
py -3 -m pip install -r services/paimon-guide/requirements-model.txt
$env:PAIMON_AI_BASE_URL = "http://127.0.0.1:8000/v1"
$env:PAIMON_AI_MODEL = "你的模型名"
$env:PAIMON_AI_API_KEY = "你的密钥"
py -3 services/paimon-guide/server.py --mode model
```

「AI 分析」用 `/v3/exchange` 将原问句交给 LangGraph。模型依照 [规划 Skill](skills/plan-guide-query/SKILL.md) 选择至多三项只读查询，或澄清缺少对象的任务。Lua 校验计划并读取事实，立即显示本机核实结果。随后模型依照 [答复 Skill](skills/compose-guide-answer/SKILL.md) 选择证据顺序、分段和中文衔接语。Lua 复核事实和出处后，将证据编号换成游戏端维护的原文。库存、阈值、达成状态和历史日期均来自核实后的原文。遇到引用错误、证据缺失或模型超时，玩家仍能看到本机核实结果。规划与读取预算为 12 秒，核实结果首次返回后，生成另有最多 8 秒的显示窗口。

浏览路线只用于当前路线的进度和材料类追问。模型声明每项查询的对象来源，服务端核对登记名、上轮对象、待选项或浏览路线。若模型想用浏览页补足对象，复核只看玩家原问句。查询对象未确定时，只有经复核可以独立完成的查询才提前执行。服务端可复核多对象是并列查询还是待选项，以及待选项是否需要读取当前存档。Lua 按受校验的候选顺序显示编号，等玩家选定再执行，收到下一条 AI 请求后消耗本次澄清。切换分片、关闭窗口、重新进入存档或改用离线问答时清理对应上下文。

上下文契约版本 5 的每项模型绑定包含 `anchor`、目录别名 `quote` 和前置条件 `after`。带条件的读取暂缓。可独立执行、已核实来源的读取保留，浏览页复核只审核附加的路线候选。附身形态的描述式原文可在登记的普通与附身形态间复核，复核只确认目标。比较计划仍需要全部比较对象齐备。模型可用 `plan.select` 选择候选编号并修改 `view`。已完成的读取随 `ai_followup.completed` 传到下一轮。更新时请配套更新 Mod、服务和生成的知识包。

## 使用 ChatGPT Plus 套餐额度

在项目根目录启动本机服务。首次运行会安装这个模式的依赖并打开 OpenAI 官方授权页面。

```powershell
.\tools\paimon-chatgpt.ps1 -Login
```

在浏览器选你的 Plus 账号，并同意派蒙向导使用 ChatGPT 套餐。如果端口 17654 上已经运行了旧的模拟服务，先在那个终端按 Ctrl+C 结束。终端显示服务已监听后，在游戏里开启「派蒙本机向导服务」，向派蒙提问并点「AI 分析」。

下次启动可省略 `-Login`。服务从已授权账号的模型列表优先选择 Luna、nano 或 mini。如果没有轻量模型，可以运行 `-ListModels` 查看，再加 `-Model <模型名>` 选择。如果 PowerShell 限制执行脚本，也可先安装 `requirements-chatgpt.txt`，再直接运行 `py -3 services/paimon-guide/server.py --mode chatgpt --login`。

Windows 会为当前用户加密本机授权记录。用 `-Logout` 断开派蒙。使用云端模型时，规划阶段会发送问题、已注册对象目录、浏览路线以及同窗口同分片的有限追问语境。答复阶段会发送本轮问题、已执行的只读查询描述和本轮用到的证据句，可能包含已授权范围内的随身或营地数量、世界条件、路线阶段、带日期的历史、自报和手册摘录。完整存档、玩家标识、坐标、分片标识及原始工具快照留在本机。「离线问答」只使用游戏内置手册与本机事实。 [ChatGPT 用量设置](https://chatgpt.com/settings/usage) · [套餐授权说明](https://help.openai.com/en/articles/20001542-using-your-chatgpt-plan-in-other-apps-and-sites)

答复生成契约 v2 用 `first_ref` 选择首答，再用 `lead` 和 `refs` 组织后续段落。证据分开记录当前判断、已知缺项 `blocker`、未知 `unknown` 与可执行动作 `action`。路线摘要传当前阶段的 `action`，配方查询传成品的 `readiness`，即便制作路径正检查中间件也可以判断成品能否直接制作。服务端仍先用 `draft` 返回本机结果，随后返回 `paragraphs` 或 `answer_fallback`。Lua 重新核对快照与出处，事实变化时显示重新核实后的本机答案。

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

## 更新知识包与运行测试

改动手册资料、工具注册表或 Mod 版本后，使用项目已有的 Lua 5.1 测试依赖生成配套文件。构建号代表核对时的 DST 安装版本。

```powershell
py -3 tools/build-paimon-knowledge.py --dst-build 26797476
py -3 tools/build-paimon-knowledge.py --check
py -3 -m unittest discover -s services/paimon-guide -p 'test_*.py'
py -3 tools/test-journey.py quick --module advisor
```

生成的 `knowledge.json` 与游戏的 `bridge_revision.lua` 应一并更新。更换知识包后重启服务。分发到游戏目录时，将同版本 Mod 和知识包配套使用。 [实机验收](../../tests/manual/paimon-advisor.md)

历史 `/v1/guide` 与模拟、规则兼容评测继续保留。当前「AI 分析」由模型选择共需哪些只读查询，并基于 Lua 核实的证据组织最终答复。Lua 复核事实、范围和出处，生成失败时显示本机核实结果。
