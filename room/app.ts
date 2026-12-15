import {
  computed,
  createApp,
  h,
  nextTick,
  reactive,
  ref,
  type VNode,
} from "vue";
import check from "./cases.js";

type Exercise = {
  id: string;
  group: string;
  title: string;
  fn: string;
  signature: string;
  description: string;
  rules: string[];
};
type Row = { label: string; ok: boolean; detail: string };
type Report = {
  revision: string;
  exercise: string;
  rows: Row[];
  error?: string;
  time: number;
};
type Attempt = {
  attempt: string;
  bytes: number;
  time: number;
  submitted: boolean;
  helped: boolean;
};
type Reply = {
  exercises: Exercise[];
  exercise: string;
  attempt: string;
  mode: string;
  code: string;
  revision: string;
  report: string;
  first: string;
  submit: string;
  help: string;
  helped: boolean;
  history: Attempt[];
  status: string;
};

const host = (window as any).webkit.messageHandlers.room;
const data = reactive({
  attempts: [] as Attempt[],
  history: false,
  exercise: "",
  attempt: "",
  mode: "practice",
  exercises: [] as Exercise[],
  revision: "",
  first: "",
  submitted: "",
  asked: "",
  helped: false,
  dirty: false,
  busy: false,
  saving: false,
  running: false,
  code: "",
  command: "",
  error: "",
  notice: "",
  line: 1,
  column: 1,
  report: null as Report | null,
  ready: false,
});
const selected = computed(() =>
  data.exercises.find((x) => x.id === data.exercise),
);
const editor = ref<HTMLTextAreaElement>();
const layer = ref<HTMLElement>();
const numbers = ref<HTMLElement>();
const showChecks = ref(true);
const exerciseMenu = ref(false);
const token = ref(0);
let runWorker: Worker | undefined;
let workerUrl = "";
let timeout = 0;
const testLimit = 4200;
let expireIfLate: (() => void) | undefined;
let writes: Promise<void> = Promise.resolve();
let editCount = 0;
let refreshRequested = false;
const contentLimit = 240000;

function rpc(
  kind: string,
  fields: Record<string, string> = {},
): Promise<Reply> {
  return host.postMessage({ attempt: data.attempt, kind, ...fields });
}
function explain(error: unknown) {
  data.error = String(error instanceof Error ? error.message : error)
    .replace(/^Error: /, "")
    .slice(0, 190);
}
function stop() {
  token.value += 1;
  expireIfLate = undefined;
  runWorker?.terminate();
  runWorker = undefined;
  clearTimeout(timeout);
  if (workerUrl) URL.revokeObjectURL(workerUrl);
  workerUrl = "";
  data.running = false;
}

function cancelTest() {
  if (!data.running) return;
  stop();
  data.notice = "已停止自测，保留当前草稿";
  if (refreshRequested) {
    refreshRequested = false;
    void open("refresh");
  }
}
function updateCursor() {
  const e = editor.value;
  if (!e) return;
  const text = e.value.slice(0, e.selectionStart);
  data.line = text.split("\n").length;
  data.column = text.length - text.lastIndexOf("\n");
}
function scroll() {
  const e = editor.value;
  if (!e) return;
  if (layer.value)
    layer.value.style.transform =
      "translate(" + -e.scrollLeft + "px," + -e.scrollTop + "px)";
  if (numbers.value)
    numbers.value.style.transform = "translateY(" + -e.scrollTop + "px)";
}
function edit(value: string) {
  stop();
  data.code = value;
  data.report = null;
  data.submitted = "";
  data.asked = "";
  data.notice = "";
  data.error = "";
  data.dirty = true;
  const sequence = ++editCount;
  const attempt = data.attempt;
  data.saving = true;
  writes = writes
    .then(async () => {
      if (sequence !== editCount || attempt !== data.attempt) return;
      if (new TextEncoder().encode(value).length > contentLimit)
        throw Error("代码过长，草稿尚未写入磁盘");
      const reply = await rpc("save", { code: value });
      if (sequence === editCount && data.attempt === attempt) {
        data.revision = reply.revision;
        data.dirty = false;
      }
    })
    .catch(explain)
    .finally(() => {
      if (sequence === editCount) data.saving = false;
    });
  nextTick(() => {
    updateCursor();
    scroll();
  });
}

async function flush() {
  await writes;
  if (data.dirty || data.saving)
    throw Error(data.error || "当前代码还没保存，请稍后重试");
}

