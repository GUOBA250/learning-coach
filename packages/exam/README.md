<div align="center">
  <h1>exam-study-coach</h1>
  <p><a href="README_EN.md">English</a></p>
  <p><em>你的通用备考教练，帮你定计划、看考纲、从零学、练题、模拟和回做错题。</em></p>
  <p>
    <img alt="Type: Agent Skill" src="https://img.shields.io/badge/Type-Agent%20Skill-7c3aed">
    <a href="#codex"><img alt="Codex 安装" src="https://img.shields.io/badge/Codex-Install-0A66C2"></a>
    <a href="#trae"><img alt="TRAE 安装" src="https://img.shields.io/badge/TRAE-Install-111827"></a>
    <a href="#workbuddy"><img alt="WorkBuddy 安装" src="https://img.shields.io/badge/WorkBuddy-Install-00A4FF"></a>
    <a href="#windows-powershell"><img alt="Windows 安装" src="https://img.shields.io/badge/Windows-PowerShell-0078D4"></a>
  </p>
</div>

一个装在 Codex、TRAE 或 WorkBuddy 里的备考 Skill。大学期末、升学考试、语言考试和职业资格考试都能用。告诉它你要考什么、手上有什么资料、每天真正能学多久，它会把备考拆成可以动手做的小节。

## 七种模式

装好后，在客户端选中 `exam-study-coach`，再直接说你想做什么。

| 模式 | 这样说 | 它做什么 |
| --- | --- | --- |
| 📅 定计划 | `三周后考两门，工作日每天只剩 45 分钟` | 把考试先后、已有安排和可用时间放在一起，给出每阶段先做什么。只想聊方案时，先讨论取舍 |
| 🗂️ 核对考纲 | `这是考试通知和老师发的样卷，哪些内容先练？` | 用通知定范围、用样卷看题型和难度，列出能确认的内容和待核实的部分 |
| 📚 从零学 | `我没资料，先带我学一个入门小节` | 找一个临时入口，讲完例题，再给一道同类练习。等拿到正式材料后校准范围 |
| 🎬 用视频链接学 | `我想跳过这个视频，你从零讲给我` | 读取可访问的字幕、讲稿或讲义。只有标题时，说明实际读到了什么，再找可靠资料补讲 |
| ✍️ 练一道题 | `给我一道同类题，等我答完再讲` | 写清影响答案的前提，按你交出的步骤检查。卡在局部就补那一步 |
| 🎯 模拟考试 | `按这份样题做一次 15 分钟的口试模拟` | 按已确认的形式、题型和限时练习，答后对照评分标准或给出练习反馈 |
| 🔁 回做错题 | `接着上次，先让我闭卷回做那道题` | 读已有的错题或断点，先做一题，再根据独立作答决定补旧题还是推进新内容 |

## 30 秒上手

