---
name: create-bot
description: 创建新专家，定义职责与风险等级，生成人设、记忆、案例和权限示例。用户说“新建或创建一个机器人、专家、bot、角色”时使用。
---

# create-bot · 创建新专家

专家档案库路径：`~/my-ai-agents`（若不存在，先让用户在仓库中运行 `python scripts/bootstrap.py`）。

> 脚本都是跨平台的 Python。下面的命令统一写成 `python`；当前系统没有 `python` 命令时改用 `python3`（macOS / Linux）或 `py -3`（Windows）。Windows 的 cmd 不展开 `~`，请改用 `%USERPROFILE%\my-ai-agents\...`。

## 步骤

### 1. 问清需求（一次问完，不要逐条追问）
- **专家 ID**：小写英文加短横线，如 `data-engineer`；没给就按职责建议一个，让用户确认。
- **角色名称**：中文标题，如“数据工程师”。
- **职责范围**：负责什么、不负责什么。
- **常用工具或场景**：常用软件、协作渠道、语言或平台（非技术岗位填文档格式、发布平台等即可）。
- **风险等级**（决定操作边界和权限示例，平时单选，跨界角色可用逗号组合如 `doc,collab` 或 `dev,ops`）：
  - `readonly`：只读分析、给建议（如审稿顾问、法务初审、代码审查；**不能**与其他档位组合）；
  - `doc`：在当前目录新建和改写文档/表格/素材（如文案主笔、产品经理、翻译、行业调研），不跑编译部署命令；
  - `dev`：在工作区/Worktree 改代码、文档或本地数据处理脚本并跑测试；
  - `collab`：调用飞书、邮件、共享云文档、浏览器或社媒后台等外部协同/发布工具（一切外发与改共享资产前必先确认草稿与接收方）；
  - `ops`：接触服务器、集群、生产数据库等真实技术环境。
- **额外红线**：用户特别要求禁止或必须确认的操作。

拿不准风险等级时选更严格的一档（非程序员写稿默认选 `doc`，还需发飞书/邮件/公开发布则选 `doc,collab`），并告诉用户原因。

### 2. 生成骨架（不要手工复制文件）
```bash
python ~/my-ai-agents/scripts/new_bot.py <role> --title "<角色名称>" --risk <档位或逗号组合>
```
- 提示已存在：停止创建，改用 `update-bot` 技能。
- 提示名称不合法：按规则修正后重试。

### 3. 起草 `SOUL.md`
打开 `workspace/bots/<role>/SOUL.md`，补全所有 `<!-- create-bot: ... -->` 标记处，补完后删除标记：
- **职责范围**：2～4 条，写清边界。
- **工作原则**：在通用原则后补充该角色特有的原则，如技术栈偏好、规范、质量要求。
- 所有专家共用的协作偏好在调用时由 `use-bot` 加载。不要把使用者的个人资料写进新专家的人设或初始记忆。
- **操作边界**：脚本已按风险等级插入默认内容，只能**追加**用户的额外红线，不要删减或放宽。

写入前先把完整草稿展示给用户，**确认后再写入文件**。

### 4. 调整权限示例（非 readonly）
`workspace/bots/<role>/permissions/` 里的示例已由脚本按所选风险等级复制或合并生成：如为技术开发角色可按技术栈调整 allow 列表（比如把 `npm test` 换成 `pytest`）；如为文案/协同角色保持最小命令白名单即可。deny 列表不要删减。

### 5. 体检与调用说明
```bash
python ~/my-ai-agents/scripts/lint_bot.py <role>
python ~/my-ai-agents/scripts/catalog.py --write
```
生成骨架时脚本会登记新专家。补完人设、体检通过后再次刷新索引，让检索结果反映最终职责。告知用户可用 `use-bot <role> <任务>` 调用。

### 6. 收尾
用户需要上传时，按 `manage-agents` 模式 B 确认范围。若只上传专家，先检查 `workspace/bots/` 下所有待上传改动。
```bash
python ~/my-ai-agents/scripts/sync.py --push --scope bots -n
python ~/my-ai-agents/scripts/sync.py --push --scope bots -m "feat(<role>): create bot"
```
**未经用户明确确认，不要擅自执行 git commit / push。**

## 禁止事项
- 不要在任何文件里写入凭证、Token、真实密码。
- 不要修改其他专家的文件，也不要修改 `workspace/bots/_template/`（除非用户明确要求改模板）。
- 不要修改 `~/.claude`、`~/.codex` 下的全局配置，只输出建议。
