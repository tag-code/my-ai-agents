---
name: update-bot
description: 修改已有人设或红线、整理专家记忆、体检专家档案。跨专家的个人偏好与个人记忆交给 manage-agents。日常追加专家经验按专家 SOUL.md 的规则处理。
---

# update-bot · 维护已有专家

专家档案库默认为 `~/my-ai-agents`。先确认要维护哪个专家，列出 `~/my-ai-agents/workspace/bots` 下的目录，忽略 `_template`。不存在时建议改用 `create-bot`。

> 脚本都是跨平台的 Python。下面的命令统一写成 `python`；当前系统没有 `python` 命令时改用 `python3`（macOS / Linux）或 `py -3`（Windows）。Windows 的 cmd 不展开 `~`，请改用 `%USERPROFILE%\my-ai-agents\...`。

根据用户意图选择一种模式。不确定时先运行体检，再根据结果给建议。

## 模式 A：修改人设或红线（SOUL.md）
1. 读取 `workspace/bots/<role>/SOUL.md`，理解现有结构。
2. 以对比形式展示改动（标出删除和新增的内容），并说明原因。
3. **红线只能收紧**。如果改动会放宽权限（例如把需确认的命令改为直接执行、删除禁止项），必须单独醒目提示风险，并请用户明确确认这一条。
4. 用户确认后才写入。
5. 如果改动涉及命令权限，同时检查 `permissions/` 下的示例是否要同步调整，并给出建议。

## 沉淀分流（写入任何记忆前都要做）
专家只保存**该领域的通用知识**。每条待写入的内容先分类：
- **使用者的个人偏好或个人记忆**，仅当用户明确要求长期保留时，转交 `manage-agents` 模式 E 处理。不要把个人资料复制给专家，也不要在专家瘦身时主动迁移或改写个人档案。
- **通用知识**（脱离当前项目仍成立）→ `MEMORY.md` / `incidents/`；
- **项目事实**（某文件某行、类名、路径、项目约定、提交号、内网地址）→ 当前项目根目录的 `AGENTS.local.md`，并确认项目的 `.git/info/exclude` 中有 `AGENTS.local.md`；
- **混合内容** → 拆开：抽象出的通用规律进 `MEMORY.md`，具体细节留在项目里。
- 例：“`OrderService.java` 第 5 行已加特殊注释”属于项目事实；“HikariCP 默认 `maximumPoolSize=10`，高并发易耗尽”属于通用知识。

## 模式 B：记忆瘦身（MEMORY.md + incidents/）
1. 先运行 `python ~/my-ai-agents/scripts/lint_bot.py <role>` 了解现状，重点看“疑似项目信息”警告。
2. **先做沉淀分流**：把已经混进 `MEMORY.md` / `incidents/` 的项目细节抽象成通用知识；无法抽象的列给用户，建议移到对应项目的 `AGENTS.local.md`（确属通用的，在行尾加 `project-ok` 标记）。
3. 整理 `MEMORY.md`：
   - 合并重复或相近的条目，保留最新日期；
   - 删除已下线的服务、旧架构等过期信息；不确定是否过期的，列出来问用户；
   - 超过两行的细节移到 `incidents/YYYY-MM-DD-<slug>.md`（按 `_TEMPLATE.md`），原处只留一行索引；
   - 已经复核过的 `待验证` 条目改为 `已验证`；无法复核的列给用户；
   - 目标：150 行以内，所有条目符合格式 `- [YYYY-MM-DD][来源][已验证|待验证] 内容`。
4. 展示整理前后的行数和主要改动（删了什么、合并了什么、移走了什么），确认后写入。
5. 再运行一次 `lint_bot.py <role>`，确保 0 错误。

## 模式 C：体检
1. 运行 `python ~/my-ai-agents/scripts/lint_bot.py [role]`，不带参数时检查全部专家。
2. 按结果给出修复建议：错误（✗）要修，警告（!）给出建议。
3. 用户同意后，再按模式 A 或 B 修复。

## 收尾
实际修改过人设、记忆或案例后，在档案库根目录运行 `python scripts/catalog.py --write`，让摘要、行号和详情链接与原文一致。仅体检或讨论方案时不写索引。

用户需要上传时，按 `manage-agents` 模式 B 确认范围。若只上传专家，先检查 `workspace/bots/` 下所有待上传改动。
```bash
python ~/my-ai-agents/scripts/sync.py --push --scope bots -n
python ~/my-ai-agents/scripts/sync.py --push --scope bots -m "docs(<role>): <本次改动摘要>"
```
**未经用户明确确认，不要擅自执行 git commit / push。**

## 禁止事项
- 不要写入凭证、Token、真实密码；体检报出疑似密钥时，改成变量名或别名。
- 不要删除专家目录或 `incidents/` 里的记录文件，除非用户明确要求。
- 只改用户指定的专家，不要顺手改其他专家或 `workspace/bots/_template/`。
