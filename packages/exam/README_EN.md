<div align="center">
  <h1>exam-study-coach</h1>
  <p><a href="README.md">中文</a></p>
  <p><em>Plan your prep, learn a topic from scratch, practice under exam conditions, and revisit mistakes.</em></p>
  <p>
    <img alt="Type: Agent Skill" src="https://img.shields.io/badge/Type-Agent%20Skill-7c3aed">
    <a href="#codex"><img alt="Install in Codex" src="https://img.shields.io/badge/Codex-Install-0A66C2"></a>
    <a href="#trae"><img alt="Install in TRAE" src="https://img.shields.io/badge/TRAE-Install-111827"></a>
    <a href="#workbuddy"><img alt="Install in WorkBuddy" src="https://img.shields.io/badge/WorkBuddy-Install-00A4FF"></a>
    <a href="#windows-powershell"><img alt="Install on Windows" src="https://img.shields.io/badge/Windows-PowerShell-0078D4"></a>
  </p>
</div>

An exam-prep Agent Skill for Codex, TRAE, and Tencent WorkBuddy. Use it for school finals, entrance exams, language tests, or professional qualifications. Tell it what you are taking, what materials you have, and how much time you can study. It turns that into a manageable next step.

## Seven modes

Select `exam-study-coach` in your client and say what you want to do.

| Mode | Try saying | What it does |
| --- | --- | --- |
| 📅 Plan | `I have two exams in three weeks and 45 minutes per weekday.` | Schedules around the exam dates, existing commitments, and time available. It can discuss options before you start |
| 🗂️ Check the scope | `Here are the exam notice and sample paper. What should I practice first?` | Uses the notice for scope and the sample paper for format and difficulty. Flags what still needs confirmation |
| 📚 Learn from scratch | `I have no study materials. Can we try one introductory topic?` | Picks a provisional starting point, works through an example, and gives you a matching practice problem |
| 🎬 Learn from a video link | `I'd like to skip watching this video. Teach me the topic with an example.` | Uses accessible captions, transcripts, or handouts. If only the title is available, it tells you what it could read and uses a reliable source to explain the topic |
| ✍️ Practice a problem | `Give me a similar problem. Please wait for my answer before explaining.` | States the assumptions, checks the reasoning you submit, and revisits the step that caused the error |
| 🎯 Take a mock exam | `Run a 15-minute speaking mock using this sample.` | Follows the confirmed format and time limit, then gives feedback against the available rubric |
| 🔁 Redo a missed problem | `Pick up where we stopped. Let me retry that problem without notes.` | Starts from an existing mistake or checkpoint and uses your independent attempt to choose the next step |

## Quick start

