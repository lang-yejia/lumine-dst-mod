# 派蒙智能问答 · 单人隔离版

仅供已持有独立验收包的玩家。请在含 `installed-manifest.json` 的包根目录打开 PowerShell。GitHub 源码不包含游戏副本或安装清单，源码读者请使用仓库内 `docs/setup.md`。

Windows x64，需要已安装的 Python 3.12 x64、`py` 启动器及本机已有的游戏使用权限。依赖、手册、中文向量模型、重排模型及索引已随包提供。包内不带授权和玩家存档。请保留整个目录。

## 启动

1. 在 PowerShell 运行以下命令。已有派蒙授权时直接复用。首次授权或授权失效时，在启动命令末尾加 `-Login`，按浏览器提示完成登录。服务默认使用 `gpt-6-luna`，需要网络和该账号的可用额度。

   ```powershell
   powershell.exe -NoProfile -File .\tools\start-paimon-acceptance.ps1 -Mode Guide
   ```

2. 等待服务监听，在同一包根目录另开 PowerShell 检查。应看到 `agent_protocol` 为 6，`analysis_protocol` 为 3，`preparation_protocol` 为 4，`handbook_protocol` 为 5，`handbook` 中 dense、rerank 均为 True。若端口被占用，请先确认旧服务已退出。

   ```powershell
   Invoke-RestMethod http://127.0.0.1:17654/health
   ```

3. 准备手测时由玩家在第二个窗口执行下列命令。客户端以离线模式启动，使用包内的 `client-data`、`client-cloud`。新建单人世界，启用 Lumine (Journey Preview)，将 Mod 设置「派蒙本机向导服务」设为「开启」。默认关闭时仍能用离线向导。

   ```powershell
   powershell.exe -NoProfile -File .\tools\start-paimon-acceptance.ps1 -Mode Client
   ```

4. 用旅行者右键派蒙，从「派蒙的旅途记录」进入「旅途向导」。输入问题后点 **智能问答**。回车仍走原「AI 分析」。只看通用资料可点「查手册」，不希望使用模型可点「离线问答」。暗影主线的「织影者准备计划」保留独立确认追踪。

## 三步试用

- 问「我随身有多少金块？」取放后继续问「刚才那件现在还有多少？」。答复按本轮读取的数量更新。营地不可见时显示待核实。
- 问「查手册，核对召唤远古织影者还缺哪些材料」。查看随身、营地、已放置与缺口，翻页或点「打开出处」。查其他首领也可直接点名，例如「克劳斯在哪儿出现？」。
- 在带出处的智能问答页点「记忆」→「记住本页」→「确认更改」。确认窗口为 15 秒。可改简洁或详细，详细模式会另附原文页。随游戏正常保存读档后问「按我保存的目标再核对材料」。可选「忘记目标」或「清空记忆」并确认。清空同时移除偏好。记忆不会更改追踪。

退出时在服务窗口按 Ctrl+C。授权单独保存在本机，可用 `py -3.12 -I -S -B -X utf8 services/paimon-guide/server.py --mode chatgpt --logout` 退出派蒙授权。无需调用模型时可用 `-Mode Mock` 启动固定演示，演示会按首个检索结果读手册与清单，仅供链路检查。

## 证据、记忆和范围

单人房主通过 `agent` RPC 向同机 `POST /v6/agent` 发起异步请求。LangGraph 根据 Skill、问题和现有证据自主决定澄清、检索、读原文、盘点或答复。stdio MCP 在手册专用模式仅提供搜索和原文。库存工具回到游戏主线程，按白名单逐件核实。游戏不接入 CLI 的合成样本。每轮最多 7 次决策、8 次读工具、65 秒。关闭窗口、切换分片、被新请求取代或过期时忽略迟到回复。展示前复读物资、比对原文，Lua 核算数量，校验通过后才确认本轮上下文。模型出错时尽量保留已核实内容，或提示重试。

当前可盘点 13 种物品。结构化召唤清单首例为远古织影者。已插钥匙和已拼化石在现场能核实时计入清单。材料足够仍需核实时间、大门及骨架。更多路线进度、制作科技与世界条件可用「AI 分析」。智能问答的短期话题限本窗口、分片和本次服务进程。长期目标为玩家确认过的手册 ID，绑定手册版本，与偏好一起随角色存入当前世界。回滚会恢复对应存档的记忆。

云端模型可见原问题、工具说明、有限的话题或待澄清语境、是否有目标、按需召回的目标条目、检索候选和原文、所查物品的数量及缺口。不会自动上传角色身份、坐标、完整背包、原始存档或凭据。请勿在提问中填写隐私。包内 `guide-data/agent.jsonl` 记录匿名会话、工具、数量、出处、耗时、错误及投递结果，`guide-data/preparation.sqlite3` 保存准备计划检查点。请将这些运行数据留在本机。

## 离线自检

以下命令从隔离包根目录运行，无需游戏或模型登录。校验清单覆盖出厂文件，后续生成的运行数据另存。

```powershell
py -3.12 -I -S -B -X utf8 tools/freeze-paimon-integrated.py --verify .
py -3.12 -I -S -B -X utf8 tests/paimon_integrated.py
py -3.12 -I -S -B -X utf8 tools/test-paimon-layout.py --dst-root game
```
