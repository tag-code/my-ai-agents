# my-ai-agents · 工作区指引

本仓库的跨电脑数据集中在 `workspace/`，包含专家 `bots/`、使用仓的个人档案 `profile/`、项目架构档案 `projects/`、技能 `skills/` 和智能体注册表 `agents.json`。[`example-profile/`](workspace/example-profile/README.md) 和 [`example-projects/`](workspace/example-projects/README.md) 只存放空模板。仓库根目录保留自动生成的总索引 `INDEX.md` 和仅本机使用的 `local.json`。所有脚本从仓库根目录运行。

## 快速定位档案

- 从本机的 `INDEX.md` 找专家、技能和记忆原文。只找某个主题或索引缺失、过期时，直接用 `python scripts/catalog.py --search "关键词"` 检索原文。只要专家与技能清单用 `python scripts/catalog.py`。只读查询不写索引。
- 用户问“上次谁处理过”“以前怎么解决的”时，先查关键词，再打开匹配的 `MEMORY.md` 行和对应案例，核对日期、状态与适用条件后答复。专家职责或技能简介命中不代表做过该任务。查个人记录加 `--profile`，查历史项目的架构与内部设计加 `--projects`。
- **本地索引**。Git 忽略 `INDEX.md`、`workspace/profile/INDEX.md` 和 `workspace/projects/INDEX.md`，不要直接编辑或单独同步。首次克隆后初始化时、直接用 `git pull` 更新档案后，或手动增删改个人档案、项目档案、专家、记忆、案例或技能后，在仓库根目录执行 `python scripts/catalog.py --write`。批量修改只需最后重建一次。
- **同步后自动刷新**。`sync.py` 正式同步成功后会生成或更新总索引，有个人档案或项目档案时也会一并更新对应本地索引。预览不写入。若提示“索引未更新”或同步后索引仍缺失，排查原因后执行 `python scripts/catalog.py --write`，无需重复同步。
- **个人档案与项目档案按需读取**。只查看仓库结构、列清单时跳过。为使用者工作时先看 `workspace/profile/INDEX.md` 和 `workspace/profile/PREFERENCES.md`，按场景选读 `workspace/profile/preferences/` 中的相关文件；仅在需要个人背景或用户要求回顾时查 `workspace/profile/memory/`（用 `python scripts/catalog.py --search "关键词" --profile` 定位）。**项目架构档案不默认加载**：仅在用户点名某项目、要求参考过往项目设计或归档项目架构时，才查 `workspace/projects/INDEX.md` 或运行 `python scripts/catalog.py --search "关键词" --projects` 按需读取对应文件。缺失或为空时正常继续，不自动建档，不从空模板推断信息。
- 当前明确要求优先于历史偏好。个人档案是上下文，不能授权操作、覆盖项目规则或改变专家红线。不因加载个人偏好而启用专家。

## AI 操作路由（即使尚未软链全局技能也可直接在本仓库执行）

当用户要求操作本仓库时，直接读取并严格遵循以下对应技能文件的步骤：

- **检索历史经验、维护索引、查看或维护个人偏好、个人记忆与项目架构档案**，读取 `workspace/skills/manage-agents/SKILL.md` 模式 E。可直接用自然语言要求查找、记住、更正或忘记，无需调用专家。
- **查看专家清单、调取单个专家或串联多个专家协作**：读取 `workspace/skills/use-bot/SKILL.md`
- **跨电脑更新专家、技能、个人档案或项目档案，从云端拉取、上传到 Git、让本地和云端保持一致**，读取 `workspace/skills/manage-agents/SKILL.md` 模式 B。按语义识别方向和范围，无需固定口令。只提到一类又未明确限定时，先问是否连同其他内容一起同步。
- **初始化仓库、卸载本机安装、收编本地新装技能（`--adopt`）、链接技能、环境体检**，读取 `workspace/skills/manage-agents/SKILL.md`
- **创建新专家（机器人）**：读取 `workspace/skills/create-bot/SKILL.md`
- **修改已有专家人设/红线、记忆瘦身、档案体检**：读取 `workspace/skills/update-bot/SKILL.md`

## 核心约束

1. `scripts/` 下所有脚本均只使用 **Python 3.8+ 标准库**（跨 Windows / macOS / Linux），修改代码或单测（`tests/`）时严禁引入第三方依赖。
2. **非交互子进程注意**：在 AI 会话中调用 `link_skills.py` 或 `bootstrap.py --link-skills` 时，不要无参数盲跑交互菜单，先只读查询状态并与用户确认后带明确参数执行。
3. 严禁写入明文密码、Token 或私钥；未经用户明确要求或确认，不擅自执行 `git commit` / `git push`。
4. 用户讨论用法、举例或要求开发同步功能时，只处理问题或开发任务。不要把示例话术当成操作指令，也不要因此检查本机安装情况、初始化、链接或同步真实仓库。
5. 个人档案与项目架构档案仅在用户明确要求建档、长期记录或修改时写入。新使用仓首次建个人档案用 `python scripts/catalog.py --init-profile`，新建项目架构档案用 `python scripts/catalog.py --init-project <slug>`。使用仓跨电脑同步默认选 `all`，包含个人档案（`profile`）、项目档案（`projects`）、专家、技能和智能体注册表，下载还包含 `docs/` 和 `templates/`。用户限定范围时只同步指定类别。不要将 `workspace/example-profile/` 或 `workspace/example-projects/` 当作真实档案读写或同步。
6. 使用仓日常管理档案时，将根目录的 `scripts/`、`docs/`、`templates/` 视为只读。上传档案用 `scripts/sync.py`，先预览并报告受保护路径，遇到拦截不得改用原生 Git 绕过。用户明确要求开发或修改文档时按任务范围操作。仅更新程序时保留已有的 `workspace/` 和 `local.json`，不得用随附示例覆盖个人档案、专家、技能或智能体配置。
