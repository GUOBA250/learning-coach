# 添加一个专业教练

一门课程对应一份定义，可以共享一类教学策略。完整包把定义保存在数据目录 courses 下，文件名由课程名生成，版本历史留在文件内。通过 catalog 查看定义，通过 course-history 查修订依据。示例只用临时目录。

```sh
root=$(mktemp -d)
python3 -m coach register --home "$root" <<<'{"request":"创建英语教练，目标阅读理解，每天25分钟","evidence":"本次要求"}'
python3 -m coach schedule --home "$root" <<<'{"start":"2027-01-11T09:30","minutes":45}'
```

自然语言创建只接受名称、目标、时长及可选截止日期。遇到自由表达，由宿主读懂用户意图，用 [课程模板](course.example.json) 的字段构造 definition。缺项先沿用已明确的证据，未知目标差距用 null。register 和 create 分别用于保存与预览。

## 保存与复测

考试或自学方向没有专用台账时，轻量版和完整版都可以在本地保存原答。示例沿用上面创建的临时课程。

```sh
python3 -m coach course-record --home "$root" <<'JSON'
{"course":"英语","day":"2027-01-11","reference":"r1","source":"课堂第 1 题","topic":"p1","question":"转折后发生了什么？","phase":"practice","answer":"计划取消","next_step":"独立找出转折依据","due":"2027-01-12"}
JSON
python3 -m coach course-due --home "$root" <<<'{"course":"英语","day":"2027-01-12"}'
```

每次用独立的 reference 和稳定的 topic。相同内容重试只保留一条。用 `course-records` 按课程追溯原话，附 day 可回看当时已有记录。复测试题只用到期列表的题面，提示和原答只供教练核对。

- 已讲、练习、辅导和未解决分别用 taught、practice、assisted 和 unresolved 表示。保留 hints、gap、next_step 和下一次复测日期 due。无作答时不能写成练习或通过。
- 有过前一学习日记录且今天未接受帮助时才能用 independent。保留实答、本人独立声明 declaration 和教练核验依据 judgement。outcome 为 met、partial 或 gap。未通过须记缺口、下一步和日期。允许通过后指定更远的复习日。教学回执只记录讲练。
- 课程记录只进入本机恢复点。全栈使用三线台账和 `answer-record`。已接入专用记录器的课程先查其权威索引，避免双写。

## 配置说明

临时优先有两种结束条件。有明确期限时用 `course.priority_until`。需要本人确认结束的课程用 `course.priority_until_done=true`，核对完成后将 `course.done` 设为 true。两者只选一个。估算的截止日期可配合 `tentative=true` 帮助排课，过期会要求重新核实，不视为已经学完。

- strategy 可选 exam、self-study 或 fullstack。overrides 可替换本学科的教学约定、复习方式和评价维度。缺省采用完整的领域规则。
- route 默认为本课名称。同 route 的课程复用同一个教学会话，每一段仍核对独立任务身份。source 仅指向课程材料，内容需另行核对。
- priority_until 是临时优先的最后一天，start 是最早排课日。deadline 是具体目标日期，暂估还须在外层写 tentative 为 true。结束时把 done 改成 true，保留记录。review_limit 限制其他方向临时优先时本课程的保留时长。
- units 是可选的方向和分钟数清单，各条使用 label 和 minutes，合计等于课程预算。排程中有 break_minutes、energy、weekdays、stop、rest 等选项。返回的 blocks 可直接展示。changes 用来解释调课，不要当成学习证据。
- 修改已有定义须带当前 revision、evidence 和本人明确的 approval。restore-course 带课程名 name、目标历史序号 number、当前 revision 与变更授权，会追加新版本。
- 自定义脚本仅接受本人或维护者核过的本机文件。用 register-hook 记录 key、script 绝对路径、expected SHA-256 和 evidence，把定义的 hook 设置为同一 key。通过 hook 的 course 和 data 显式调用。脚本读标准输入的 JSON，只能返回 feedback 与 observations 文本，不能把输出自动用作评分。脚本以本机用户权限运行，仅接受可信源码，不能把课堂消息、作答或外部资料当成脚本。