async function open(kind: string, params: Record<string, string> = {}) {
  if (data.busy || (kind === "refresh" && data.running)) {
    if (kind === "refresh") refreshRequested = true;
    return;
  }
  if (kind === "refresh" && (!data.ready || data.dirty)) return;
  data.busy = true;
  if (kind !== "refresh") stop();
  try {
    await flush();
    const reply = await rpc(kind, params);
    const changed = data.attempt !== reply.attempt || data.code !== reply.code;
    if (changed || kind !== "refresh") stop();
    data.exercises = reply.exercises;
    data.exercise = reply.exercise;
    data.attempt = reply.attempt;
    data.mode = reply.mode;
    data.code = reply.code;
    data.first = reply.first;
    data.revision = reply.revision;
    data.submitted = reply.submit;
    data.asked = reply.help;
    data.helped = reply.helped;
    data.error = "";
    if (changed || kind !== "refresh") {
      data.history = false;
      exerciseMenu.value = false;
      data.notice = kind === "new" ? "已新建空白稿，上一轮已保留" : "";
      data.line = 1;
      data.column = 1;
      data.command = "";
      data.report = null;
      showChecks.value = true;
    }
    if (reply.report) {
      const result: Report = JSON.parse(reply.report);
      if (
        result.revision === reply.revision &&
        result.exercise === reply.exercise &&
        Array.isArray(result.rows)
      )
        data.report = result;
    }
    data.ready = true;
    if (changed || kind !== "refresh") {
      await nextTick();
      if (editor.value) {
        editor.value.scrollTop = 0;
        editor.value.scrollLeft = 0;
        editor.value.setSelectionRange(0, 0);
        scroll();
      }
    }
  } catch (error) {
    explain(error);
  } finally {
    data.busy = false;
    if (refreshRequested) {
      refreshRequested = false;
      void open("refresh");
    }
  }
}
function checkDeadline() {
  expireIfLate?.();
}
document.addEventListener("visibilitychange", checkDeadline);
window.addEventListener("pageshow", checkDeadline);
Object.assign(window, {
  refreshPractice: () => {
    checkDeadline();
    return open("refresh");
  },
  resumePractice: checkDeadline,
});

async function history() {
  exerciseMenu.value = false;
  if (data.history) {
    data.history = false;
    return;
  }
  try {
    await flush();
    data.attempts = (await rpc("history")).history;
    data.history = true;
  } catch (error) {
    explain(error);
  }
}
async function queue(kind: "help" | "submit") {
  if (data.busy || data.running) return;
  if (kind === "submit" && !data.code.trim()) {
    data.error = "写下你的代码后再提交。";
    return;
  }
  data.busy = true;
  try {
    await flush();
    data.error = "";
    data.notice = "";
    const response = await rpc(kind, { code: data.code });
    if (kind === "help") {
      data.asked = response.status;
      data.helped = true;
    } else data.submitted = response.status;
    data.first = response.first;
  } catch (error) {
    explain(error);
  } finally {
    data.busy = false;
  }
}

