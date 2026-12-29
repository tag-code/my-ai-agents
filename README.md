# my-ai-agents · 专家档案库

## 项目主线 · 跨设备、跨 Agent 的个人「共享大脑」

**在任何一台设备上积累的经验，换台电脑、换个 Agent 也能接着用。** 你用自己的云端 Git 仓库统一保存五类内容，各个接入的 Agent 共用同一套档案。

- **专家**（`workspace/bots/`）保留专家的人设、经验和实践案例。
- **技能**（`workspace/skills/`）保存可以反复使用的工作方法和脚本。
- **个人档案**（`workspace/profile/`）记录你的行为习惯、协作偏好和长期记忆。
- **项目档案**（`workspace/projects/`）沉淀你参与过的项目架构、模块边界与内部设计取舍（不存具体业务代码）。
- **轻量待办**（`workspace/todos/`）记录跨设备、跨项目接力推进的当前焦点待办与月度完成归档。

每台接入的设备都能写入档案，按需[上传、下载或双向同步](#公司和家里怎么同步)。默认范围 `all` 包含以上五类内容。换新电脑时，从自己的云端仓库恢复已上传的档案即可。不同 Agent 读取偏好的方式取决于各自的接入配置。

例如，在公司用 Claude Code 把一次排障经验写入专家记忆并上传。回家用 Codex 下载后，就能查到这次处理记录，继续使用同一套技能和个人偏好。

**后续开发以这条主线为准。** 优先让记录、同步和复用更简单。更新程序、内置示例或模板时，必须保留用户已有的个人档案、自建专家和自定义技能。

## 调用专家与查找经验

**查以前的经验**，可以直接问 AI “哪位专家处理过 Redis 问题？找到当时的记录和处理步骤。”AI 可通过本机的 `INDEX.md` 定位到对应专家、记忆行和案例原文。即使还没生成索引，也可以在仓库根目录运行 `python scripts/catalog.py --search "Redis"` 实时检索。

链接内置技能后，可以在支持这些技能的工具里用 `use-bot` 点名单个专家，或串联多个专家接力。无需往业务项目里复制专家配置，Orca 等编排工具可选。

| 智能体 | 技能目录（`link_skills.py` 一键软链） | 怎么调用专家 |
|---|---|---|
| Claude Code | `~/.claude/skills/` | 会话中直接说 `use-bot <专家> ...` |
| Codex | `~/.codex/skills/` | 会话中直接说 `use-bot <专家> ...` |
| Antigravity | `~/.gemini/config/skills/`（或 `skills.json`） | 会话中直接说 `use-bot <专家> ...` |
| OpenCode | `~/.config/opencode/skills/` 或 `~/.claude/skills/` | 会话中直接说 `use-bot <专家> ...` |
| [DeepSeek Harness](docs/操作手册.md#deepseek-harness)（`dsh`） | `~/.dsh/skills/` | 会话中直接说 `use-bot <专家> ...` |
| Gemini CLI / 其他无技能目录工具 | — | 对话首句直接读或 `@~/my-ai-agents/workspace/bots/<role>/SOUL.md` 与 `MEMORY.md` |

详见[操作手册第 3 节](docs/操作手册.md#3-在会话中调用专家use-bot)。

## 文档

| 文档 | 内容 |
|---|---|
| [档案检索与索引生成](docs/操作手册.md#按关键词找记忆) | 定位专家、记忆、案例和技能，查看如何生成和检查本地索引 |
| [个人档案模板说明](system/profile/README.md) | 了解空模板的结构和首次创建个人档案的方法 |
| [项目档案模板说明](system/projects/README.md) | 记录参与过的项目架构与内部设计取舍，按需跨项目参考 |
| [轻量待办模板说明](system/todos/README.md) | 冷热分离的跨设备焦点待办（`TODOS.md`）与月度完成归档 |
| [操作手册](docs/操作手册.md) | **上手先看这个**：安装、调用与串联专家（`use-bot`）、配置权限、日常使用、创建和维护专家、同步、密钥扫描、换电脑、命令参考、常见问题 |
| [从开放仓更新使用仓操作手册](从开放仓更新使用仓操作手册.md) | 从官方开放仓拉取最新脚本、内置技能与文档到个人使用仓，同时保留已有档案 |
| [方案指南](docs/多智能体-专家团-养成与持久化方案指南.md) | 设计思路：为什么这样分层、各部分的取舍，以及可选的多专家编排（Orca） |
| [system/skills/README.md](system/skills/README.md) | 技能格式约定、双层链接机制与 4 个内置技能 |

## 目录结构

仓库将**系统级基座（`system/`，随开放仓只读演进）**与**用户级资产（`workspace/`，跨电脑读写同步）**彻底分离。链接技能时先链 `system/skills/` 内置技能，再链 `workspace/skills/` 用户技能（同名时 `workspace` 覆盖 `system`）。Git 忽略本机生成的总索引 `INDEX.md`、个人索引 `workspace/profile/INDEX.md` 和项目索引 `workspace/projects/INDEX.md`。同步时用 `--pull`、`--push` 或 `--both` 指定方向；省略 `--scope` 等同于 `--scope all`。

```text
my-ai-agents/
├── INDEX.md                     # 根据本地档案自动生成的检索索引
├── system/                      # 系统级只读基座与参考模板（升级时不触碰 workspace/）
│   ├── agents.json              # 官方预置智能体注册表（Claude / Codex / Antigravity / OpenCode / DSH 等）
│   ├── skills/                  # 内置核心技能（use-bot / create-bot / update-bot / manage-agents）与 _template/
│   ├── bots/                    # 新专家模板 _template/（new_bot.py 使用）及 example-* 静态参考示例
│   ├── profile/                 # 个人档案空模板和说明（--init-profile 模板源）
│   ├── projects/                # 项目架构档案空模板和说明（--init-project 模板源）
│   ├── todos/                   # 轻量待办事项空模板和说明（--init-todos 模板源）
│   └── templates/               # 阶段交接报告等通用模板（handoff-report.md）
├── workspace/                   # 用户级跨电脑共享资产（真正启用并同步的私有数据）
│   ├── profile/                 # 使用仓创建或下载的真实个人档案
│   │   ├── INDEX.md             # 自动生成的个人档案索引
│   │   ├── PREFERENCES.md       # 少量通用偏好
│   │   ├── preferences/         # 工作协作、交付格式等场景偏好
│   │   ├── memory/              # 背景与经验、长期目标、约定与术语等个人记忆
│   │   └── MEMORY.md            # 个人记忆与拆分说明
│   ├── projects/                # 使用仓创建或下载的参与项目架构与内部设计档案
│   │   ├── INDEX.md             # 自动生成的项目档案索引
│   │   └── <slug>/              # 每个项目一个目录（PROJECT.md 主卡 + 可选平级 <topic>.md 专题）
│   ├── todos/                   # 使用仓创建或下载的轻量待办事项（TODOS.md + archive/YYYY-MM.md）
│   ├── bots/                    # 用户自建并持续积累记忆的真实专家（SOUL.md / MEMORY.md / incidents/ / permissions/）
│   ├── skills/                  # 用户自建或 --adopt 收编的技能，每个技能一个子目录
│   └── agents.json              # （可选）用户新增或覆盖的自定义智能体，自动叠加在 system/agents.json 之上
├── local.json                   # 本机技能链接、补链选择和备份记录，不随仓库同步
├── AGENTS.md                    # 本仓库 AI 引导（首次未软链技能前，直接用 AI 打开本仓库也能操作）
├── scripts/
│   ├── catalog.py               # 列清单、检索记录、初始化个人/项目/待办档案、检查和重建索引
│   ├── _profile.py              # 个人档案规则、索引渲染、检索与初始化
│   ├── _projects.py             # 项目档案规则、索引渲染、检索与初始化
│   ├── _todos.py                # 轻量待办事项规则、索引渲染、检索与初始化
│   ├── bootstrap.py             # 新机器一键初始化与本机卸载
│   ├── link_skills.py           # 技能正向链接：自选智能体、自定义目录、保存 / 撤销 / 清理
│   ├── _skill_adopt.py          # 本地技能发现与原子收编（link_skills.py --adopt）
│   ├── doctor.py                # 环境体检
│   ├── new_bot.py               # 从 system/bots/_template 生成新专家骨架
│   ├── lint_bot.py              # 专家与技能规范体检
│   ├── sync.py                  # 按范围下载、上传或双向同步编排
│   ├── _sync_guard.py           # 同步预检、防整份删除与受保护目录补丁备份还原
│   ├── _sync_scope.py           # Git 临时索引树运算与局部更新比对
│   ├── scan_secrets.py          # 密钥扫描（pre-commit 调用，也可手动扫描目录）
│   ├── _fs_links.py             # 跨平台软链 / Windows Junction 与冲突备份状态机
│   └── _common.py               # 共用基础模块：常量、密钥正则、git 调用、双层配置与技能发现
├── .githooks/pre-commit         # 极简 sh 转发，调用 scan_secrets.py
├── tests/                       # 标准库回归单测（python -m unittest discover -s tests）
└── docs/                        # 操作手册、方案指南
```

## 运行环境

所有脚本都是 **Python 3.8+**，只用标准库，Windows / macOS / Linux 通用，不需要 bash。按方向同步需要 **Git 2.23+**。

- 文档里统一写 `python`。macOS / Linux 上如果没有 `python` 命令，换成 `python3`；Windows 也可以用 `py -3`。
- `~` 在 Windows 的 cmd 里不会展开：在 cmd 里用 `%USERPROFILE%\my-ai-agents\scripts\sync.py`，在 PowerShell 里用 `$HOME\my-ai-agents\scripts\sync.py`。也可以先 `cd` 到仓库，再运行 `python scripts\sync.py --pull --scope bots -n` 预览专家下载。
- Git 钩子 `.githooks/pre-commit` 由 Git（包括 Git for Windows 自带的 sh）执行，会自动依次寻找 `python3`、`python`、`py -3`。

## 3 分钟恢复（新电脑）

换电脑前，先在旧电脑上[上传全部档案](#公司和家里怎么同步)。新电脑克隆自己的使用仓，已有副本就从使用仓下载。这样可以直接恢复个人偏好、长期记忆、专家、技能和智能体注册表，无需初始化个人档案。确保 `origin` 指向自己的使用仓。

**方式 A（直接让 AI 代劳）**：克隆后用你的 AI 工具打开本仓库目录（根目录自带 `AGENTS.md` 引导），直接对 AI 说**“帮我初始化这个专家库并链接技能”**（Claude Code 说“读 `AGENTS.md` 帮我初始化”）。

**方式 B（终端执行命令）**：

```bash
git clone <你的使用仓地址> my-ai-agents-personal
cd my-ai-agents-personal
python scripts/bootstrap.py --link-skills              # 链接 ~/my-ai-agents、启用钩子，并交互选择要把技能链接到哪些智能体
python scripts/catalog.py --write                      # 按本机档案重建索引
python scripts/doctor.py                               # 体检：确认一切配置正确
```

可选：安装 [gitleaks](https://github.com/gitleaks/gitleaks#installing)（macOS 用 `brew install gitleaks`，Windows 用 `winget install gitleaks` 或 `scoop install gitleaks`），让密钥扫描更全面。

### Windows 验证步骤

Windows 分支在 macOS 上做过自动单测与模拟验证（跨平台可先跑 `python -m unittest discover -s tests`），第一次在 Windows 上使用时建议按下面步骤确认一遍：

1. 运行 `python scripts\bootstrap.py --link-skills`：
   - 开启了“开发者模式”时，应提示“已创建软链接”；
   - 没开启时，应提示“已创建目录联接（Junction）”。
2. `dir %USERPROFILE%` 能看到 `my-ai-agents` 这一项，类型是 `<SYMLINKD>` 或 `<JUNCTION>`。
3. 运行 `python scripts\new_bot.py t-test --risk ops` 创建测试专家，检查 `python scripts\lint_bot.py t-test` 的中文输出。验证完删掉 `workspace\bots\t-test` 并用 `python scripts\catalog.py --write` 刷新索引。
4. 在任意记忆文件里临时加一行 `password = "abcd1234efgh"`，执行 `git add` 和 `git commit`，应被钩子拦下。验证完还原：先 `git restore --staged <文件>`，再 `git restore <文件>`。 <!-- gitleaks:allow -->

## 日常用法

只想看专家和技能清单时，在仓库根目录运行 `python scripts/catalog.py`。首次克隆、手动修改档案或直接用 `git pull` 更新档案后，运行 `python scripts/catalog.py --write` 生成或更新索引。用 `--check` 可离线检查索引是否最新。详见[按关键词找记忆](docs/操作手册.md#按关键词找记忆)。

1. **按需调用或串联专家（零项目配置）**：
   - 不点名专家时，可以照常工作或单独加载个人偏好；
   - 查看可用专家：`use-bot 列出专家`；
   - 调用单个专家：`use-bot example-ops-expert 帮我排查……`（有没有项目目录都能用）；
   - 多专家接力：`use-bot 后端专家 开发完成后，交付给 测试专家 验收，最后各自总结`。
2. **沉淀记忆**：收尾时随口说一句**“总结本次会话，沉淀记忆”**（或“记一下这次的经验”，无需手打文件名）。专家会自动按自身规则把**通用知识**写进 `MEMORY.md` / `incidents/`，把单项目事实（如“`xxx.java` 第 5 行已加注释”）分流到当前项目的 `AGENTS.local.md`，详见[操作手册 5.5](docs/操作手册.md#55-项目规范和专家记忆怎么分)。
3. **跨电脑同步**。记忆默认保存在本地，要换电脑时可让 AI [上传或下载](#公司和家里怎么同步)。
4. **瘦身**。专家的 `workspace/bots/<role>/MEMORY.md` 超过 150 行时，对 AI 说“用 update-bot 给 <role> 做记忆瘦身”。

## 不用专家也能管理个人档案

个人偏好和长期记忆保存在 `workspace/profile/`。[`system/profile/`](system/profile/README.md) 只存放空模板，不参与索引、检索或档案同步。

新使用仓第一次记录时，可直接对 `manage-agents` 说“请长期记住，我希望先看结论再看依据”。它会按需初始化个人档案。也可以手动运行 `python scripts/catalog.py --init-profile` 创建空档案并刷新索引。已有 `workspace/profile/` 时，命令会原样保留整个目录，不补缺失文件。

日常工作先看 `workspace/profile/INDEX.md` 和 `workspace/profile/PREFERENCES.md`，再按任务选读相关主题。没有个人档案时正常继续。可以直接说“查看我的协作偏好”“把这条偏好改成先给摘要”或“忘掉这条偏好”。手动修改后运行 `python scripts/catalog.py --write` 刷新索引。

保存个人档案不会自动上传。下次按默认范围上传或双向同步时，有仓库读取权限的人可能看到这些记录。请核对使用仓的可见性，不要存入私密信息或密钥。具体用法见[操作手册 5.6](docs/操作手册.md#56-个人偏好和长期记忆)。

需要跨项目沉淀自己参与过的系统架构与关键设计取舍时，运行 `python scripts/catalog.py --init-project <slug>` 创建 `workspace/projects/<slug>/PROJECT.md`（复杂专题可在同目录下新增平级 `<topic>.md`），日常不默认加载，需要参考过往项目设计时用 `python scripts/catalog.py --search "关键词" --projects` 按需定位。详见[项目档案模板说明](system/projects/README.md)与[操作手册 5.7](docs/操作手册.md#57-项目架构档案)。

需要跨设备、跨 Agent 接力跟踪手头焦点待办时，首次运行 `python scripts/catalog.py --init-todos` 创建 `workspace/todos/TODOS.md`（已完成事项按月移入 `workspace/todos/archive/YYYY-MM.md`），检索历史待办可用 `python scripts/catalog.py --search "关键词" --todos`。详见[轻量待办模板说明](system/todos/README.md)与[操作手册 5.8](docs/操作手册.md#58-轻量待办事项)。

## 公司和家里怎么同步

两台电脑使用同一个 Git 远端和分支。可以直接对 AI 说，也可以在仓库根目录先执行下表中的预览命令，核对后去掉 `-n` 执行。

| 场景 | 对 AI 说 | 终端预览命令 |
|---|---|---|
| 公司下班前 | 把全部档案上传到云端 | `python scripts/sync.py --push -n` |
| 到家开始工作 | 把云端的全部档案更新到本地 | `python scripts/sync.py --pull -n` |
| 两台电脑都改过 | 让云端和本地保持一致 | `python scripts/sync.py --both --scope all -n` |
| 只更新专家和技能 | 只把专家和技能拉到本地 | `python scripts/sync.py --pull --scope bots,skills -n` |
| 只更新个人档案 | 只把我的个人档案拉到本地 | `python scripts/sync.py --pull --scope profile -n` |
| 只更新项目档案 | 只把项目架构档案拉到本地 | `python scripts/sync.py --pull --scope projects -n` |
| 只更新待办事项 | 只把我的待办事项拉到本地 | `python scripts/sync.py --pull --scope todos -n` |

**同步成功后无需手动重建索引。** `sync.py` 会自动更新本地索引，缺失时会补建。`-n` 预览不会写入索引。若提示“索引未更新”，按提示排查后运行 `python scripts/catalog.py --write`。

**默认范围 `all` 包含个人档案和项目档案**。上传包括专家、技能、可选的自定义 `workspace/agents.json` 以及[符合规则的个人档案和项目档案文件](docs/操作手册.md#81-直接告诉-ai-哪一端要更新)。下载时还接收 `docs/` 和 `system/`。双向同步只执行一次。

AI 按意思判断方向和范围。说“从云端更新专家”时，AI 会先问要不要带上技能及其他档案。明确说“只从云端更新专家”即可只下载 `workspace/bots/`。

**使用仓日常上传请用 `sync.py`**。脚本保护根目录下的 `scripts/`、`docs/` 和 `system/`。先用 `-n` 查看误改清单。正式上传时会先在本地备份并还原这些目录中已跟踪的改动。待推送的提交包含这些路径时，脚本会拦截上传。详见[使用仓上传时的目录保护](docs/操作手册.md#使用仓上传时的目录保护)。

AI 会先加 `-n` 离线预览。下载或双向同步包含技能时，脚本按本机已保存的偏好补链并清理已删除技能的失效链接。尚未入库的本地技能要先[收编](#技能链接)。范围与冲突处理见[操作手册第 8 节](docs/操作手册.md#8-跨电脑同步)。

## 创建与维护专家

内置参考示例专家位于 `system/bots/example-*`（仅作静态参考，不混入日常专家清单）。你在 `workspace/bots/` 下自建的专家才是日常真正启用并积累记忆的角色。

| 场景 | 推荐方式 | 手动方式 |
|---|---|---|
| 新建专家（写稿/文案） | 对 AI 说“用 create-bot 新建一个公众号文案主笔” | `python scripts/new_bot.py copywriter --title "文案主笔" --risk doc` |
| 新建专家（开发/数据） | 对 AI 说“用 create-bot 新建一个数据工程师” | `python scripts/new_bot.py data-engineer --title "数据工程师" --risk dev` |
| 新建复合专家（写稿+发飞书） | 对 AI 说“用 create-bot 新建一个内容运营，本地写稿并同步飞书” | `python scripts/new_bot.py media-ops --title "内容运营" --risk doc,collab` |
| 改人设或红线 | “用 update-bot 修改 example-ops-expert 的红线：……” | 直接编辑 `SOUL.md` |
| 记忆瘦身 | “用 update-bot 给 example-ops-expert 做记忆瘦身” | 按 `MEMORY.md` 顶部规则手动整理 |
| 体检 | “用 update-bot 体检所有专家” / “用 manage-agents 体检专家库环境” | `python scripts/lint_bot.py [role]` / `python scripts/doctor.py` |
| 收编本地技能与同步 | “收编本地新装技能，然后只上传技能到云端” | 用 `python scripts/link_skills.py --adopt` 收编，再用 `python scripts/sync.py --push --scope skills -n` 预览，核对后去掉 `-n` 上传 |

风险等级（共 5 档基础能力，平时单选，跨界角色支持逗号组合如 `--risk doc,collab` 或 `--risk dev,ops`）：
- `readonly`（只读分析/审稿，不可与其他档组合）· `doc`（本地文档/文案创作）· `dev`（改代码/跑本地脚本）· `collab`（飞书/邮件/共享云文档/公开发布）· `ops`（服务器/集群运维）。
- 风险等级决定默认操作边界和权限示例。要在其他项目中使用四个内置技能，请先链接到支持技能的工具（见下方“技能链接”）。

## 技能链接

链接到哪里由你决定：

```bash
python scripts/link_skills.py                                        # 交互选择
python scripts/link_skills.py --agents dsh --dry-run                 # 预览 DeepSeek Harness 的技能链接
python scripts/link_skills.py --agents claude,antigravity --save     # 只链接这两个，并记住本机选择
python scripts/link_skills.py --saved                                # 以后新增技能或 git pull 后，按本机记录一键补链
python scripts/link_skills.py --saved --prune --dry-run              # 预览补链和已删除技能的断链清理
python scripts/link_skills.py --adopt                                # 交互扫描：把本地新装的技能收编进仓库（以便上传 Git）
python scripts/link_skills.py --adopt my-skill --list                # 只查看指定技能的来源
python scripts/link_skills.py --adopt my-skill --saved               # 按名称收编指定技能，并同步软链到本机常用智能体
python scripts/link_skills.py --agents-detected --exclude codex      # 已安装的都链接，但不要 Codex
python scripts/link_skills.py --dir "~/.qoder/skills, ~/.doubao/skills"  # 未列出的智能体直接给目录
python scripts/link_skills.py --list                                 # 查看状态
python scripts/link_skills.py --unlink --agents codex --skills use-bot  # 只撤销 use-bot
python scripts/link_skills.py --unlink --agents codex                # 撤销
```

- **收编本地技能**时，`--adopt` 将技能文件复制到 `workspace/skills/`，跳过嵌套的 `.git`，并把工具里的原入口换成软链。入口可以是软链接或目录联接，技能内部不能含链接。多个来源同名时，请指定一个来源路径，`--force` 也不能同时收编多个同名来源。
- **保留原技能的 Git 历史**。若替换的本地目录含有 `.git`，脚本会在技能目录旁的 `__skills.bak/` 保留原目录并打印位置。这份备份只保存在本机，`--unlink` 不会自动还原它。
- **记住本机偏好（`--save` / `--saved`）**：不同电脑装的 AI 工具往往不同（如公司用 Codex、家里用 Antigravity）。首次链接加 `--save` 会把选择写入本机 `local.json`（已加入 `.gitignore`，不提交到 Git）；以后仓库新增技能或 `git pull` 更新后，直接跑 `--saved` 即可按本机上次的选择自动补链，无需重敲参数。
- 只在技能目录里为每个技能单独建链接，不动你原有的技能；遇到同名冲突时可以 `--backup-conflicts`：原内容移到 `__skills.bak/`，`--unlink` 时自动还原。
- 想把新的智能体变成可选项，可在 `workspace/agents.json` 里新增或覆盖（自动叠加在官方预置 `system/agents.json` 之上，`link_skills.py` 和 `doctor.py` 会同时生效）。
- 详见[操作手册 2.5～2.7](docs/操作手册.md#25-链接技能link_skillspy)。

## 安装和卸载会改哪些 Git 设置

`git clone` 后，Git 已能跟踪仓库文件的变化。安装时，`bootstrap.py` 额外为本仓库启用 `.githooks/pre-commit`。它在提交前扫描暂存内容里的疑似密钥，不会在后台监控或上传文件。

要卸载本机的仓库入口、技能链接和提交钩子，先预览，再按需执行。

```bash
python scripts/bootstrap.py --uninstall --dry-run
python scripts/bootstrap.py --uninstall
```

卸载会恢复安装前的钩子设置，保留档案、Git 文件跟踪、提交历史和远端。单独使用 `link_skills.py --unlink` 只撤销指定技能链接。整套卸载只处理有本机安装记录的项目，详见[卸载说明](docs/操作手册.md#28-卸载本机安装)。

## 安全约定

- 记忆里只写变量名、别名，不写明文密码和 Token；pre-commit 会拦截疑似密钥。
- 权限红线要靠工具层配置来强制（见各专家 `permissions/`），`SOUL.md` 里的规则只是第二道防线。