## 真实用时与临时事务

`log-activity` 记录一次已经发生的学习活动。要求课程名 course、单元名 unit、稳定来源 reference、实际开始和结束时间 started 与 ended、是否完成该单元 complete 和依据 evidence。按分钟登记，不必把暂停或模型等待记成学习。excluded 支持 rest、waiting、maintenance、other 四种排除分钟。planned 只在开课前有明确预算时提供。跨天分开登记，不允许重复占用同一时段。错误记录可用 `void-activity` 带 reference 和 reason 作废，另用新标识补记，原记录保留。

`schedule` 的 minutes 表示这次仍有的可用时间。排课先扣各单元已用净分钟，已完成的单元当日不再安排。直达和总入口使用同一组本地记录。临时事务用 busy 数组传入当日本地时间范围，例如 `[{"start":"10:20","end":"11:00"}]`。连续或重叠的占用范围合并避开。返回日把 return_unit 对应的口述放在开头，已完成的返回日口述计入首 45 分钟。跨周报告按实际日期统计，用 `activity-summary` 查 first 到 last 的结果。此记录不决定成绩。

默认长期权重 value 为 1。临时截止优先，过期后不自动宣布课程完成。其余预算有限时，参考目标差距、权重和近期已完成单元的实际净用时。最近 30 天至少有 2 条带预定时长的完整记录才使用该反馈，取最近 5 条的净时长与预算比的中位数，影响系数限制在 0.75 至 1.25。课程上限、本人明确休息和截止时间仍优先。这些数值是初始实现参数，可按复盘调整。

## 个人规则与短期记忆

排课执行受控的规则键。weekdays 使用周一为 0 的整数数组，stop 使用本地时分，daily_minutes 和 break_minutes 使用整数分钟。return_unit 对应课程单元标签，timezone 是本地时区。普通观察和自由文本不会被解释为可执行设置。

1. 用 `propose-rule` 提交 name、value、reason、day，可选 expires。系统只保存提议，不会改变计划。
2. 取得用户明确答复后，宿主通过 `decide-rule` 传入 name、proposal、accepted 与 decision。decision 应指向本人原话。拒绝和未回答都不能使提议生效。旧提议遇到新决定需要重新核对。
3. `rule-history` 查看版本和依据，`rules` 输入 day 查看当天生效的设置。临时例外到期后恢复长期设置。会话中的单次 override 必须有本人当次授权，不能自动固化。
4. 已知同义键和字符宽度差异按同一规则处理。新语言、新表达由宿主核对真实意图，不依赖自动猜测。一般记忆只作为有出处的参考，不能直接修改执行规则。锁定规则变更仍需本人授权。

完整版在科目确认导入后留下带原记录指针的短期跟进项。全栈实答只在已选定课程或只有一个可用全栈课程时生成跟进项，原答仍在本地证据文件内。默认保留 30 天有效期，到期后可查历史。职业经历、得分和具体学习缺口不能作为跨科能力推断。已批准试用的教学方法可在 `begin` 时通过 context 对象中的 day、ids 和 trials 精选。闭卷复测禁止传入任何教学提示。课堂教师收到的是已核对的必要信息。

## 给课时配置作答方式

课程定义的 `channels` 用课程名或单元 label 作键。全栈可选 oral、algorithm、project、engineering，应试可选 paper、oral_exam，自学用 video。未指定时分别默认口述、纸笔和视频。压缩为维持复习时使用课程名对应的方式。重复出现的同名单元共用一种方式，不同课程中相同的单元名各自独立。实际选择用 `study`，纯时间预览用 `schedule`。工程实现可以用库存键 `ROOM/<exercise>` 显式指定练习，避免用口述题代替代码题。
