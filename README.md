# Learning Coach

Learning Coach 在本地安排多门课程、记录原答、规划复测，并通过已授权的宿主接入原生课堂。可以单独安装轻量版，也可以使用带练习室和私有备份的 macOS 完整版。当前为候选版，验证范围见[验收清单](docs/acceptance.md)。安装不会自动改动已有技能目录、注册系统服务或向聊天发送消息。

## 运行

Python 3.11 或以上，macOS。轻量安装只需本仓库和 Python。完整构建还需 Node、npm、Swift 和 WebKit。以下示例使用新的临时目录。

```sh
home=$(mktemp -d)
python3 -m coach install --home "$home" <<<'{"mode":"lite"}'
(cd room && npm ci --ignore-scripts && sh build.sh)
python3 -m coach install --home "$home" <<<'{"mode":"full"}'
python3 -m coach create --home "$home" <<<'{"request":"创建英语教练，目标阅读提升，每天25分钟，截止2027-03-01"}'
printf '{"name":"%s-lite"}\n' "$(cat VERSION)" | python3 -m coach rollback --home "$home"
```

current 指向当前版本。两种安装均有 skills/coach-core 总入口和两套独立领域技能，轻量版支持本地建课、计划、答题核对和记录。画像、台账和数据库放在版本目录外。安装只切换指定 home 的版本指针。现有安装和绑定需要在迁移验收后单独接入。

进入安装后的 `current` 目录，使用 `python3 -m coach --help` 确认本版功能。可查阅[安装与恢复](docs/backups.md)、[新增课程与逐题记录](docs/coach-extension.md)、[独立验收](docs/assessment.md)及[原生课堂](docs/native-host.md)。

## 数据与通信

- 所有命令使用标准输入中的单个 JSON 对象。运行 python3 -m coach --help 查看命令。操作示例见 [核心测试](tests/test_core.py) 和 [课堂测试](tests/test_workflow.py)。
- create 解析建课请求并输出模板，plan 输入 courses、today、minutes，可附 energy、direct、rest。疲劳、休息日和学习截止由宿主按私人配置换算。总教练的调度理由供用户覆盖。自定义策略可通过 overrides 传入 lesson、review、dimensions。扩展脚本由本机受信任的领域调用者执行。
- 教学先用 bind 输入 subject、page、marker。page 为原生回读页。prepare 只作预览。start 持久保存路由、任务和 prompt。全栈教学需要写回时传 workspace、ledger 及真实 items。用 status 按 segment_id 查看。通过已授权宿主发送，领取后尚未核实送达时保留 dispatching。
- sync 输入 segment_id、pages 和 close，按新到旧提供原生页，直到任务开头或最近一次同步的首轮。结束与暂停才传 close=true。核验完成后用 import-lesson 提供 segment_id、today、due，原冷测分保留。暂停后用 resume 传入旧分段和剩余分钟。detach 使旧路由全部失效。独立验收回执仅供核查。v1 任务继续使用 packages/bridge/bridge.py。
- 练习室打开 room/dist/CoachRoom.app，首题为 myPromiseAll。自测在无原生桥的 Worker 中运行，仅用于本人自查。pending 读取本机请求，ack 传 id 和 evidence 核销。练习代码不会自动上网。收到请求后由宿主决定何时核验和交接。
- remember 和 recall 管理证据及其作用域。change 记录改进提案、回滚路径、备份、试验和效果。明确规则变更的批准依据必须由宿主向用户核实。friday 只在实际收工并提供报告后按日期去重。
- snapshot 与 restore 处理旧工作区清单。bundle 与 recover 包含新版数据库、课堂、历史和可选 practice 路径。恢复目标必须全新。recover 禁用旧绑定。学习原件及其他源代码应独立保管。恢复时本地记录包含隐私。
- queue-backup 仅接受已审定的文件摘要 approved 和快照路径 snapshot。retry-backup 要求已认证 gh 和个人私库 repo。启用 backup-mode 后，收工和下次进入学习时可处理待办。backup-status 只查看本机状态。worker-config 只生成可选的 launchd 配置。完整本机快照不可上传。备份载荷为编码过的明文，不含额外加密。外部服务须按使用环境另行验收。

## 核验

```sh
sh scripts/verify.sh
```

脚本仅使用本机已有依赖和模拟数据。隐藏窗口测试使用独立临时目录。公开发布前仍需检查差异、文件来源、授权、打包内容和远端目标。

## 生成离线包

先安装 room 的锁定依赖，在干净的开发副本执行 `sh scripts/release.sh`。脚本先做隐私、索引、桌面签名和各套测试，再在 dist 下生成只含通用提交的源码包、轻量版、对应 CPU 架构的 macOS 完整版、单文件安装脚本和版本校验清单。默认在本机生成。安装步骤见[离线说明](docs/runtime.md)。

安装包使用逐文件清单。完整版核对原生程序签名、应用标识和题库一致性。请从独立可信渠道确认压缩包和安装脚本摘要。同一下载目录内的清单可检查复制错误，不能证明发布者身份。未来升级先做本地备份与试恢复，切回旧代码时保留学习数据。

需要推送通用源码时，发布环境提供已核实的 COACH_PUBLIC_URL 和 COACH_PUBLIC_ID。使用已登录的 gh 核对账号、仓库编号、可见性与权限。首次、主版本或其他重大变更须先通知本人，记录 COACH_RELEASE_NOTICE 为已告知的版本号，其他重大变更同时传 --major。仅在满足发布条件时使用 `sh scripts/release.sh --publish`。推送只包含独立公共历史的 main 和对应标签，不推开发分支。目标历史不兼容时停止。发送异常先检查远端，重试会读取引用再次核对。离线包留在 dist，源码推送不包含本机生成的二进制文件。

## 许可

本项目沿用全栈技能的 [MIT 许可证](LICENSE)。桌面安装包附带 Vue 的许可证。学习者的自有教材和个人记录由学习者管理。
