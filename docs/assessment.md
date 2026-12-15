# 从实际作答到收口

只有管理端才能按明确证据提交正式验收。以下命令读标准输入 JSON。workspace 始终指向正在使用的学习工作区，测试用全新的临时目录。新用户可先用 init 指定空白目录的 path。旧用户只需先 audit 传 workspace 和 today，检查三表、最近快照、到期项和算法循环。

## 记录证据

1. 查重并核对概念、题源和覆盖范围。首次登记使用 introduce，传 workspace、day、ledger、ident、title 和 source。此操作仅建未学行。未正式作答不得写分。
2. 用 answer-preview 传入 workspace 和 event，核对转换前后的行及下次复测日期。原答中的换行和竖线完整保存在本机证据文件。CLI 不从教师回执自动判定独立通过。
3. 用 answer-record 传入相同的 workspace、event 和预览结果的 row_hash 作为 expected。reference 必须是稳定且唯一的作答标识。相同请求可重试，复用同一标识提交不同内容会被拒绝。数据目录 .learning-coach-evidence 是本机证据的一部分，复制单个 Markdown 不能替代本机备份。
4. review-list 列待补讲项。review 传 workspace、ledger、subject、minutes、goal，可按顺序传 references 子集。空清单返回 no_gaps，不产生任务。合并旧版手工记录另核。按 [课堂接入](native-host.md) 核对实际回执并导入。只有已讲题销项，未讲或仍卡住的保留。原冷测分不随补讲改动。
5. close-block 传 workspace、day、reference、summary、next_action。先验三表、再追加当日断点。只要存在尚未完成的记录写入，收口就会被拒绝并保留现场。

## event 示例

```json
{
  "reference": "example-turn-1",
  "day": "2027-01-11",
  "ledger": "面试问答-八股.md",
  "id": "EXAMPLE",
  "phase": "independent",
  "question": "请解释题目中的现象。",
  "answer": "只知道结果，解释不出来。",
  "source": "当前会话中的本人原话",
  "judgement": "没有解释题面要求的核心因果",
  "gap": "结果与原因之间的联系",
  "score": 0
}
```

phase 使用 independent、first_practice、assisted 或 partial。局部回答另附 scope，不更新整题冷测成绩。提示用 hints 记录。疲劳、题目无效或展示时不要提交正式分数。interval 表示已有证据的间隔档位，未知时留空。正式口述低分须提供 gap。代码实现类评分除正式完整代码还要 full_code、tested、test_evidence 和 declaration。算法不提供 score，分项记录 correct、full_code、closed_book、tested、saw_solution、corrected、first；实际测试和闭卷声明另留证据。复杂度口述保留在事件里，未解决用 complexity_status 为 unresolved，单独安排补讲。

## 课堂调整与效果观察

课程定义的 `support` 可覆盖三个试用值。默认临近下课留 2 分钟，连续 2 次提示仍依赖帮助就缩小步骤并撤提示，连续 2 次补充仍无进展就保留具体缺口。字段依次是 `reserve_minutes`、`hint_rounds`、`stalled_rounds`。疲劳或明确休息优先停止。以上数值用于初次运行，后续结合学科和已核实成效调整，不能覆盖本人已锁定的规则。

有新一轮原生回读后，宿主可用 `observe` 指定 `segment_id`、学员 `turn_id`、题目 `item`、已知剩余分钟 `remaining` 和本轮 `outcome`。后者可为 gap、improved、unchanged、resolved，仍有缺口时填写 `gap`，按实际记录 `assisted` 与 `fatigued`。同一轮同一题重复记入只保留一次。该观察用于建议下一教学动作，闭卷环节只记缺口。它没有权限改分、发消息或替学员宣布收课。

集中补讲时，如果同一题在独立通过前已两次留下相同的具体缺口，教练会把变换例子、补前置、撤提示和回原题写进本次任务，并保留原答摘要指针。试用范围限于本课，取消后待讲项仍保留。运行 `improvements` 并传入 `workspace`、`day` 可检查调整前证据、实际授课导入、后续复测、课堂停滞和备份异常。导入教学后，当天重答只能作为练习。隔日有独立证据才记录后续表现，不能用一次通过推断某一讲法必然有效。

## 查看各项能力

完整版用 `measure` 登记一次已核实的观察。指定 `course`，用 `source` 指向已写账的 `{"reference":"…"}` 并提供 `workspace`，或指向已导入课次的 `{"segment_id":"…","item":"…"}`。只填实际观察到的项目，如 `"dimensions":{"理解":{"outcome":"partial","reason":"能说明请求顺序，遗漏失败分支"}}`。可取 met、partial 或 gap。未观察的项目保持待测。每份证据一次登记全部已核维度，重复执行不得改写历史。

`dimensions` 以 course、day 查询，截至当天按记录顺序分别给出每项最近一次独立表现和练习表现。可限定 ledger 和 topic。含本地台账的观察需传 workspace。输出含日期、题号、理由和原证据入口。课堂原话须与已缓存的学生消息一致，始终放入练习栏。实现达标需要完整代码和复验依据，保持达标还要有独立证据。此操作不改变台账评分。

## 从练习室到台账

1. 在 `pending` 核实提交的原文、题目和版本，回读后才用 `ack` 标记送达。求助保留原尝试，不能按提交记分。
2. 使用 `practice-review`，提供提交 ident、课程 course、workspace、ledger、题号 item、day、phase、judgement、score、gap、declaration、full_code 和 test_evidence。对应行需匹配题名、工程题 ID 或库存键 `ROOM/<练习标识>`。口述题与实现题分行。满分需要独立复核用例结果。自行运行样例不会触发写账。
3. 复核预览后将 event 原样连同 workspace 和 expected（预览的 row_hash）交给 `answer-record`。系统重新读取提交原件，并检查版本、求助和首答。核对台账后再用 `ack` 标记 assessed，引用写账依据。未读、版本变化、错题号和辅助后冒充首答均应中止。
