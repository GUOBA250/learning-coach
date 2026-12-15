# Learning Coach 离线运行包

需要 Python 3.11 或更高版本。完整版含按包名所列架构构建的 macOS 练习室。本地临时签名只用于一致性检查，未做开发者公证。初次验证请使用新目录。

先从可信来源核对安装脚本和归档的 SHA-256。安装脚本、校验清单和目标压缩包放在一起。把示例中的文件名和摘要换成对应的值。

```sh
home=$(mktemp -d)
python3 -I install_runtime.py "$archive" --sha256 "$checksum" --home "$home"
cd "$home/current"
python3 -m coach --help
printf '{}\n' | python3 -m coach catalog --home "$home"
```

- 轻量版支持本地建课、排课、记录、审核与规则。用 `register` 提交课程和来源，用 `schedule` 读取进度。`answer-preview` 预览，复核后才用 `answer-record` 写入。技能入口位于 `skills/coach-core/SKILL.md`。
- 完整版增加原生课堂、记忆、共享练习室和备份。原生消息依赖有权限的宿主。首次绑定须本人核对新课堂；后台同步或远端备份未接通时保留本地状态。练习室见 `CoachRoom.app`，交接规范见 `packages/bridge/handoff.md`。
- 切换版本时保持 `--home` 一致。安装前备份数据。每个版本写入独立的 `releases` 目录，成功后切换 `current`。重复安装相同版本只复验和切换，发现文件不同则拒绝覆盖。使用 `rollback` 输入 `{"name":"先前版本号-lite"}` 可切回已验证版本，随后重新进入 current。此操作只切换程序，数据库和学习记录独立于发布目录。跨数据库版本恢复须先在新目录试验。
- 学习工作区与个人配置放在版本目录外。安装程序不会改写现有 Codex 技能、账号、自动任务或工作区。请勿把个人档案、凭证和课堂内容添加到本包。
- 完整版的独立私库只在核实所有者、私有属性与内容范围后使用。登记后可用 `backup-mode` 提交 repo 和 enabled。开启时收工和下次学习会按需处理待办，离线先保留，结束退出。用 `backup-status` 检查最近恢复凭据。默认只备份三表和已核全栈作答，可能包含个人信息，远端载荷没有额外加密。