用浏览器[下载仓库 ZIP](https://github.com/GUOBA250/exam-study-coach/archive/refs/heads/main.zip)并解压，找到 `skill/exam-study-coach/`。这个目录就是要安装的 Skill。习惯用 Git 的话，可以这样下载。

```bash
git clone https://github.com/GUOBA250/exam-study-coach.git
cd exam-study-coach
```

按下面的产品说明安装，然后开个新对话。Codex 输入 `$` 选 Skill，TRAE 输入 `/` 选 Skill，WorkBuddy 可以直接说「用 `exam-study-coach` 帮我备考」。

```text
我两周后考两门，平时每天只能抽 45 分钟。先帮我看怎么分时间，我今天只聊方案。
这是光学这一节的视频链接。请从零讲，带我做一道例题，再给我一道变式。
根据这份样题做 15 分钟模拟。先只发题，答完再讲。
```

## 安装到不同产品

| 产品 | Windows | macOS / Linux |
| --- | --- | --- |
| [Codex](#codex) | `%USERPROFILE%\.agents\skills\` | `~/.agents/skills/` |
| [TRAE 国内版](#trae) | 界面导入，或 `%USERPROFILE%\.trae-cn\skills\` | 界面导入，或 `~/.trae-cn/skills/` |
| [WorkBuddy](#workbuddy) | 在客户端上传 Skill 文件夹或其 ZIP | macOS 客户端使用同样的导入方式 |

表格里的路径是父目录。复制时保留整个 `exam-study-coach` 文件夹，让 `SKILL.md` 直接位于它里面。

### 个人画像（可选）

新人可以直接选 `exam-study-coach`。教练会一轮问一件事，先了解考试、日期、科目和可用时间。按需要再了解基础、已有资料或目标分数。你可以说不知道或跳过，也可以直接说「先带我试学一题」。

一般备考会在建档后直接给一份排到考试的计划，列出每周重点、验收目标和首周每天做什么。每天收尾或下次回来时，说一下实际做了哪些、哪一步还卡，教练就会调整接下来几天。比如今天的条件概率还需要看答案，明天就先留一道独立复测，再决定开多少新内容。

想跨聊天继续，可以让教练保存画像，例如「保存为 `小林`」，下次说「用 `小林` 的画像，接着备考」。也可以用[画像模板](skill/exam-study-coach/profiles/example.md)自己填写，按名称或完整路径指定，或在工作区规则里绑定路径。客户端不能保存文件时，可以把画像摘要复制到下一次聊天。升级前保留自己的画像文件，课程进度写在各科笔记里。

### Codex

macOS 或 Linux 在下载后的仓库根目录运行下面两行。Windows 可以按上表复制文件夹，也可以用 [PowerShell 命令](#windows-powershell)。如果只想让一个项目使用，就复制到该项目的 `.agents/skills/`。

```bash
mkdir -p "$HOME/.agents/skills"
cp -R skill/exam-study-coach "$HOME/.agents/skills/"
```

回到对话，输入 `$` 后选 `exam-study-coach`。列表没刷新时可以重启 Codex。 [Codex Skill 文档](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills)

### TRAE

1. 在 TRAE IDE 打开 **设置 → 技能与命令**，在技能区点 **创建**，选择全局或项目技能。
2. 上传 `skill/exam-study-coach/SKILL.md`。确认名称是 `exam-study-coach` 后保存。
3. 在对话框输入 `/`，从技能菜单选择 `exam-study-coach`。

国内版也可以按上表复制到全局目录。只给一个项目使用时，可以放在该项目的 `.trae/skills/`，然后在 TRAE 打开这个项目。国际版请从 `Settings → Rule & Skills → Skills → Create` 导入同一个文件。 [TRAE 国内版文档](https://docs.trae.cn/ide_skills) · [TRAE 国际版导入说明](https://www.trae.ai/blog/trae_tutorial_0115)

### WorkBuddy

1. 解压 GitHub 下载的源码包，取出里面的 `skill/exam-study-coach/` 文件夹。
2. 在 WorkBuddy 左侧打开 **专家·技能·连接器 → 技能**，点击 **添加技能 → 上传技能**。
3. 把 `exam-study-coach` 文件夹拖进上传区域，或将这个文件夹单独压缩成 ZIP 后上传。导入成功后，在 **已安装** 里确认它已启用。
4. 开一个新任务，说「用 `exam-study-coach` 帮我按考纲计划复习」。 [WorkBuddy 技能文档](https://www.codebuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Skills-Market)

### Windows PowerShell

进入解压或克隆后的仓库根目录，选一个目标目录，然后复制。

```powershell
# Codex。装 TRAE 国内版时，改用下一行注释中的路径。
$skillsDir = Join-Path $env:USERPROFILE '.agents\skills'
# $skillsDir = Join-Path $env:USERPROFILE '.trae-cn\skills'

New-Item -ItemType Directory -Force -Path $skillsDir | Out-Null
Copy-Item -LiteralPath '.\skill\exam-study-coach' -Destination $skillsDir -Recurse -Force
```

WorkBuddy 可以直接拖入文件夹。如果用 ZIP，从仓库根目录运行下面这行，再上传生成的 `exam-study-coach.zip`。

```powershell
Compress-Archive -LiteralPath '.\skill\exam-study-coach' -DestinationPath '.\exam-study-coach.zip' -Force
```

## 设计原则

- **开工先做一步。** 想学却卡在开头时，先给一个五分钟以内能动手的动作。答完马上对账，停下时留好下一次的第一步。
- **先弄清考什么。** 当期考纲和通知定范围，真题和样题看题型，教材和公开课负责讲清知识。缺资料时可以先试学，并标明范围待确认。
- **先做一题完整的。** 从题目在问什么讲到完整解法，再留一道变式给你。计算题看列式和单位，论述题看观点和论据，口试和实操看任务完成情况。
- **先补最影响结果的一步。** 算错了就查从哪里数错、列错或算错。能判的按参考解给反馈，有正式评分细则时对照得分点。
- **首答、补救、回做分开。** 做题时需要哪种提示就照实记录。收尾只留最值得回做的一题或一步，下一轮从它接上。
- **计划用同一个时间预算。** 工作、上课和其他考试占用的时间一起算。接近截止就做能收尾的题，剩下的记成断点。
- **冲刺看证据。** 时间宽松时补前置并安排回做，时间紧时优先练范围明确、现在能拿到分的题。

## 典型一天

假设今天下班后有 45 分钟，已经学过一小节，手上有老师发的样题。

1. **5 分钟回做。** 合上笔记，用一道短题检查上次的卡点。
2. **20 分钟学新小节。** 选和这次考试相关的一道典型题，看完完整示范。
3. **15 分钟独立练。** 换一个条件自己作答。做完根据题解找最早出现的错处。
4. **5 分钟收尾。** 留下这次独立做到哪、下一次先回做哪一步。离考试很近时，可以把新学时段换成一组同题型练习。

## 目录结构

```text
exam-study-coach/
├── README.md                         # 中文介绍与安装
├── README_EN.md                      # 英文介绍与安装
└── skill/exam-study-coach/
    ├── SKILL.md                      # 备考、练题、反馈和续接规则
    ├── agents/openai.yaml             # Codex 菜单名称和示例指令
    └── profiles/example.md           # 可选的个人画像模板
```

安装和迁移时用 `skill/exam-study-coach/` 即可。实际规则见 [SKILL.md](skill/exam-study-coach/SKILL.md)。

## 常见问题

**Windows 没装 Git 和 Node.js，能用吗？** 可以。下载源码 ZIP 后解压，按相应客户端的界面导入或手动复制。Skill 的规则直接写在 Markdown 里。

**装完为什么找不到？** 目录安装时检查 `exam-study-coach/SKILL.md` 有没有多套一层文件夹。界面导入时确认 Skill 已启用，再开新对话。TRAE 项目技能还要打开对应工作区。

**零基础、手头没资料，怎么开始？** 先告诉它考试名称或一个可能会学的章节。它可以用可核实的公开资料讲一题，等你拿到当期考纲或题目再调整。

**只发视频链接，AI 能讲吗？** 能读取字幕或讲义时就基于实际内容讲。只能读到标题时，它会说明改用哪些资料。要核对某段推导或一张图，可以补一张截图。

**能像老师一样给分吗？** 有答案和评分标准时，可以逐项核对。只有参考解时，它会给练习反馈，估分也会说明依据。

**下次怎么接？** 支持读写文件时，沿用你的学习笔记记录作答、错处和下次回做题。只用聊天时，可以把最后的断点摘要带到下次。

## 维护约定

备考规则以 [SKILL.md](skill/exam-study-coach/SKILL.md) 为准。修改功能或安装方式时，同步两版 README 和受影响的示例。升级已复制的版本时，重新复制或导入最新的 Skill 文件夹即可。

技术面试、算法默写和项目口述见 [learning-coach-skill](https://github.com/GUOBA250/learning-coach-skill)。
