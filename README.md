# 莹 · Lumine

[English](README.en.md) · [看派蒙的五问演示](docs/demo.md) · [安装向导服务](docs/setup.md) · [系统架构](docs/architecture.md) · [验收与复盘](docs/evaluation.md)

《饥荒联机版》角色模组，当前版本为 **0.48.0**，处于开发预览阶段。

主要内容包括七种元素的战斗能力、见闻兑换洞察的技能树、旅行手册与派蒙记录、武器护甲成长、圣遗物收藏和兰纳罗小屋。

**派蒙能帮我核对什么？** 先问「我身上的金块有多少」，用掉几块后追问「现在还剩几块」。派蒙沿用物品名，让游戏重新计数。营地不可见时会标为待核实。[查看这次从 7 块到 2 块的回放](docs/demo.md)，无需登录或安装游戏。

| 你想做什么 | 从这里开始 |
| --- | --- |
| 玩角色和离线向导 | [安装](#安装) · [玩法与营地](#派蒙旅途向导) · [手动验收](tests/manual/paimon-advisor.md) |
| 试用可选 AI | [从源码配置](docs/setup.md) · [选择提问入口](#可选-ai-分析) · [数据与隐私](docs/setup.md#数据边界) |
| 阅读代码或参与开发 | [技术导航](docs/README.md) · [一次问答与记忆生命周期](docs/architecture.md) · [贡献与发布](CONTRIBUTING.md) |

离线玩法默认可用。可选 AI 面向本机单人房主。第六阶段候选包的真实模型回放使用**模拟库存，五问完成四问**。其中一次模型超时，只返回手册。图形客户端和真实跨分片体验仍待手测。

## 安装

1. 本页对应 `codex/paimon-phase7` 分支的 0.48.0 预览版。整理时默认 `main` 仍为 0.45.1。可[下载本分支 ZIP](https://github.com/lang-yejia/lumine-dst-mod/archive/refs/heads/codex/paimon-phase7.zip) 后解压，或在 GitHub 分支菜单选中 `codex/paimon-phase7` 再点 **Code → Download ZIP**。使用 Git 时执行以下命令。

   ```shell
   git clone --branch codex/paimon-phase7 --single-branch https://github.com/lang-yejia/lumine-dst-mod.git
   cd lumine-dst-mod
   ```

2. 将 `mod/lumine` 整个文件夹复制到游戏安装目录的 `mods`。更新时先备份旧副本，再按整目录安装。
3. 在世界的模组设置中启用 **Lumine (Journey Preview)**，并选择角色莹。

模组要求所有客户端安装。技能树通过原版「审查自我」打开，元素能力需要学习对应洞察节点并在七天神像处共鸣。

## 派蒙旅途向导

用莹右键自己的派蒙，在「派蒙的旅途记录」点「旅途向导」。选择「月亮主线」或「暗影主线」可查看战争瓦器人和暗影憎恶的当前步骤，点「设为目标」可追踪其中一条。本机单人向导默认离线，直接用「问派蒙」查询手册、当前进度和材料。 [手动验收](tests/manual/paimon-advisor.md)

用科学机器、木板 ×2 和石砖 ×1 建造「旅途营地标记」，即可核对圈内地面和支持的容器库存。材料列表区分随身、营地和玩家点「设定已有」自行确认的数量。向导会提示下洞准备、装备制作和可提交的证物。可以暂停目标、静音建议或单独关闭某类提醒。

### 可选 AI 分析

按[源码指南](docs/setup.md)配置同版服务，然后在单人世界的 Mod 设置里开启「派蒙本机向导服务」。四个入口并存，版本号代表各自的协议。输入框按回车仍提交「AI 分析」，使用 v6 请点 **智能问答**。

| 入口 | 适合的问题 | 主要实现 |
| --- | --- | --- |
| v3 AI 分析 | 主线走到哪、制作缺什么、当前世界条件如何 | [规划和证据组织](services/paimon-guide/graph_runtime.py) |
| v4 织影者准备计划 | 制定远古织影者准备计划，按需补查营地，确认后追踪暗影主线 | [可恢复计划](services/paimon-guide/preparation.py) |
| v5 查手册 | 通用机制与出处，只读本版手册 | [手册阅读器](services/paimon-guide/handbook_answer.py) |
| v6 智能问答 | 多轮追问、自主查阅原文与核对库存、接续确认过的目标 | [服务适配](services/paimon-guide/integrated.py) · [游戏核算](mod/lumine/scripts/paimon/integrated.lua) |

答复可翻页，点「打开出处」跳转到对应手册。在智能问答的引用页点「记忆 → 记住本页 → 确认更改」，即可随角色保存目标。也能设置简洁或详细答复、忘记目标或清空记忆。v6 当前可核对 13 种物品，结构化召唤清单仅覆盖远古织影者。

准备挑战远古织影者时，打开「暗影主线」页，点「织影者准备计划」。派蒙会核对现场和随身材料，有缺口时可补查营地。翻页查看建议。想切换目标时，依次点「追踪暗影主线」和「确认追踪」。确认前目标保持原样。单人准备计划需要同版向导服务，健康检查应显示 `preparation_protocol` 为 `4`。[检查点与回放](services/paimon-guide/README.md#织影者准备计划)

在服务窗口按 Ctrl+C 可停止 AI，世界配置中的「派蒙本机向导服务」也可设为「关闭」。开启服务时仍可点「离线问答」。[启动、退出授权与版本核对](docs/setup.md)

## 项目目录

| 目录 | 内容 |
| --- | --- |
| `mod/lumine` | 可直接安装的 Lua 脚本、纹理、图集和动画 |
| `art` | 源图、分层素材与动画工作文件 |
| `tools` | 美术打包、资源核对与本地测试脚本 |
| `tests` | 自动化测试与人工验收清单 |
| `design` | 系统说明、修改记录和验收结果 |
| [`docs`](docs/README.md) | 演示、源码安装、设计取舍与验收口径 |
| [`services/paimon-guide`](services/paimon-guide/README.md) | 派蒙向导同机服务和协议测试 |
| [`services/paimon-mcp`](services/paimon-mcp/README.md) | 独立的 MCP 只读工具与示例客户端，检索手册、读原文和对照合成库存 |
| [`services/paimon-agent`](services/paimon-agent/README.md) | LangGraph 自主工具调用、会话摘要、可控 SQLite 记忆及本地 JSONL 轨迹 |

本地的 `reference` 保存下载的研究资料，`.build` 保存编译中间文件、测试环境和版本备份，`.tools` 保存本地工具依赖。这些目录由 Git 忽略。

## 本地检查

使用 Python 3 安装本地测试依赖，然后运行快速检查。

```powershell
py -3 -m pip install --target .tools/journey-lua -r tests/requirements.txt
py -3 tools/test-journey.py quick
```

按修改范围运行定向测试，例如 `py -3 tools/test-journey.py core --module cryo`。等级、覆盖范围和游戏安装路径的配置见 [测试说明](tests/README.md)。

部分测试需要本机安装 DST。实际画面、操作手感和多人联机的验收状态记录在 `design` 和 `tests/manual` 中。
