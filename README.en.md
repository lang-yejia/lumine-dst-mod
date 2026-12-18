# Lumine · Journey Preview

[简体中文](README.md) · [Five-question demo](docs/demo.md) · [Setup](docs/setup.md) · [Architecture](docs/architecture.md) · [Operations](docs/operations.md) · [Evaluation](docs/evaluation.md)

**Lumine 0.48.0** is a character mod for *Don't Starve Together*. It includes seven elemental combat styles, a skill tree powered by journey discoveries, a travel handbook, Paimon's journal, weapon and armor upgrades, collectible artifacts and an Aranara hut.

**Paimon can check what changed.** Ask how many gold nuggets you're carrying. Spend a few and ask “How many are left?” The assistant remembers the item and asks Lua for a fresh count. An unreachable camp stays unknown. [Read the 7 → 2 replay](docs/demo.md) without installing the game or signing in. The UI, examples and detailed engineering notes are in Chinese.

| Players | Developers |
| --- | --- |
| [Install the mod](#install-the-mod) · [Use Paimon](#use-paimon) | [Code map](docs/README.md) · [Request flow and memory](docs/architecture.md) |
| [Optional local service](#optional-local-service) | [Failure analysis](docs/evaluation.md) · [Contributing](CONTRIBUTING.md) |

## Install the mod

1. On GitHub, select the preview branch that includes the [v6 gateway](services/paimon-guide/model_gateway.py) and [operations guide](docs/operations.md), then choose **Code → Download ZIP**. After that branch is published, you can also clone it directly.

   ```shell
   git clone --branch codex/paimon-phase8 --single-branch https://github.com/lang-yejia/lumine-dst-mod.git
   cd lumine-dst-mod
   ```

   Back up any previous installation.
2. Copy the entire [`mod/lumine`](mod/lumine) folder into the game's `mods` directory. Replace the old folder as a unit when upgrading.
3. Enable **Lumine (Journey Preview)** in the world's mod settings and select 莹 (Lumine). All clients need the mod.

Open the vanilla skill tree through **Inspect Self**. Learn the corresponding Insight node and resonate at a Statue of The Seven to unlock an element.

## Use Paimon

Right-click your Paimon and choose **旅途向导** in **派蒙的旅途记录**. Switch between the lunar and shadow routes to review the next step toward their respective bosses (战争瓦器人 and 暗影憎恶). Choose **设为目标** to track a route. You can pause tracking, mute suggestions and disable individual reminders.

The offline guide works by default without Python or a model account. Ask about handbook entries, progress and materials. Craft a **旅途营地标记** at a Science Machine with two Boards and one Cut Stone. The guide counts ground items and supported containers within range, keeping carried, camp and self-reported quantities separate. It also suggests cave supplies, equipment and evidence to turn in.

## Optional local service

The integration targets a single-player host on Windows x64. From the repository root, with Python 3.12 x64 and `curl.exe` available, run the following in PowerShell. Setup downloads dependencies and two retrieval models into `.tools`. Omit `--rag` for lexical search. The service starts in mock mode for a scripted demonstration.

```powershell
py -3.12 -I -B tools/setup-paimon.py --service --rag
py -3.12 -I -S -B -X utf8 services/paimon-guide/server.py --mode mock
```

Stage 8 adds an explicit OpenAI-compatible mode, local metrics, usage limits and optional Docker deployment. These additions have had static review only. Stop with Ctrl+C before switching modes. For live answers, replace `--mode mock` with `--mode chatgpt --login`. Sign in through the browser and omit `--login` on subsequent starts. Access depends on account permissions and available usage. The cloud model receives your question, limited context and selected evidence, which can include inventory counts. Keep private data out of prompts. See [data handling and sign-out](docs/setup.md#数据边界).

Enable **派蒙本机向导服务** in the mod settings. The buttons coexist. Pressing Enter uses v3.

| Button | Use it for | Source |
| --- | --- | --- |
| AI 分析 · v3 | Quest progress, crafting and supported world conditions | [Planner](services/paimon-guide/graph_runtime.py) |
| 织影者准备计划 · v4 | Ancient Fuelweaver preparation on the shadow tab. Choose **追踪暗影主线**, then **确认追踪** to change tracking. | [Resumable plan](services/paimon-guide/preparation.py) |
| 查手册 · v5 | General handbook questions without inventory access | [Reader](services/paimon-guide/handbook_answer.py) |
| 智能问答 · v6 | Click to ask follow-ups, retrieve manual entries and recheck stock | [Graph](services/paimon-agent/runtime.py) · [Lua verification](mod/lumine/scripts/paimon/integrated.lua) |

Use **打开出处** to open a cited page. Under **记忆**, choose **记住本页** and **确认更改** to save a verified goal with your character. You can change answer detail, forget the goal or clear both fields. **离线问答** remains available.

**Scope and evidence.** The guide has 120 entries and v6 supports 13 inventory items. Only the Ancient Fuelweaver has a structured summoning checklist. In a release-candidate replay with a real model and simulated inventory, four of five tasks completed. One timed out after retrieving the handbook. A separate retry displayed verified counts after discarding the model's prose. The graphical client, real shard transfers, endings and old-save rollback still need hands-on verification.

For local development, see [test tiers](tests/README.md), [manual checks](tests/manual/paimon-advisor.md) and [repository boundaries](CONTRIBUTING.md). Keep private game copies, saves, credentials, model weights and traces out of Git.
