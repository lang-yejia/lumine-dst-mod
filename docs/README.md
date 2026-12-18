# 派蒙旅途向导

[中文首页](../README.md) · [English](../README.en.md) · [五问回放](demo.md) · [从源码启动](setup.md) · [架构图](architecture.md) · [部署与网关](operations.md) · [评估与复盘](evaluation.md)

如果只想了解派蒙能做什么，先读[同一件物品的两次盘点](demo.md)。要看代码，可以顺着下面这条路径，跟一次「智能问答」从输入到显示。

| 步骤 | 入口文件 | 建议观察 |
| --- | --- | --- |
| 1. 提问 | [原生界面](../mod/lumine/scripts/screens/lumine_advisor_screen.lua) → [RPC](../mod/lumine/scripts/paimon/advisor.lua) | `Submit`、`request_seq`、单人权限与窗口校验 |
| 2. 排队与取证 | [Lua 适配器](../mod/lumine/scripts/paimon/integrated.lua) ↔ [HTTP 路由](../services/paimon-guide/server.py) ↔ [异步任务](../services/paimon-guide/integrated.py) | `Start`、`Integrated.exchange`、`GameGateway` |
| 3. 选择下一步 | [运行时 Skill](../services/paimon-agent/SKILL.md) · [状态图](../services/paimon-agent/runtime.py) | `action_schema` 限定可选动作，`Turn.run` 连接决策、召回、观察和校验 |
| 4. 查出处 | [MCP 客户端](../services/paimon-mcp/client.py) → [手册工具](../services/paimon-mcp/server.py) → [混合检索](../services/paimon-guide/handbook_rag.py) | `--handbook-only`、`source_id` 与 `content_rev` |
| 5. 核对物资 | [随身](../mod/lumine/scripts/paimon/advisor_facts.lua) · [营地](../mod/lumine/scripts/paimon/advisor_camp.lua) · [现场](../mod/lumine/scripts/paimon/boss_summon.lua) | 未知营地、已插钥匙、已拼化石 |
| 6. 展示和记忆 | [证据校验](../services/paimon-agent/evidence.py) · [工作记忆](../services/paimon-agent/memory.py) · [角色组件](../mod/lumine/scripts/components/lumineadvisor.lua) | `render`、`Present`、`ack`、`OnSave` 与 `OnLoad` |

## 其他入口

- [同机服务](../services/paimon-guide/README.md)记录 v3 的规划与生成、v4 的准备计划和 v5 的手册问答。各协议同时存在。
- [独立 MCP](../services/paimon-mcp/README.md)与[独立 CLI](../services/paimon-agent/README.md)供开发者理解工具和记忆。它们使用合成库存，不会连接玩家世界。
- [源码安装](setup.md)面向克隆仓库的读者。[隔离包说明](../services/paimon-guide/INTEGRATED.md)仅供已持有本地测试包的人使用。
- [贡献和发布范围](../CONTRIBUTING.md)说明哪些文件需要一起更新、哪些数据必须留在本机。

## 历史设计与实验

这些材料保留当时的问题、实现方向和测量口径。当前能力以[协议说明](architecture.md)为准，候选包表现见[评估记录](evaluation.md)。

| 材料 | 阅读用途 |
| --- | --- |
| [早期手册设计](../design/paimon-journey-journal-redesign.md) · [目标与界面改版](../design/paimon-guide-redesign.md) | 理解手册、旅途目标与材料来源 |
| [架构审查](../design/paimon-agent-architecture-review.md) · [分阶段计划](../design/paimon-ai-guide-engineering-plan.md) | 区分当时的验收目标、实验方案和已落地功能 |
| [旧问答实验归档](../services/paimon-guide/EXPERIMENTS.md) | 查看 v3 等较早入口的固定问题、命令、对照及 Qwen 数据，勿与 v6 合并计分 |