[Download the repository ZIP](https://github.com/GUOBA250/exam-study-coach/archive/refs/heads/main.zip), extract it, and find `skill/exam-study-coach/`. That folder is the installable skill. If you already use Git, clone the repo instead.

```bash
git clone https://github.com/GUOBA250/exam-study-coach.git
cd exam-study-coach
```

Follow the instructions for your client below, then open a new conversation. In Codex, type `$` to select the skill. In TRAE, type `/`. In WorkBuddy, ask to use `exam-study-coach` by name.

```text
I have two exams in two weeks and 45 minutes per day. Help me divide my time. Today I only want to discuss the plan.
Here's a video on optics. Start from the basics, walk me through an example, then give me a similar problem to try.
Use this sample paper for a 15-minute mock. Give me the questions first and wait for my answers.
```

## Installation by client

| Client | Windows | macOS / Linux |
| --- | --- | --- |
| [Codex](#codex) | `%USERPROFILE%\.agents\skills\` | `~/.agents/skills/` |
| [TRAE China edition](#trae) | Import in the IDE, or use `%USERPROFILE%\.trae-cn\skills\` | Import in the IDE, or use `~/.trae-cn/skills/` |
| [WorkBuddy](#workbuddy) | Upload the skill folder or a ZIP of that folder | Use the same import flow in the macOS client |

For directory installation, copy the entire `exam-study-coach` folder into the listed parent directory. `SKILL.md` should be directly inside `exam-study-coach`.

### Optional personal profile

First-time users can select `exam-study-coach` and let it guide them. It asks one question per turn about the exam, date, subjects, and available study time. It asks about your starting point, materials, or target score when those details affect the plan. You can skip a question or ask to start with a trial problem.

For general exam prep, the coach gives you a plan through exam day after setup, with weekly priorities, checkpoints, and daily tasks for the first week. At the end of a session or when you return, tell it what you finished and where you got stuck. It updates the next few days. For example, if you still needed help with conditional probability today, it schedules an independent retry before adding more new material tomorrow.

To reuse a profile across chats, ask the coach to save it under a name. You can also fill in the [profile template](skill/exam-study-coach/profiles/example.md) yourself, select it by name or full path, or bind the path in your workspace instructions. If your client cannot save files, copy the profile summary into your next chat. Keep your profile when upgrading and record progress in the relevant course notes.

### Codex

On macOS or Linux, run the following from the downloaded repository's root. On Windows, copy the folder to the location above or use [PowerShell](#windows-powershell). For project-only use, copy it into that project's `.agents/skills/` instead.

```bash
mkdir -p "$HOME/.agents/skills"
cp -R skill/exam-study-coach "$HOME/.agents/skills/"
```

Type `$` in the conversation and select `exam-study-coach`. Restart Codex if the list does not refresh. [Codex skill documentation](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills)

### TRAE

1. In the Chinese IDE, open **Settings → Skills & Commands** (`技能与命令`). In the skills section, choose **Create** and select global or project scope.
2. Upload `skill/exam-study-coach/SKILL.md`, check the skill name, and save.
3. Type `/` in the conversation and select `exam-study-coach`.

In the China edition, you can also copy the folder to the global directory listed above. For project-only use, copy it to `.trae/skills/` in that project and open the project in TRAE. In the international edition, use **Settings → Rule & Skills → Skills → Create** to import the same file. [TRAE China edition docs](https://docs.trae.cn/ide_skills) · [TRAE international import guide](https://www.trae.ai/blog/trae_tutorial_0115)

### WorkBuddy

1. Extract the GitHub download and locate `skill/exam-study-coach/`.
2. From the WorkBuddy sidebar, open the **Experts, Skills & Connectors** area (`专家·技能·连接器`), then the **Skills** tab. Choose **Add skill → Upload skill** (`添加技能 → 上传技能`).
3. Drag in the `exam-study-coach` folder, or compress that folder on its own and upload the ZIP. Confirm the skill is enabled in the installed list.
4. Open a new task and ask WorkBuddy to use `exam-study-coach` to plan your revision from the syllabus. [WorkBuddy skill documentation](https://www.codebuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Skills-Market)

### Windows PowerShell

From the extracted or cloned repository's root, choose one destination and copy the skill.

```powershell
# Codex. For the TRAE China edition, use the next path instead.
$skillsDir = Join-Path $env:USERPROFILE '.agents\skills'
# $skillsDir = Join-Path $env:USERPROFILE '.trae-cn\skills'

New-Item -ItemType Directory -Force -Path $skillsDir | Out-Null
Copy-Item -LiteralPath '.\skill\exam-study-coach' -Destination $skillsDir -Recurse -Force
```

WorkBuddy can import the folder directly. If you prefer a ZIP, run this from the repository root, then upload the resulting `exam-study-coach.zip`.

```powershell
Compress-Archive -LiteralPath '.\skill\exam-study-coach' -DestinationPath '.\exam-study-coach.zip' -Force
```

## Design principles

- **Start with one small action.** If getting started feels hard, begin with a task you can tackle in five minutes or less. Get feedback after each attempt and save a concrete first step for next time.
- **Ground the scope in evidence.** Current syllabi and notices establish the scope. Past papers and samples show question style. Textbooks and open courses help explain the topic. With limited materials, start with a provisional lesson.
- **Finish one example, then try one independently.** For calculations, check the setup and units. For essays, check the claim and evidence. For oral and practical exams, check whether the response meets the task.
- **Fix the first step that affected the result.** Identify where the reasoning, setup, or calculation diverged. Use official marking guidance when available.
- **Keep practice outcomes distinct.** Record the first attempt, the assisted retry, and the later independent attempt. Save one question worth redoing next time.
- **Use one time budget.** Account for work, classes, and other exams before scheduling a study block. Near a hard stop, choose work you can finish and save a checkpoint for the rest.
- **Prioritize from exam evidence.** With time to spare, build prerequisites and revisit them. Close to the exam, spend your time on confirmed topics and questions you can improve on.

## A typical study session

Say you have 45 minutes after work, have already studied one topic, and have a sample question from the instructor.

1. **5 minutes to review.** Close your notes and retry the step that caused trouble last time.
2. **20 minutes on a new topic.** Work through a representative question from start to finish.
3. **15 minutes of independent practice.** Change one condition and solve the problem yourself. Compare your working with the reference solution.
4. **5 minutes to wrap up.** Note what you could do independently and what you will retry next time. Close to the exam, you can use the new-topic block for more practice in the same format.

## Repository layout

```text
exam-study-coach/
├── README.md                         # Chinese guide
├── README_EN.md                      # English guide
└── skill/exam-study-coach/
    ├── SKILL.md                      # Planning, practice, feedback, and review
    ├── agents/openai.yaml             # Codex display name and starter prompt
    └── profiles/example.md           # Optional personal profile template
```

Copy `skill/exam-study-coach/` to install or move the skill. The full workflow is in [SKILL.md](skill/exam-study-coach/SKILL.md).

## FAQ

**Can I install this on Windows without Git or Node.js?** Yes. Download and extract the repository ZIP, then import the folder in your client or copy it to the appropriate directory. The workflow is written in Markdown.

**What if the skill does not show up?** For directory installs, check that `SKILL.md` is directly inside `exam-study-coach`. For an imported skill, check that it is enabled and start a new conversation. In TRAE, open the right workspace for a project-only install.

**What if I'm starting from scratch and have no materials?** Give the exam name or a topic likely to be covered. The coach can work through a basic example using a verifiable source and update the plan when you get the syllabus or sample questions.

**Can it teach from a video link alone?** It can use accessible captions or handouts. If it can only identify the topic, it will say what source it used instead. A screenshot helps if you want to check a particular derivation or diagram.

**Can it grade like the real exam?** It can check your work against an official answer or rubric. With only a reference solution, it gives practice feedback and explains any estimate.

**How do I continue later?** If your client can read and write files, use existing study notes for attempts, mistakes, and the next problem to redo. In chat, carry the short checkpoint into the next conversation.

## Maintenance

[SKILL.md](skill/exam-study-coach/SKILL.md) defines the workflow. When behavior or installation steps change, update both READMEs and the affected examples. To upgrade a copied installation, copy or import the latest skill folder again.

For technical interviews, algorithms, and project walkthroughs, see [learning-coach-skill](https://github.com/GUOBA250/learning-coach-skill).
