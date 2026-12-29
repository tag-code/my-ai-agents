# 个人记忆与拆分说明

只保留本人明确要求跨项目长期记住的事实、约定和目标。需要相关背景时按主题查阅，项目细节留在项目里。

## 记录格式

在 `memory/` 的相应主题中，每条写成 `- [YYYY-MM-DD] 主题 — 事实或目标`。日期取最近确认或更正的日期。目标如有期限，另写明到期日。不要保存对话全文、密钥、证件信息或第三方隐私。

## 怎样新建或拆分主题

1. 先在 `preferences/` 或 `memory/` 查找适合的主题。可在仓库根目录运行 `python scripts/catalog.py --search "关键词" --profile`。
2. 新文件放在所属目录的第一层，使用小写英文和短横线命名。保留文件名 `INDEX.md`、`README.md` 和 `TEMPLATE.md`，文件名中不要出现个人信息。
3. 过长的主题可拆成平级文件。例如把[长期目标](memory/long-term-goals.md)中的学习目标移到 `memory/learning-goals.md`。保留原日期和期限，每条只存一处。
4. 更正或忘记时直接修改原记录并处理重复项。完成后运行 `python scripts/catalog.py --write`，刷新两份索引。
