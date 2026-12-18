# 派蒙 MCP 只读工具

使用 [MCP Python SDK 1.30.0](https://pypi.org/project/mcp/1.30.0/) 的本地 stdio 服务。客户端启动子进程，用 `initialize`、`tools/list`、`tools/call` 交互，关闭输入流即可退出。无需启动游戏、HTTP 服务或登录模型账号。服务没有网络监听、模型 API 调用、下载、写档或操作游戏的工具。仅本机 CPU 运行手册检索模型。

## 直接演示

源码读者从仓库根目录按 `docs/setup.md` 配置依赖与模型后执行示例。独立 MCP 包面向 Windows x64 和 Python 3.12 x64，已带 Python 依赖、两套 ONNX 权重、分词器和索引，可直接从包根目录运行。

```powershell
# 仅对含 mcp-manifest.json 的独立 MCP 包校验文件
py -3.12 -I -S -B -X utf8 tools/freeze-paimon-mcp.py --verify .
py -3.12 -I -S -B -X utf8 services/paimon-mcp/client.py --timeout-demo
py -3.12 -I -S -B -X utf8 tests/paimon_mcp.py
```

客户端先发现工具，把真实重排预算缩到 1 毫秒触发一次 `timeout`，再在同一会话正常检索「召唤远古织影者需要哪些材料？」。去掉 `--timeout-demo` 可直接演示正常路径。客户端用命中的 `source_id` 读取原文，核对内容版本，从 `shadow/weaver` 清单取出化石碎片需求 8，再查两个合成样本。样本 `before` 随身 5、营地 3，随身缺 3。样本 `after` 随身 8、营地 0，随身缺 0。单件材料的缺口不能证明大门、骨架、夜间等条件已满足。

## 外部宿主

以下适用于接受 `mcpServers` 的宿主。其他宿主可选择 stdio，将同一命令和参数逐项填入。路径按实际安装位置调整，若宿主找不到 `py`，将命令换成 Python 3.12 x64 解释器的绝对路径并删去第一个 `-3.12` 参数。建议初始化超时至少 30 秒，留出加载权重的时间。

```json
{
  "mcpServers": {
    "paimon-handbook": {
      "command": "py",
      "args": ["-3.12", "-I", "-S", "-B", "-X", "utf8",
               "<absolute-path-to-project>/services/paimon-mcp/server.py",
               "--allow-snapshot", "before", "--allow-snapshot", "after"]
    }
  }
}
```

请将 `<absolute-path-to-project>` 替换为本地仓库或包根目录的绝对路径，JSON 中可用正斜杠。游戏内 v6 通过 `--handbook-only` 隐藏合成库存工具，单独由游戏执行库存查询。

只有进程启动方可决定样本范围。省略所有 `--allow-snapshot` 时只开放 `before`。显式指定时以所列集合为准，比如只传 `--allow-snapshot after` 将拒绝 `before`。样本是服务代码中固定的教学数据，不加载任何玩家文件。更换范围需重启子进程。无需在真实宿主中注册即可运行上面的示例。

## 工具契约

输入、成功输出和只读注解可通过 [tools/list](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) 查看。拒绝多余参数和隐式类型转换。成功结果同时提供 JSON 文本与 `structuredContent`。

| 工具 | 输入 | 返回与边界 |
| --- | --- | --- |
| `search_handbook` | `query` 非空且至多 200 字符，`mode` 默认 `rerank`，`limit` 1–10 默认 5，`timeout_ms` 1–15000 默认 5000 | `requested_mode` 和实际 `mode`，`mod_version`、`content_rev`、`live=false`，按名次排列的 `hits` 含 `source_id`、标题、路径、跳转和精确命中标记。候选仅供查证。 |
| `read_handbook` | `source_id`，如 `shadow/weaver` | 对应版本的原文 `text`、源文件标识、跳转及同出处的结构化召唤清单。空清单表示未提供。 |
| `get_inventory` | `snapshot_id` 和 `item_id`，物品可用 `fossil_piece`、`atrium_key`、`shadowheart` | `synthetic=true`、`live=false`、数据集版本、样本出处、随身 `carried` 与营地 `camp`。未记录的物品数量未知。 |

沿用第二阶段的 `lexical`、`dense`、`hybrid`、`rerank` 及低置信过滤。仅读取本包 `.tools/paimon-rag`。缺重排器时降为混合，向量模型缺失或索引版本不符时降为词法。超时演示和完整回归要求两套模型正常。

工具失败返回 `isError=true`，可从 `structuredContent.code` 或首段 JSON 文本读取 `unknown_tool`、`invalid_arguments`、`forbidden`、`not_found`（条目或样本物品未记录）、`no_results`（检索无可信命中）、`timeout` 或 `internal_error`。协议本身的格式错误由 SDK 处理。检索预算含排队时间。单工作线程串行执行原生检索，超时或取消后丢弃迟到结果，已进入 ONNX 的计算可能仍占用线程直到返回。读取原文和样本可继续执行。客户端可发 `notifications/cancelled`，本地读超时与服务返回的 `timeout` 分开处理。

## 开发环境复现

在仓库根目录使用独立、空的依赖目录。已有第二阶段资源时只需第一条安装命令。权重和索引的详细构建说明位于源码库的 `services/paimon-guide/README.md`，隔离包内已备好资源。仅开发者主动执行下载命令时需要联网。

```powershell
py -3.12 -m pip install --no-cache-dir --only-binary=:all: --target .tools/paimon-mcp -r services/paimon-mcp/requirements.txt
$env:PAIMON_RAG_DIR = Join-Path $PWD '.tools\paimon-rag'
py -3.12 -m pip install --no-cache-dir --target "$env:PAIMON_RAG_DIR\python" -r services/paimon-guide/requirements-rag.txt
py -3.12 -X utf8 services/paimon-guide/handbook_rag.py --download --build
py -3.12 -I -S -B -X utf8 tests/paimon_mcp.py
py -3.12 -I -S -B -X utf8 tools/freeze-paimon-mcp.py --output (Join-Path $env:TEMP "paimon-mcp-new-build")
```

打包只接受新目录。`mcp-manifest.json` 记录依赖版本、手册修订和除清单自身外全部交付文件的 SHA-256。校验会检查新增、缺失、链接及改动文件。使用 `-B` 避免写入字节码缓存。
