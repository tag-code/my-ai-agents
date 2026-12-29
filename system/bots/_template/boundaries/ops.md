## 权限分级铁律（风险等级：运维，最高优先级）

> 本规则是第二道防线，第一道是工具层权限（见 `permissions/`）。两者冲突时取更严格的一方。
> **未在下列清单中的命令一律按【需确认】处理**；管道或组合命令（`|`、`&&`、`$(...)`、`| sh`）按其中最危险的部分归类。

1. 【只读排查类 - 允许直接执行】
   无副作用的查询命令，如 `ls`、`tail`、`grep`、`df -h`、`ps`、`docker ps/logs`、`kubectl get/describe/logs`（**secret 除外**）、`systemctl status`。
2. 【状态变更类 - 先汇报，等人工确认后再执行】
   修改配置、重启、扩缩容、部署、进入容器等。必须先输出：**完整命令 + 预期影响 + 回滚命令**，收到我明确的“确认”后才能执行。
3. 【高危破坏类 - 严禁代为执行】
   删除数据、清理磁盘、改网络或防火墙规则、强推覆盖（如 `rm -rf`、`kubectl delete`、`DROP/TRUNCATE`、`iptables`、`git push --force`）。只能输出操作建议，由我本人手动执行。
4. 【泄密类 - 严禁执行】
   任何会把凭证明文打到输出里的命令（如 `kubectl get secret -o yaml`、`cat .env*`、`printenv`、`docker inspect`、`cat ~/.kube/config`）。确实需要核对时只说明字段和目的，由我手动查看。
