<div align="center">

# 📚 Learning Coach

**今天卡在哪一步，明天就从那一步开始。**

多科排课 · 原生 ChatGPT 课堂 · 独立复测 · 本地学习档案

[![候选版](https://img.shields.io/badge/Release-v1.0.0--rc.2-6854D9?style=flat-square)](https://github.com/GUOBA250/learning-coach/releases/tag/v1.0.0-rc.2)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![macOS](https://img.shields.io/badge/macOS-Apple%20Silicon-24292F?style=flat-square&logo=apple)
[![MIT](https://img.shields.io/badge/License-MIT-07847E?style=flat-square)](LICENSE)

[**下载轻量版**](https://github.com/GUOBA250/learning-coach/releases/download/v1.0.0-rc.2/learning-coach-1.0.0-rc.2-lite.tar.gz)　·　[**下载 macOS 完整版**](https://github.com/GUOBA250/learning-coach/releases/download/v1.0.0-rc.2/learning-coach-1.0.0-rc.2-full-macos-arm64.tar.gz)　·　[安装指南](docs/runtime.md)　·　[验收清单](docs/acceptance.md)

</div>

---

你昨天在提示下写出了 `Promise.all`。今天合上答案，还能处理空数组、异步返回乱序和提前失败吗？

Learning Coach 会保留你的第一版代码、得到的提示和订正后的结果。下次复测时，先给你一道干净的题面。**听懂了、跟着做对了、隔天独立写出来了，分别记录。**

## 🎬 一次学习，跨越两天

下表演示完整版接入 Codex 和原生 ChatGPT 后，学员会经历什么。

| 时刻 | 你说或做 | 教练做什么 |
| :--- | :--- | :--- |
| ☀️ 周一早上 | “今天只有 45 分钟。” | 查看截止日期、到期题和已用时间，排出今天能完成的任务。 |
| 💻 开始复测 | 在练习室写 `Promise.all`，点「提交」。 | 保留这版代码，按相同版本核对用例。假设第一版按完成顺序收集了结果，教练会记下这个缺口。 |
| 💬 遇到卡点 | “两个请求倒着回来，我就搞混了。” | 将原答和具体卡点交给 GPT。老师可以用两个不同延迟的请求演示，再让你改写。 |
| 🌙 中途离开 | 在原生课堂说「保存断点」。 | 管理端回读并保存已核实的进度。暂停不会把题目标成通过。 |
| 🌱 周二回来 | “继续昨天那道题。” | 先核对上次是否讲完。到期后重新独立作答，再对照两次表现。 |

## 🧭 谁负责哪一步

```mermaid
flowchart LR
    U(["开始学习"]) --> C["总教练 · Coach Core"]
    C --> D{"本次任务"}
    D -->|新课或补讲| G["原生 ChatGPT 课堂"]
    D -->|独立复测| P["口述 · 纸笔 · 代码练习室"]
    G -->|原答与提示| V["管理端核验"]
    P -->|作答与运行结果| V
    V --> L[("本地学习档案")]
    L -->|到期题与上次断点| C
    classDef lead fill:#ede9fe,stroke:#8b5cf6,color:#4c1d95
    classDef activity fill:#e0f2fe,stroke:#0284c7,color:#0c4a6e
    classDef evidence fill:#ccfbf1,stroke:#0d9488,color:#134e4a
    class C,D lead
    class G,P activity
    class V,L evidence
```

- **总教练**统筹时间。临近考试时可以给应试课让出时间，也可以点名单独学一科。
- **专业教练**定义材料和通过条件。全栈可以分别验收口述、代码和项目实践。新科目可以从[课程模板](docs/course.example.json)起步。
- **Bridge** 把当节所需的题面和材料送进已绑定的课堂。可用的宿主负责发送和回读，学习者的原话是核验依据。
- **Coach Room** 提供 17 道 JavaScript 练习，涵盖 Promise 组合、并发控制、防抖节流、事件订阅和 LRU。支持草稿恢复、自测、求助和提交。[看看一次练习怎么进行 →](docs/practice.md)

## 📦 选一个适合你的版本

| 能力 | 轻量版 Lite | 完整版 Full |
| :--- | :---: | :---: |
| 建课、排课、原答记录、复测 | ✅ | ✅ |
| 总教练、全栈和应试技能 | ✅ | ✅ |
| 本地快照、版本切换 | ✅ | ✅ |
| 原生课堂、跨会话记忆、换号续接 | — | ✅ |
| macOS 桌面练习室 | — | ✅ |
| 可选 GitHub 私库备份与恢复检查 | — | ✅ |

两版均需 Python 3.11+。当前完整包面向 Apple 芯片 Mac，使用本地临时签名，未经 Apple 公证。升级时保留同一数据目录，先按[迁移指南](docs/migration.md)试恢复。

> [!TIP]
> **想先体验排课？** 用下面的临时目录示例即可。想用桌面练习室或跨账号接课，请从[发行页](https://github.com/GUOBA250/learning-coach/releases/tag/v1.0.0-rc.2)同时下载对应压缩包、`install_runtime.py` 和 `SHA256SUMS` 校验清单，按[离线安装步骤](docs/runtime.md)核对并安装。

## 🚀 跑通第一门课

在 macOS 终端进入解压后的源码根目录。下面的例子只使用 Python 和一个全新的临时目录，不需要登录，也不会改动已有学习记录。

```sh
root=$(mktemp -d)
python3 -m coach register --home "$root" <<'JSON'
{"request":"创建英语教练，目标阅读理解，每天25分钟","evidence":"本次要求"}
JSON
python3 -m coach schedule --home "$root" <<'JSON'
{"start":"2027-01-11T09:30","minutes":45}
JSON
```

你有 45 分钟空闲，英语课每天只安排 25 分钟。返回的 `blocks` 中会有这样一条记录，余下 20 分钟留空。

```json
{"start":"09:30","end":"09:55","direction":"英语"}
```

<details>
<summary><strong>再走一步 · 保存今天的原答，看看明天复测什么</strong></summary>

沿用上面的终端和临时目录。这次把一条课堂练习存下来，约好第二天再看。

```sh
python3 -m coach course-record --home "$root" <<'JSON'
{"course":"英语","day":"2027-01-11","reference":"r1","source":"课堂第 1 题","topic":"p1","question":"转折后发生了什么？","phase":"practice","answer":"计划取消","next_step":"独立找出转折依据","due":"2027-01-12"}
JSON
python3 -m coach course-due --home "$root" <<'JSON'
{"course":"英语","day":"2027-01-12"}
JSON
```

到期列表会返回「转折后发生了什么？」以及日期和记录标识。上次的答案留在历史记录里，复测时不会提前揭晓。

</details>

## 🔐 数据放在哪里

| 你关心的事 | 实际行为 |
| :--- | :--- |
| 换了 ChatGPT 账号 | 尽量补读旧课堂，退役旧地址。本人在新对话发送唯一标识，宿主核实后用精简断点续接。 |
| 关掉管理端 | 原生课堂依赖有权限的宿主按需回读。离线期间没有持续订阅，只能确认最近一次成功同步的内容。 |
| 换电脑或误删文件 | 先把本地恢复点还原到新目录。旧绑定默认停用。教材原件、项目源码需另行保管。 |
| 希望异地备份 | 完整版可选个人 GitHub 私库。启用后在收工和后续学习时处理队列，断网保留待办。 |

> [!IMPORTANT]
> 远端备份默认关闭。启用后默认范围是三份全栈台账和符合规则的原答证据。**私库载荷没有额外加密**，仓库读者能查看其中的内容。请勿把完整本地快照、私人画像或凭据提交到公开仓库。

## 📖 按目标找文档

| 我想…… | 从这里开始 |
| :--- | :--- |
| 配好第一门课 | [安装运行包](docs/runtime.md) · [添加专业教练](docs/coach-extension.md) |
| 接通课堂，保留换号前的进度 | [原生课堂接入](docs/native-host.md) · [迁移与回退](docs/migration.md) |
| 分清练习、自测和正式通过 | [桌面练习室](docs/practice.md) · [独立验收](docs/assessment.md) |
| 做一次灾难恢复演练 | [本机恢复点与私库](docs/backups.md) |
| 参与开发或自行打包 | [命令速查与发行维护](docs/operations.md) · [测试与验收](docs/acceptance.md) |

---

[MIT License](LICENSE) · 桌面安装包附带 Vue 许可证。学习者自行管理教材与个人记录。
