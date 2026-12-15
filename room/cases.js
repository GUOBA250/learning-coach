// The complete function is run inside a disposable Worker. Keep all helpers local.
export default async function check(exercise, fn) {
  const rows = [];
  const wait = (ms, value, fail = false) =>
    new Promise((resolve, reject) =>
      setTimeout(() => (fail ? reject(value) : resolve(value)), ms),
    );
  const same = (a, b) =>
    Array.isArray(a) &&
    a.length === b.length &&
    b.every((v, i) => Object.is(a[i], v) && i in a);
  async function test(label, execute) {
    try {
      const passed = await Promise.race([
        Promise.resolve().then(execute),
        wait(350, "timeout"),
      ]);
      rows.push({
        label,
        ok: passed === true,
        detail:
          passed === "timeout"
            ? "等待超时"
            : passed === true
              ? ""
              : "结果不符合题意",
      });
    } catch (error) {
      rows.push({
        label,
        ok: false,
        detail: String(error?.message ?? error).slice(0, 140),
      });
    }
  }
  const promise = (xs) => {
    const out = fn(xs);
    if (!(out instanceof Promise)) throw Error("应当返回 Promise");
    return out;
  };
  async function rejects(xs, expected) {
    try {
      await promise(xs);
      return false;
    } catch (err) {
      return err === expected;
    }
  }
  // Fixed logical time keeps boundary tests independent of machine load.
  async function timed(task) {
    const clock = globalThis.Date,
      start = globalThis.setTimeout,
      stop = globalThis.clearTimeout;
    let now = 0,
      id = 0;
    const timers = new Map();
    globalThis.Date = class extends clock {
      constructor(...args) {
        super(...(args.length ? args : [now]));
      }
      static now() {
        return now;
      }
    };
    globalThis.setTimeout = (callback, ms, ...args) => {
      const token = ++id;
      timers.set(token, {
        at: now + Number(ms),
        execute: () => callback(...args),
      });
      return token;
    };
    globalThis.clearTimeout = (token) => timers.delete(token);
    const advance = (target) => {
      for (let i = 0; i < 100; i++) {
        const due = [...timers.entries()]
          .filter(([, t]) => t.at <= target)
          .sort((a, b) => a[1].at - b[1].at)[0];
        if (!due) {
          now = target;
          return;
        }
        now = due[1].at;
        timers.delete(due[0]);
        due[1].execute();
      }
      throw Error("定时调用未停止");
    };
    try {
      return await task(
        advance,
        () => new Promise((resolve) => start(resolve, 0)),
      );
    } finally {
      globalThis.Date = clock;
      globalThis.setTimeout = start;
      globalThis.clearTimeout = stop;
    }
  }
  if (exercise === "PromiseAll") {
    await test("空数组", async () => same(await promise([]), []));
    await test("普通值和异步值", async () =>
      same(await promise([1, Promise.resolve(2), null, false]), [
        1,
        2,
        null,
        false,
      ]));
    await test("完成顺序与输入顺序不同", async () =>
      same(await promise([wait(30, "a"), wait(5, "b")]), ["a", "b"]));
    await test("等到最后一项完成", async () =>
      same(await promise([1, wait(20, "ok")]), [1, "ok"]));
    await test("首个拒绝的原因", async () => {
      const error = { code: "stop" };
      return rejects([wait(24, "late", true), wait(2, error, true)], error);
    });
    await test("单项拒绝不等待其余任务", () =>
      rejects([new Promise(() => {}), Promise.reject(0)], 0));
    await test("可等待对象与缺失位置", async () =>
      same(await promise([, { then: (resolve) => resolve("x") }]), [
        undefined,
        "x",
      ]));
    await test("保持原数组与对象身份", async () => {
      const token = {};
      const xs = Object.freeze([token, Promise.resolve(8)]);
      const out = await promise(xs);
      return out !== xs && same(out, [token, 8]);
    });
  } else if (exercise === "Debounce") {
    await test("等待满指定时间", () =>
      timed((tick) => {
        let n = 0;
        const d = fn(() => n++, 50);
        d();
        tick(49);
        if (n) return false;
        tick(50);
        return n === 1;
      }));
    await test("连续输入会重新计时", () =>
      timed((tick) => {
        const log = [];
        const d = fn((x) => log.push(x), 20);
        d(1);
        tick(15);
        d(2);
        tick(25);
        d(3);
        tick(44);
        if (log.length) return false;
        tick(45);
        return same(log, [3]);
      }));
    await test("保留末次调用者与参数", () =>
      timed((tick) => {
        let data = [];
        const last = {};
        const d = fn(function (...args) {
          data = [this, ...args];
        }, 10);
        d(1);
        d.call(last, 2, 3);
        tick(10);
        return same(data, [last, 2, 3]);
      }));
    await test("再次触发和实例隔离", () =>
      timed((tick) => {
        const xs = [];
        const a = fn(() => xs.push("a"), 6),
          b = fn(() => xs.push("b"), 10);
        a();
        b();
        tick(8);
        a();
        tick(15);
        return same(xs, ["a", "b", "a"]);
      }));
    await test("零等待仍然延后执行", () =>
      timed((tick) => {
        let n = 0;
        const d = fn(() => n++, 0);
        d();
        d();
        if (n) return false;
        tick(0);
        return n === 1;
      }));
  } else if (exercise === "Throttle") {
    await test("首次调用立即执行", () =>
      timed(() => {
        let n = 0;
        const t = fn(() => n++, 30);
        t();
        t();
        return n === 1;
      }));
    await test("窗口边界", () =>
      timed((tick) => {
        const xs = [];
        const t = fn((x) => xs.push(x), 20);
        t(1);
        tick(19);
        t(2);
        tick(20);
        t(3);
        tick(40);
        t(4);
        return same(xs, [1, 3, 4]);
      }));
    await test("窗口内忽略且不补执行", () =>
      timed((tick) => {
        let n = 0;
        const t = fn(() => n++, 20);
        t();
        tick(6);
        t();
        tick(100);
        return n === 1;
      }));
    await test("调用者和实参", () =>
      timed(() => {
        let data = [];
        const ctx = {};
        fn(function (...args) {
          data = [this, ...args];
        }, 30).call(ctx, 1, 2);
        return same(data, [ctx, 1, 2]);
      }));
    await test("两个实例独立", () =>
      timed(() => {
        let n = 0;
        fn(() => n++, 10)();
        fn(() => n++, 10)();
        return n === 2;
      }));
  } else if (exercise === "PromiseRace") {
    await test("先兑现即成功", async () =>
      (await promise([wait(25, "a"), wait(4, "b")])) === "b");
    await test("先拒绝即失败", () =>
      rejects([wait(20, "a"), Promise.reject("b")], "b"));
    await test("普通值和可等待对象", async () =>
      (await promise([5, wait(16, 7)])) === 5 &&
      (await promise([{ then: (r) => r(11) }])) === 11);
    await test("空数组保持待定", async () =>
      (await Promise.race([
        promise([]).then(
          () => false,
          () => false,
        ),
        wait(30, true),
      ])) === true);
  } else if (exercise === "AllSettled") {
    await test("空数组", async () => same(await promise([]), []));
    await test("保持输入顺序", async () => {
      const r = await promise([wait(20, "a"), false]);
      return (
        r.length === 2 &&
        r[0].value === "a" &&
        r[1].value === false &&
        r.every((v) => v.status === "fulfilled" && !("reason" in v))
      );
    });
    await test("保留原拒绝原因", async () => {
      const err = {};
      const r = await promise([Promise.reject(err), wait(8, 2)]);
      return (
        r[0].status === "rejected" &&
        r[0].reason === err &&
        !("value" in r[0]) &&
        r[1].value === 2
      );
    });
    await test("全部拒绝仍能兑现", async () => {
      const r = await promise([wait(15, 1, true), wait(6, 2, true)]);
      return same(
        r.map((v) => v.reason),
        [1, 2],
      );
    });
  } else if (exercise === "PromiseAny") {
    await test("忽略较早的拒绝", async () =>
      (await promise([Promise.reject("x"), wait(7, "ok")])) === "ok");
    await test("首个兑现的结果", async () =>
      (await promise([wait(15, "b"), 0])) === 0);
    await test("全部拒绝的错误顺序", async () => {
      try {
        await promise([wait(18, "a", true), wait(4, "b", true)]);
      } catch (e) {
        return e instanceof AggregateError && same(e.errors, ["a", "b"]);
      }
      return false;
    });
    await test("空数组拒绝", async () => {
      try {
        await promise([]);
      } catch (e) {
        return e instanceof AggregateError && same(e.errors, []);
      }
      return false;
    });
  } else if (exercise === "Once") {
    await test("首次调用返回原结果", () => fn((x) => x)(7) === 7);
    await test("再次调用返回 undefined", () => {
      let count = 0;
      const single = fn(() => ++count);
      return single() === 1 && single() === undefined && count === 1;
    });
    await test("调用者与参数", () => {
      const target = {};
      const single = fn(function (...args) {
        return [this, ...args];
      });
      return same(single.call(target, 0, false), [target, 0, false]);
    });
    await test("重复进入", () => {
      let count = 0;
      const single = fn(() => {
        if (++count === 1) single();
      });
      single();
      return count === 1;
    });
    await test("实例互不影响", () => {
      let count = 0;
      const f = () => ++count;
      const a = fn(f),
        b = fn(f);
      a();
      a();
      b();
      b();
      return count === 2;
    });
  } else if (exercise === "CurriedAdd") {
    await test("一次传多个数", () =>
      typeof fn(5) === "function" && fn(1, 2, 3).valueOf() === 6);
    await test("多轮与多参数", () => fn(2)(1, 4)(10, 12).valueOf() === 29);
    await test("负数和零", () => fn(0, -3)(0, 1)(2).valueOf() === 0);
    await test("交替读取多条链", () => {
      const a = fn(6),
        b = fn(8, 1);
      const c = a(1);
      return (
        b.valueOf() === 9 && b(0, -2).valueOf() === 7 && c(3).valueOf() === 10
      );
    });
  } else if (exercise === "TrafficLights") {
    const sequence = (limit) =>
      timed(async (tick, flush) => {
        const log = [],
          original = console.log;
        let rejected = false;
        console.log = (color) => log.push(Date.now() + ":" + color);
        try {
          const result = fn();
          if (result instanceof Promise)
            result.catch(() => {
              rejected = true;
            });
          const samples = [
            0, 2999, 3000, 3999, 4000, 5999, 6000, 8999, 9000, 9999, 10000,
            11999, 12000, 15000,
          ];
          for (const at of samples) {
            if (at > limit) break;
            tick(at);
            await flush();
          }
          return (
            !rejected &&
            same(
              log,
              [
                "0:red",
                "3000:yellow",
                "4000:green",
                "6000:red",
                "9000:yellow",
                "10000:green",
                "12000:red",
                "15000:yellow",
              ].filter((text) => Number(text.split(":")[0]) <= limit),
            )
          );
        } finally {
          console.log = original;
        }
      });
    await test("初始状态与首个等待区间", () => sequence(2999));
    await test("黄灯与绿灯时刻", () => sequence(5999));
    await test("第二轮立即开始", () => sequence(6000));
    await test("多轮无重叠和漂移", () => sequence(15000));
  } else if (exercise === "MapLimit" || exercise === "Concurrency") {
    const batch = async (ms, limit) => {
      const started = [],
        finished = [];
      let running = 0,
        peak = 0;
      const tasks = ms.map((t, i) => async () => {
        started.push(i);
        peak = Math.max(++running, peak);
        await wait(t);
        running--;
        finished.push(i);
        return i;
      });
      const result = fn(tasks, limit);
      if (!(result instanceof Promise)) return false;
      const out = await result;
      return (
        same(
          out,
          ms.map((_, i) => i),
        ) &&
        same(started, out) &&
        finished.length === ms.length &&
        peak === Math.min(ms.length, limit)
      );
    };
    await test("并发上限与结果顺序", () => batch([25, 5, 12, 8], 2));
    await test("单并发串行", () => batch([6, 3, 8], 1));
    await test("任务少于上限", () => batch([6, 8], 5));
    await test("无任务", () => batch([], 3));
    await test("慢任务未结束时立即补位", async () => {
      const log = [];
      let done;
      const hold = new Promise((resolve) => {
        done = resolve;
      });
      const result = fn(
        [
          () => hold,
          async () => 1,
          async () => {
            log.push(2);
            return 2;
          },
        ],
        2,
      );
      await wait(10);
      const started = same(log, [2]);
      done(0);
      return started && same(await result, [0, 1, 2]);
    });
    if (exercise === "MapLimit")
      await test("失败传播", async () => {
        try {
          await fn([() => wait(6, "bad", true), () => wait(10, 1)], 2);
        } catch (x) {
          return x === "bad";
        }
        return false;
      });
  } else if (exercise === "Flatten") {
    await test("完全展开", () =>
      same(fn([1, [2, [3]], [], null]), [1, 2, 3, null]));
    await test("只展开一层", () => {
      const out = fn([0, [1, [2]]], 1);
      return (
        out.length === 3 && out[0] === 0 && out[1] === 1 && same(out[2], [2])
      );
    });
    await test("零层返回副本", () => {
      const x = [[1], 3];
      const r = fn(x, 0);
      return r !== x && same(r, x);
    });
    await test("保留原数组和引用", () => {
      const token = {};
      const x = Object.freeze([Object.freeze([token]), token]);
      return same(fn(x), [token, token]);
    });
  } else if (exercise === "Unique") {
    await test("空数组", () => same(fn([]), []));
    await test("顺序与类型", () =>
      same(fn([3, 2, "2", 3, 1, 2]), [3, 2, "2", 1]));
    await test("特殊数值", () => {
      const r = fn([NaN, NaN, 0, -0]);
      return r.length === 2 && Number.isNaN(r[0]) && r[1] === 0;
    });
    await test("对象按引用区分", () => {
      const a = {},
        b = {};
      const x = Object.freeze([a, b, a]);
      return same(fn(x), [a, b]);
    });
  } else if (exercise === "GetPath") {
    await test("多层及数字下标", () =>
      fn({ x: [{ a: 2 }] }, "x[0].a", 9) === 2);
    await test("数组路径", () =>
      fn({ x: [{ v: false }] }, ["x", 0, "v"], 9) === false);
    await test("中间层缺失", () =>
      fn({ x: null }, "x.y.z", 7) === 7 && fn(null, "a", 4) === 4);
    await test("保留空值和零", () =>
      [null, 0, false, ""].every((x) => fn({ x }, "x", 1) === x) &&
      fn({ x: undefined }, "x", 7) === 7);
  } else if (exercise === "Curry") {
    const f = (a, b, c) => [a, b, c];
    await test("逐个传入", () => same(fn(f)(1)(2)(3), [1, 2, 3]));
    await test("分组传入", () =>
      same(fn(f)(1, 2)(3), [1, 2, 3]) && same(fn(f)(1)(2, 3), [1, 2, 3]));
    await test("一次传完", () => same(fn(f)(1, 2, 3), [1, 2, 3]));
    await test("重复使用部分函数", () => {
      const h = fn(f)(4);
      return same(h(1)(2), [4, 1, 2]) && same(h(5, 6), [4, 5, 6]);
    });
  } else if (exercise === "EventEmitter") {
    await test("监听顺序和参数", () => {
      const e = new fn(),
        xs = [];
      e.on("x", (a, b) => xs.push(a + b));
      e.on("x", (a) => xs.push(a));
      e.emit("x", 2, 4);
      return same(xs, [6, 2]);
    });
    await test("移除指定监听器", () => {
      const e = new fn(),
        xs = [];
      const cb = () => xs.push(1);
      e.on("a", cb);
      e.on("a", () => xs.push(2));
      e.off("a", cb);
      e.emit("a");
      return same(xs, [2]);
    });
    await test("一次性监听与嵌套触发", () => {
      const e = new fn();
      let n = 0;
      e.once("a", () => {
        if (++n === 1) e.emit("a");
      });
      e.emit("a");
      e.emit("a");
      return n === 1;
    });
    await test("事件和实例隔离", () => {
      const a = new fn(),
        b = new fn();
      let n = 0;
      a.on("x", () => n++);
      b.emit("x");
      a.emit("y");
      a.emit("x");
      return n === 1;
    });
  } else if (exercise === "LRU") {
    await test("空缓存与普通读写", () => {
      const c = new fn(2);
      if (c.get(1) !== -1) return false;
      c.put(1, 0);
      return c.get(1) === 0;
    });
    await test("读取影响淘汰顺序", () => {
      const c = new fn(2);
      c.put(1, 1);
      c.put(2, 2);
      c.get(1);
      c.put(3, 3);
      return c.get(2) === -1 && c.get(1) === 1 && c.get(3) === 3;
    });
    await test("覆盖已有键", () => {
      const c = new fn(2);
      c.put(1, 1);
      c.put(2, 2);
      c.put(1, 4);
      c.put(3, 3);
      return c.get(1) === 4 && c.get(2) === -1;
    });
    await test("容量为一", () => {
      const c = new fn(1);
      c.put(1, 9);
      c.put(2, 3);
      return c.get(1) === -1 && c.get(2) === 3;
    });
  } else {
    throw Error("没有匹配的测试集");
  }
  return rows;
}
