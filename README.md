# BookerGameStudio · bgs（Python）

[HKUDS/Game-Anything](https://github.com/HKUDS/Game-Anything) 中 **Game-Anything `ga` 门 CLI** 的 Python 重写。"把任何知识变成游戏。玩家与 AI 智能体共享同一套规则、种子与奖励。"

原版的 `ga` 是一个 Node.js 工具（`harness/cli/ga.mjs`），命令面很大。本项目保留这套**命令面**，用 Python 重写，并按 **BookerMarkdownTool 的模块架构**组织代码（见
[`doc/项目结构.md`](doc/项目结构.md)）：

- 单一入口，注册各子命令模块并派发；
- 通用助手（`util`）与领域客户端层（`runtime`）；
- 子命令模块遵循两种模式：**编排器 + 智能体**（如 `verify`）、**开放的 prepare/finish 循环**（如 `session`），外加纯 Python 工具。

> 命名说明：命令行工具名为 **`bgs`**（短名）与 **`game-studio`**（长别名），二者跑同一入口；包名为 `BookerGameStudio`；数据格式仍为 `ga.json`（与原版一致，未改名）。

非模型命令**仅依赖 Python 标准库**；模型命令惰性导入运行时依赖：图像/评审（`art critique`、`assets gen`、`art gen`/`art make image`）经 `openai.py` 的 `OpenAIClient` 走 **`openai` SDK**；视频（`art make video`、`assets gen --kind video`）经 `seedance.py` 的 `SeedanceClient` 走 **`requests`** 直连火山方舟。依赖原版运行时的命令——Playwright 浏览器、无头 RL 训练——会被检测到并以结构化的 `NOT_RUN` 报告呈现，而非伪造结果。

## 安装 / 运行

```sh
cd BookerGameStudio
pip install -e .            # 可选；安装 `bgs` 与 `game-studio` 两个控制台脚本
# 或直接从源码树运行：
python -m BookerGameStudio --help
```

工具装好后有两个名字：**`bgs`**（短）与 **`game-studio`**（长别名），二者等价；在源码树里 `python -m BookerGameStudio` 等价于 `bgs`。

退出码约定：`0` 通过 · `1` 检查失败 / NOT_RUN · `2` 用法错误。

## 全局 LLM 参数（与 BookerMarkdownTool 保持一致）

顶层解析器提供 BookerMarkdownTool 的同一套 LLM 公共参数，喂给 `openai.py` 的 `OpenAIClient`（所有大模型调用都经它）：

```
-m/--model -k/--key -r/--retry -tm/--temp -tp/--top-p -fp/--frequency-penalty
-pp/--presence-penalty -mt/--max-tokens -H/--host --emb -vm/--vmodel
-ik/--tti-key -ih/--tti-host -im/--tti-model -ua/--user-agent -ST/--no-stream
-eb/--extra-body -ct/--conn-timeout -rt/--read-timeout -rr/--repetition-regex
-TN/--no-think -D/--debug
```

默认值读自环境变量 `OPENAI_API_KEY`、`OPENAI_BASE_URL`、`OPENAI_CHAT_MODEL`、`OPENAI_VIS_MODEL`、`TTI_*`、`EMB_MODEL_PATH`。例：

```sh
bgs -k sk-... -H https://api.openai.com/v1 -vm gpt-4o art critique my-game --image shot.png
```

## 全局 Seedance 参数（与 BookerAutoVideo 保持一致）

视频生成（`bgs art make video`、`bgs assets gen --kind video`）走 `seedance.py` 的 `SeedanceClient`，由这组全局参数配置（默认值读自 `SEEDANCE_API_KEY` / `SEEDANCE_BASE_URL` / `SEEDANCE_MODEL`）：

```
-sk/--seedance-key  -sh/--seedance-host  -sm/--seedance-model  --poll-timeout
```

```sh
bgs -sk sk-... -sh https://ark.cn-beijing.volces.com/api/v3 -sm seedance-2.0 \
    art make my-game video --as clip --prompt "a ball bounces" --image key.png
```

## 命令速览

```sh
bgs where                      # 已安装的工具目录
bgs version                    # bgs 版本

# 引导式循环
bgs start my-game "一个烘焙班次的游戏，我为每辆货车挑选合适的排序规则"
bgs next my-game

# 生成一个可玩的起始游戏
bgs init my-game --id my-game --title "My Game" --template room-management
bgs serve my-game             # 真实的本地预览（loopback HTTP）
bgs verify my-game            # 纯 Python 套件运行；浏览器套件报 NOT_RUN
bgs spec-check my-game --lint # 校验 requirements.json
bgs build-id my-game          # 可玩构建摘要

# 美术 / 资源 / 风格
bgs art bible my-game
bgs art prompt my-game keyart
bgs art tier my-game
bgs -k KEY -H URL -vm gpt-4o art critique my-game --image qa/shots/frame.png
bgs assets check my-game
bgs styles list | bgs styles --serve

# 智能体 / 训练（受 Node/RL 门控 → 结构化 NOT_RUN）
bgs env my-game
bgs arena my-game --policies random,greedy
bgs runcard my-game

# 目录 / 发布
bgs registry check .
bgs publish my-game --registry registry.json
bgs hub --root .

# 评审
bgs session review my-game --host manual
bgs doctor                    # 工作区 + 宿主可用性
```

## 哪些命令在纯 Python 里可完整运行，哪些被门控

| 完整可跑 | 门控（需 Node 工具 / 提供商） |
| --- | --- |
| `where` `version` `help` | `serve --lang` 完整运行时、`checkpoint`、`shots`、`record`、`judge`、`replay`、`export` |
| `init`（起始脚手架） | `init --adopt`（绑定已创作内容） |
| `serve`（静态预览） | `env` `arena` `window` `evolve` `wrap`（无头规则 + RL） |
| `verify` — spec、assets、production、build；浏览器套件 → `NOT_RUN` | 浏览器驱动的套件 |
| `spec-check` `build-id` `playtest-summary` `blind-pack/import` `trust` `content check` | `validate` `playtest` `checkpoint` `shots` `record` `judge` |
| `registry check` `publish` `hub` `pack`（封面） | `pack --gif`、`showcase`、`mod *` |
| `styles list/check/serve`、`assets gen` / `art gen` / `art make image`（文生图，经 `OpenAIClient`，真实调用）、`art make video` / `assets gen --kind video`（图生视频，经 `SeedanceClient`，真实调用） | `assets fetch/import`、`art add/search/use/process`、`art make model/sound/voice/music` |
| `art critique` — 经 `OpenAIClient`（`openai.py`）真实调用视觉模型（`-vm/-m` + `-k`） | `session … --run`（需编码代理宿主） |

## 目录结构

```
BookerGameStudio/
  __main__.py        # 入口：构建解析器，register_all(subparsers)，派发
  __init__.py        # 包元信息 + HARNESS_DIR
  util.py            # 通用助手（I/O、哈希、模板、退出码）
  runtime.py         # 领域层（Package、serve、门控、宿主清单）
  agent.py           # 所有模型调用的封装：Agent 类，每个大模型/生成调用一个方法（供子命令复用）
  openai.py          # LLM 客户端层（openai SDK，移植自 BookerMarkdownTool）：OpenAIClient
  seedance.py        # 视频客户端（requests 直连火山方舟，移植自 BookerAutoVideo）：SeedanceClient
  pmt.py             # 所有提示词模板（中文，{XXX}_PMT 常量 + {..} 占位符）
  command_meta.py    # 命令表 + help 渲染
  subcommands/       # 每个命令一个模块，各自暴露 reg_subparser
tests/test_cli.py    # 进程内端到端测试
```

## 测试

```sh
pip install pytest
python -m pytest -q
```

## 许可

MIT。Game-Anything 项目及其捆绑组件均为 MIT；本项目是 CLI 命令面的独立 Python 移植。
