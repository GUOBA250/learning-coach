import assert from "node:assert/strict";
import fs from "node:fs";
import check from "./cases.js";

// Verifier fixtures are run in CI only. The desktop bundle contains no reference answers.
const fixtures = {
  Once: (fn) => {
    let used = false;
    return function (...args) {
      if (!used) {
        used = true;
        return fn.apply(this, args);
      }
    };
  },
  CurriedAdd: (...numbers) => {
    let sum = numbers.reduce((a, b) => a + b, 0);
    const add = (...more) => fixtures.CurriedAdd(sum, ...more);
    add.valueOf = () => sum;
    return add;
  },
  TrafficLights: async () => {
    while (true)
      for (const [color, ms] of [
        ["red", 3000],
        ["yellow", 1000],
        ["green", 2000],
      ]) {
        console.log(color);
        await new Promise((resolve) => setTimeout(resolve, ms));
      }
  },
  Concurrency: (tasks, limit) => fixtures.MapLimit(tasks, limit),
  PromiseAll: (xs) => Promise.all(xs),
  PromiseRace: (xs) => Promise.race(xs),
  AllSettled: (xs) => Promise.allSettled(xs),
  PromiseAny: (xs) => Promise.any(xs),
  Debounce: (f, ms) => {
    let timer;
    return function (...args) {
      clearTimeout(timer);
      timer = setTimeout(() => f.apply(this, args), ms);
    };
  },
  Throttle: (f, ms) => {
    let last = -Infinity;
    return function (...args) {
      if (Date.now() - last >= ms) {
        last = Date.now();
        f.apply(this, args);
      }
    };
  },
  MapLimit: async (tasks, limit) => {
    let i = 0;
    const out = [];
    async function run() {
      while (i < tasks.length) {
        const current = i++;
        out[current] = await tasks[current]();
      }
    }
    await Promise.all(
      Array.from({ length: Math.min(limit, tasks.length) }, run),
    );
    return out;
  },
  Flatten: (items, depth = Infinity) => items.flat(depth),
  Unique: (items) => [...new Set(items)],
  GetPath: (o, path, otherwise) => {
    const keys = Array.isArray(path)
      ? path
      : path.replace(/\[(\d+)\]/g, ".$1").split(".");
    const result = keys.reduce((v, key) => v?.[key], o);
    return result === undefined ? otherwise : result;
  },
  Curry:
    (fn, acc = []) =>
    (...args) => {
      const all = acc.concat(args);
      return all.length >= fn.length ? fn(...all) : fixtures.Curry(fn, all);
    },
  EventEmitter: class {
    map = new Map();
    on(key, cb) {
      this.map.set(key, [...(this.map.get(key) || []), cb]);
    }
    off(key, cb) {
      this.map.set(
        key,
        (this.map.get(key) || []).filter((f) => f !== cb),
      );
    }
    once(key, cb) {
      const f = (...args) => {
        this.off(key, f);
        cb(...args);
      };
      this.on(key, f);
    }
    emit(key, ...args) {
      for (const f of this.map.get(key) || []) f(...args);
    }
  },
  LRU: class {
    constructor(max) {
      this.max = max;
      this.cache = new Map();
    }
    get(k) {
      if (!this.cache.has(k)) return -1;
      const v = this.cache.get(k);
      this.put(k, v);
      return v;
    }
    put(k, v) {
      this.cache.delete(k);
      this.cache.set(k, v);
      if (this.cache.size > this.max)
        this.cache.delete(this.cache.keys().next().value);
    }
  },
};
const tasks = JSON.parse(
  fs.readFileSync(new URL("../coach/exercises.json", import.meta.url)),
);
assert.deepEqual(tasks.map((t) => t.id).sort(), Object.keys(fixtures).sort());
let passed = 0;
for (const task of tasks) {
  const rows = await check(task.id, fixtures[task.id]);
  assert.ok(rows.length >= 4);
  assert.deepEqual(
    rows.filter((row) => !row.ok),
    [],
    task.id + " " + JSON.stringify(rows),
  );
  passed += rows.length;
  const failed = await check(task.id, (xs) => {
    if (Array.isArray(xs))
      for (const x of xs) if (x instanceof Promise) x.catch(() => {});
    return null;
  });
  assert.ok(
    failed.some((r) => !r.ok),
    "ineffective checks for " + task.id,
  );
}
const early = await check("PromiseAll", (xs) => {
  for (const x of xs) if (x instanceof Promise) x.catch(() => {});
  return Promise.resolve([]);
});
assert.ok(early.filter((r) => !r.ok).length >= 6);
console.log(
  "Verified",
  passed,
  "examples and",
  tasks.length,
  "negative controls",
);