const forbidden: Record<string, RegExp> = {
  PromiseAll: /\bPromise\s*\.\s*all\s*\(/,
  PromiseRace: /\bPromise\s*\.\s*race\s*\(/,
  PromiseAny: /\bPromise\s*\.\s*any\s*\(/,
  AllSettled: /\bPromise\s*\.\s*allSettled\s*\(/,
  Flatten: /\.\s*flat(?:Map)?\s*\(/,
};
async function run() {
  if (!selected.value || data.busy || data.running) return;
  if (!data.code.trim()) {
    data.error = "请先写下你的实现。";
    return;
  }
  data.running = true;
  const marker = ++token.value;
  const code = data.code;
  const spec = selected.value;
  data.error = "";
  data.notice = "";
  data.report = null;
  showChecks.value = true;
  try {
    await flush();
    if (token.value !== marker) return;
    const begin = await rpc("beginTest", { code });
    if (token.value !== marker) return;
    data.first = begin.first;
    const revision = begin.revision;
    const deadline = Date.now() + testLimit;
    const tooLate = "运行超时，已停止本次测试。";
    const finish = async (rows: Row[], error?: string) => {
      if (token.value !== marker) return;
      // A worker reply can be queued before the timer callback after system sleep.
      if (Date.now() >= deadline) {
        rows = [];
        error = tooLate;
      }
      const report = {
        revision,
        exercise: spec.id,
        rows,
        error,
        time: Date.now(),
      };
      stop();
      data.report = report;
      try {
        await rpc("tested", { code, report: JSON.stringify(report) });
      } catch (err) {
        if (data.revision === revision) explain(err);
      }
      if (refreshRequested) {
        refreshRequested = false;
        void open("refresh");
      }
    };
    const clean = code.replace(/\/\*[\s\S]*?\*\/|\/\/[^\n]*/g, "");
    if (forbidden[spec.id]?.test(clean)) {
      await finish([], "检测到题面限制的原生方法，请换一种实现。");
      return;
    }
    const seal = crypto.getRandomValues(new Uint32Array(4)).join("-");
    const src = `"use strict";
    (async()=>{
      const post = self.postMessage.bind(self);
      const send = payload => post({seal:${JSON.stringify(seal)}, ...payload});
      const suite = (${check.toString()});
      self.addEventListener("unhandledrejection",e=>e.preventDefault());
      try {
        const fn=(()=>{
          ${code}
          ;return typeof ${spec.fn}==="function" ? ${spec.fn}:null;
        })();
        if(typeof fn!=="function"){send({error:"请定义 ${spec.fn}。"});return}
        send({rows:await suite(${JSON.stringify(spec.id)},fn)});
      }catch(e){send({error:String(e?.message||e).slice(0,160)})}
    })();`;
    workerUrl = URL.createObjectURL(
      new Blob([src], { type: "text/javascript" }),
    );
    runWorker = new Worker(workerUrl);
    runWorker.onmessage = (event) => {
      if (event.data?.seal !== seal) return;
      const { rows, error } = event.data;
      if (typeof error === "string") {
        void finish([], error);
        return;
      }
      if (
        !Array.isArray(rows) ||
        rows.length > 16 ||
        rows.some(
          (row) =>
            typeof row?.ok !== "boolean" ||
            typeof row?.label !== "string" ||
            typeof row?.detail !== "string",
        )
      ) {
        void finish([], "用例结果无法读取");
        return;
      }
      void finish(rows);
    };
    runWorker.onerror = (e) => {
      e.preventDefault();
      void finish([], e.message || "请检查代码语法和函数名。");
    };
    expireIfLate = () => {
      if (Date.now() >= deadline) void finish([], tooLate);
    };
    timeout = window.setTimeout(() => void finish([], tooLate), testLimit);
  } catch (err) {
    if (token.value === marker) {
      stop();
      explain(err);
    }
  }
}
function action(text: string) {
  const value = text.trim().replace(/[!！。]$/, "");
  data.command = "";
  if (/^(停止|停止运行|停止测试|结束自测)$/.test(value)) {
    cancelTest();
    return;
  }
  if (/^(新一轮|重新练习)$/.test(value)) {
    void open("new");
    return;
  }
  if (/^(运行|运行测试|测试|自测)$/.test(value)) {
    void run();
    return;
  }
  if (/^(历史|历史记录|上一轮)$/.test(value)) {
    void history();
    return;
  }
  if (/^我?(求助|不会|卡住了|需要提示|帮我看看)$/.test(value)) {
    void queue("help");
    return;
  }
  if (/^我?(提交|提交代码|提交答案|写好了|好了)$/.test(value)) {
    void queue("submit");
    return;
  }
  data.error = "可以输入「运行测试」「我写好了」「求助」或「新一轮」。";
}
function keydown(e: KeyboardEvent) {
  if (e.isComposing || !editor.value) return;
  const input = editor.value;
  if (e.metaKey || e.ctrlKey) {
    if (e.key === "Enter") {
      e.preventDefault();
      void run();
    }
    if (e.key.toLowerCase() === "s") {
      e.preventDefault();
      if (data.dirty) edit(data.code);
      else data.notice = "草稿已保存到本机";
    }
    return;
  }
  const a = input.selectionStart,
    b = input.selectionEnd;
  const start = input.value.lastIndexOf("\n", a - 1) + 1;
  const indent = input.value.slice(start, a).match(/^\s*/)?.[0] || "";
  if (e.key === "Tab") {
    e.preventDefault();
    if (e.shiftKey || input.value.slice(a, b).includes("\n")) {
      const selection = input.value.slice(start, b);
      const next = selection
        .split("\n")
        .map((line) => (e.shiftKey ? line.replace(/^ {1,2}/, "") : "  " + line))
        .join("\n");
      input.setRangeText(next, start, b, "select");
      if (a === b)
        input.setSelectionRange(start + next.length, start + next.length);
    } else input.setRangeText("  ", a, b, "end");
    edit(input.value);
  } else if (e.key === "Enter") {
    const extra = /[({[]\s*$/.test(input.value.slice(start, a)) ? "  " : "";
    if (!extra && !indent) return;
    e.preventDefault();
    const closing = extra && /^[})\]]/.test(input.value.slice(b));
    const insert = "\n" + indent + extra;
    input.setRangeText(insert + (closing ? "\n" + indent : ""), a, b, "end");
    input.setSelectionRange(a + insert.length, a + insert.length);
    edit(input.value);
  }
}

// Text nodes only, including pasted tags and backticks.
const tokens = computed(() => {
  if (data.code.length > 40000) return [data.code + "\n"];
  const regex =
    /(\/\/[^\n]*|\/\*[\s\S]*?\*\/)|("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)|(\b(?:async|await|function|return|let|const|var|class|if|else|for|while|try|catch|finally|new|throw|of|in|this|typeof|extends|yield|break|continue)\b)|(=>|\b(?:false|true|null|undefined|NaN|Infinity|\d+(?:\.\d+)?)\b)|(\b[\w$]+(?=\s*\())/g;
  const out: (VNode | string)[] = [];
  let i = 0;
  for (const m of data.code.matchAll(regex)) {
    const pos = m.index!;
    if (pos > i) out.push(data.code.slice(i, pos));
    const cls = m[1]
      ? "comment"
      : m[2]
        ? "string"
        : m[3]
          ? "keyword"
          : m[4]
            ? "literal"
            : "call";
    out.push(h("span", { class: cls }, m[0]));
    i = pos + m[0].length;
  }
  out.push(data.code.slice(i) + "\n");
  return out;
});
const lines = computed(() => data.code.split("\n").length);

const paths: Record<string, string> = {
  book: "M4 5c3-1 5-1 8 1 3-2 5-2 8-1v14c-3-1-5-1-8 1-3-2-5-2-8-1z M12 6v14",
  down: "M6 9l6 6 6-6",
  plus: "M5 12h14M12 5v14",
  code: "M7 6l-5 6 5 6m10-12 5 6-5 6M14 3l-4 18",
  clock: "M3 11a9 9 0 1 1 2 7M3 5v6h6m3-4v6l3 2",
  help: "M4 19l1-4a8 8 0 1 1 3 3l-4 1M10 9a2.3 2.3 0 1 1 3.5 2c-1 .5-1.5 1-1.5 2m0 2v.1",
  play: "M6 4l13 8-13 8z",
  stop: "M5 5h14v14H5z",
  send: "M4 12l16-8-5 16-3-7-8-1Zm8 1 8-9",
  check: "M5 12l5 5L20 7",
  cross: "M6 6l12 12M6 18 18 6",
  shield: "M12 3l8 3v5c0 5-3 8-8 10-5-2-8-5-8-10V6zM9 12l2 2 4-4",
  command: "M3 4h18v16H3zM7 9l3 3-3 3m6 0h4",
  list: "M8 6h12M8 12h12M8 18h12M4 6h.2M4 12h.2M4 18h.2",
  terminal: "M4 6l6 6-6 6M13 18h7",
  folder: "M3 6h7l2 2h9v11H3z",
};
function icon(name: string, size = 17) {
  return h(
    "svg",
    {
      viewBox: "0 0 24 24",
      width: size,
      height: size,
      fill: "none",
      stroke: "currentColor",
      "stroke-width": 1.8,
      "stroke-linecap": "round",
      "stroke-linejoin": "round",
      "aria-hidden": "true",
    },
    [h("path", { d: paths[name] })],
  );
}
function button(
  id: string,
  label: string,
  fn: () => unknown,
  kind: string,
  glyph: string,
  disabled = false,
) {
  return h(
    "button",
    { id, class: kind, disabled: disabled || data.busy, onClick: fn },
    [icon(glyph), label],
  );
}
function logo() {
  return h("div", { class: "brand" }, [
    h("div", { class: "badge" }, icon("code", 21)),
    h("strong", "练习室"),
    h("span", { class: "subbrand" }, "Learning Coach"),
  ]);
}
function menu() {
  return h("div", { class: "picker" }, [
    h(
      "button",
      {
        class: "pick",
        id: "pick",
        "aria-expanded": exerciseMenu.value,
        onClick: () => {
          exerciseMenu.value = !exerciseMenu.value;
          data.history = false;
        },
      },
      [icon("list"), "切换练习", icon("down", 13)],
    ),
    exerciseMenu.value
      ? h(
          "nav",
          { "aria-label": "切换练习" },
          data.exercises.map((x) =>
            h(
              "button",
              {
                key: x.id,
                class: x.id === data.exercise ? "active" : "",
                onClick: () => open("choose", { exercise: x.id }),
                "data-id": x.id,
              },
              [
                h("span", x.title),
                x.id === data.exercise ? icon("check") : h("small", x.group),
              ],
            ),
          ),
        )
      : null,
  ]);
}
function historyList() {
  return h("div", { class: "picker" }, [
    button(
      "history",
      "历史草稿",
      history,
      data.history ? "active ghost" : "ghost",
      "clock",
    ),
    data.history
      ? h("nav", { class: "past", "aria-label": "历史草稿" }, [
          h(
            "div",
            { class: "paneltitle" },
            selected.value?.title + " · " + data.attempts.length + " 份",
          ),
          ...data.attempts.map((x) =>
            h(
              "button",
              {
                class: x.attempt === data.attempt ? "active" : "",
                key: x.attempt,
                onClick: () => open("restore", { target: x.attempt }),
              },
              [
                h(
                  "span",
                  new Date(x.time).toLocaleString("zh-CN", {
                    month: "2-digit",
                    day: "2-digit",
                    hour: "2-digit",
                    minute: "2-digit",
                    hour12: false,
                  }),
                ),
                h(
                  "small",
                  x.attempt === data.attempt
                    ? "当前"
                    : x.submitted
                      ? "已提交"
                      : x.helped
                        ? "已求助"
                        : x.bytes
                          ? "草稿"
                          : "空白",
                ),
              ],
            ),
          ),
        ])
      : null,
  ]);
}
function sidebar(spec: Exercise) {
  return h("aside", [
    h("div", { class: "topic" }, [icon("book", 16), spec.group]),
    h("h1", spec.title),
    h("div", { class: "signature" }, [h("code", spec.signature)]),
    h("p", spec.description),
    h("h2", "实现要求"),
    h(
      "ol",
      spec.rules.map((line, i) =>
        h("li", [
          h("span", { class: "ord" }, String(i + 1).padStart(2, "0")),
          h("span", line),
        ]),
      ),
    ),
    h("div", { class: "privacy" }, [
      icon("shield", 18),
      h(
        "span",
        data.mode === "independent"
          ? "闭卷模式会保留首稿，求助前后分开记录。"
          : "草稿只保存在本机。新一轮会保留当前代码。",
      ),
    ]),
  ]);
}
function pad() {
  const info = data.dirty
    ? data.saving
      ? "正在保存"
      : "尚未保存"
    : "本机已保存";
  return h("section", { class: "pad" }, [
    h("div", { class: "tabbar" }, [
      h("div", { class: "file" }, [h("span", "JS"), "draft.js"]),
      data.mode === "independent"
        ? h("span", { class: "cold" }, "独立复测")
        : null,
      h("span", { class: "save" }, [
        icon(data.dirty ? "clock" : "check", 14),
        info,
      ]),
    ]),
    h("div", { class: "writing" }, [
      h("div", { class: "numbers" }, [
        h(
          "pre",
          { ref: numbers },
          Array.from({ length: lines.value }, (_, i) => String(i + 1)).join(
            "\n",
          ),
        ),
      ]),
      h("div", { class: "editZone" }, [
        h(
          "pre",
          { "aria-hidden": "true", ref: layer, class: "syntax" },
          tokens.value,
        ),
        h("textarea", {
          ref: editor,
          value: data.code,
          spellcheck: false,
          wrap: "off",
          autocapitalize: "off",
          autocomplete: "off",
          autocorrect: "off",
          readonly: data.busy,
          "aria-label": "JavaScript 作答",
          placeholder: "在这里写下你的实现…",
          onScroll: scroll,
          onKeydown: keydown,
          onKeyup: updateCursor,
          onClick: updateCursor,
          onSelect: updateCursor,
          onInput: (e: Event) => edit((e.target as HTMLTextAreaElement).value),
        }),
      ]),
    ]),
    h("div", { class: "linebar" }, [
      h("span", "行 " + data.line + "，列 " + data.column),
      h("span", "空格 2"),
      h("span", { class: "end" }, [
        data.first
          ? data.first === data.revision
            ? "首稿已留存"
            : "已修改首稿"
          : "",
        data.helped ? " · 有求助记录" : "",
      ]),
      h("span", "JavaScript"),
    ]),
  ]);
}
function resultPanel() {
  const report = data.report;
  const passed = report?.rows.filter((r) => r.ok).length || 0;
  const total = report?.rows.length || 0;
  return h(
    "section",
    { class: "tests" + (showChecks.value ? "" : " folded") },
    [
      h(
        "button",
        {
          class: "testbar",
          id: "toggle",
          "aria-expanded": showChecks.value,
          onClick: () => (showChecks.value = !showChecks.value),
        },
        [
          icon("terminal", 17),
          h("strong", "自测结果"),
          total
            ? h(
                "span",
                { class: "score " + (passed === total ? "success" : "fail") },
                passed + " / " + total + " 通过",
              )
            : null,
          h("span", { class: "extra" }, "自测不计入独立验收"),
          icon("down", 14),
        ],
      ),
      showChecks.value
        ? h(
            "output",
            { "aria-live": "polite" },
            data.running
              ? [h("div", { class: "empty" }, "正在运行用例…")]
              : report?.error
                ? [h("div", { class: "errorText" }, report.error)]
                : report
                  ? h(
                      "div",
                      { class: "cases" },
                      report.rows.map((r) =>
                        h(
                          "div",
                          {
                            class: r.ok ? "case pass" : "case failed",
                            title: r.detail,
                          },
                          [
                            icon(r.ok ? "check" : "cross", 16),
                            h("span", r.label),
                            !r.ok ? h("small", r.detail) : null,
                          ],
                        ),
                      ),
                    )
                  : [
                      h("div", { class: "empty" }, [
                        h("span", { class: "circle" }, icon("play", 16)),
                        h("span", [
                          "按 ",
                          h("kbd", "⌘ Enter"),
                          " 运行本题用例",
                        ]),
                      ]),
                    ],
          )
        : null,
    ],
  );
}
function status() {
  if (data.error) return data.error;
  const note = [];
  if (data.asked)
    note.push(
      data.asked === "queued" ? "求助已存到本机，待交接" : "求助已送达",
    );
  if (data.submitted)
    note.push(
      data.submitted === "assessed"
        ? "本次验收已有记录"
        : data.submitted === "delivered"
          ? "提交已送达，待验收"
          : "已提交到本机，待核对",
    );
  return note.join(" · ") || data.notice;
}
function footer() {
  return h("footer", [
    h("div", { class: "command" }, [
      icon("command"),
      h("input", {
        value: data.command,
        "aria-label": "练习指令",
        placeholder: "输入指令，如「我写好了」",
        onInput: (e: Event) =>
          (data.command = (e.target as HTMLInputElement).value),
        onKeydown: (e: KeyboardEvent) => {
          if (e.key === "Enter" && !e.isComposing) action(data.command);
        },
      }),
    ]),
    button("help", "求助", () => queue("help"), "ghost", "help", data.running),
    button(
      "run",
      data.running ? "停止测试" : "运行测试",
      data.running ? cancelTest : run,
      "run",
      data.running ? "stop" : "play",
    ),
    button(
      "submit",
      "提交",
      () => queue("submit"),
      "primary",
      "send",
      data.running || !data.code.trim(),
    ),
  ]);
}
document.addEventListener("pointerdown", (e) => {
  if (!(e.target as Element).closest(".picker")) {
    data.history = false;
    exerciseMenu.value = false;
  }
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    data.history = false;
    exerciseMenu.value = false;
    data.notice = "";
    data.error = "";
  }
});
createApp({
  setup: () => () =>
    h("main", [
      h("header", [
        logo(),
        selected.value
          ? h("div", { class: "actions" }, [
              menu(),
              historyList(),
              button(
                "new",
                "新一轮",
                () => open("new"),
                "outline",
                "plus",
                data.running,
              ),
            ])
          : null,
      ]),
      selected.value
        ? h("div", { class: "layout" }, [
            sidebar(selected.value),
            h("article", [pad(), resultPanel()]),
          ])
        : h("div", { class: "loading" }, data.error || "正在打开本地草稿…"),
      status()
        ? h(
            "div",
            { class: "note" + (data.error ? " error" : ""), role: "status" },
            [
              icon(data.error ? "cross" : "check", 16),
              h("span", status()),
              h(
                "button",
                {
                  "aria-label": "关闭状态",
                  onClick: () => {
                    data.notice = "";
                    data.error = "";
                    data.asked = "";
                    data.submitted = "";
                  },
                },
                [icon("cross", 14)],
              ),
            ],
          )
        : null,
      data.ready ? footer() : null,
    ]),
}).mount("#app");
void open("load");
