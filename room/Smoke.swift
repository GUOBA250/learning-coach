#if SMOKE
  import Cocoa
  import WebKit

  /// Drive the real, hidden WebKit view against a temporary exercise directory.
  func smoke(web: WKWebView, store: PracticeStore) {
    let env = ProcessInfo.processInfo.environment
    let stage = env["ROOM_SMOKE_STAGE"] ?? "fresh"
    func fail(_ text: String) -> Never {
      fputs("Desktop check failed: \(text)\n", stderr)
      exit(2)
    }
    func snapshot(_ name: String, _ done: @escaping () -> Void) {
      guard let destination = env["ROOM_PREVIEW"] else {
        done()
        return
      }
      let config = WKSnapshotConfiguration()
      config.afterScreenUpdates = false
      web.takeSnapshot(with: config) { image, err in
        guard let bytes = image?.tiffRepresentation,
          let png = NSBitmapImageRep(data: bytes)?.representation(using: .png, properties: [:])
        else { fail("snapshot \(String(describing:err))") }
        do {
          try png.write(to: URL(fileURLWithPath: destination).appendingPathComponent(name + ".png"))
        } catch { fail("cannot write preview") }
        done()
      }
    }
    func js(_ text: String, _ done: @escaping (String) -> Void) {
      let script = #"""
        const q=s=>document.querySelector(s), all=s=>[...document.querySelectorAll(s)];
        const delay=n=>new Promise(r=>setTimeout(r,n));
        async function until(cond,msg,limit=8000){
          const start=performance.now();
          while(!cond()){
            if(performance.now()-start>limit)return Promise.reject(msg+" | "+document.body.innerText.slice(-230));
            await delay(40);
          }
        }
        const click=sel=>{const el=q(sel);if(!el||el.disabled)throw Error("unavailable "+sel);el.click()};
        const write=value=>{
          const field=q("textarea");field.value=value;field.dispatchEvent(new Event("input",{bubbles:true}));
        };
        const command=value=>{
          const field=q("input");field.value=value;field.dispatchEvent(new Event("input",{bubbles:true}));
          field.dispatchEvent(new KeyboardEvent("keydown",{key:"Enter",bubbles:true}));
        };
        const saved=()=>until(()=>q(".save")?.textContent.includes("本机已保存"),"draft");
        const choose=async (id)=>{
          click("#pick");await until(()=>q('[data-id="'+id+'"]'),"list");click('[data-id="'+id+'"]');
        };
        await until(()=>q("textarea")&&!q("textarea").readOnly,"startup");
        """# + "\n" + text
      web.callAsyncJavaScript(script, arguments: [:], in: nil, in: .page) { result in
        switch result {
        case .failure(let err): fail("\(err)")
        case .success(let value):
          guard let text = value as? String else { fail("no desktop response") }
          print(text)
          done(text)
        }
      }
    }

    func start() {
      if stage == "restart" {
        js(
          #"""
          if(!q("h1").innerText.includes("防抖") || !q("textarea").value.includes("function debounce"))throw Error("lost reopened draft");
          if(all(".case.pass").length!==5)throw Error("lost test report");
          command("提交代码");
          await until(()=>q(".note")?.innerText.includes("待核对"),"typed submit");
          return "Restart: code, tests and typed submission preserved";
          """#
        ) { _ in exit(0) }
        return
      }
      if stage == "host" {
        js(
          #"""
          if(!q("h1").innerText.includes("节流") || !q(".privacy").innerText.includes("闭卷") || q("textarea").value!=="")throw Error("host task mismatch");
          write("function throttle(fn, wait) {\n  let last = -Infinity;\n  return function(...args) {\n    if (Date.now() - last >= wait) {\n      last = Date.now();\n      return fn.apply(this, args);\n    }\n  };\n}");
          await delay(100);await saved();click("#run");
          await until(()=>all(".case.pass").length===5,"throttle");
          click("#submit");
          await until(()=>q(".note")?.innerText.includes("待核对"),"host submit");
          return "Host preparation: blank independent attempt, 5 checks and local submit";
          """#
        ) { _ in exit(0) }
        return
      }
      js(
        #"""
        if(q("textarea").value!=="" || !q("h1").innerText.includes("Promise.all"))throw Error("no blank draft");
        if(!q("#submit").disabled)throw Error("blank submit");
        return "Blank draft ready";
        """#
      ) { _ in
        snapshot("room-blank") {
          js(
            #"""
            const code=[
              "function myPromiseAll(items) {",
              "  return new Promise((resolve, reject) => {",
              "    const values = [];",
              "    let left = items.length;",
              "    if (!left) resolve(values);",
              "",
              "    Array.from(items).forEach((item, i) => {",
              "      Promise.resolve(item).then(value => {",
              "        values[i] = value;",
              "        if (--left === 0) resolve(values);",
              "      }, reject);",
              "    });",
              "  });",
              "}"
            ].join("\n");
            write(code);await delay(80);await saved();
            q("textarea").dispatchEvent(new KeyboardEvent("keydown",{key:"Enter",metaKey:true,bubbles:true}));
            await until(()=>all(".case.pass").length===8,"Promise.all");
            return "Promise.all: 8 checks, keyboard shortcut, local-only first answer";
            """#
          ) { _ in
            snapshot("room-code") {
              js(
                #"""
                click("#help");await until(()=>q(".note")?.innerText.includes("求助"),"queued help");
                click("#submit");await until(()=>q(".note")?.innerText.includes("待核对"),"queued submit");
                command("我写好了");await delay(120);
                click("#new");await until(()=>q("textarea").value==="","new attempt");
                if(all(".case").length)throw Error("stale report");
                write("function myPromiseAll() { return Promise.resolve([]) }");await delay(80);await saved();
                click("#run");await until(()=>all(".case.failed").length>0,"negative control");
                write("function myPromiseAll() { while (true) {} }");await delay(80);await saved();click("#run");
                await until(()=>q("#run").textContent.includes("停止测试"),"cancel available");
                await delay(120);click("#run");
                await until(()=>q(".note")?.innerText.includes("已停止自测"),"cancel worker");
                if(!q("textarea").value.includes("while (true)")||all(".case").length)throw Error("lost cancelled draft");
                click("#run");await delay(200);
                const realNow=Date.now;
                try {
                  Date.now=()=>realNow()+7200000;
                  window.resumePractice();
                } finally {Date.now=realNow}
                await until(()=>q("output")?.innerText.includes("超时"),"suspended worker",2000);
                click("#run");await until(()=>!q(".errorText"),"cleared earlier timeout");
                await until(()=>q("output")?.innerText.includes("超时"),"worker termination",10000);
                write("function broken(");await delay(80);await saved();click("#run");
                await until(()=>q(".errorText"),"syntax error");
                write("const tag = '<img src=x>';");await delay(80);await saved();
                if(q(".syntax img")||all(".case").length)throw Error("unsafe display or stale checks");
                click("#history");await until(()=>all(".past button").length===2,"saved history");
                all(".past button").find(x=>!x.classList.contains("active")).click();
                await until(()=>q("textarea").value.includes("Array.from")&&all(".case.pass").length===8,"restore history");
                await choose("TrafficLights");
                await until(()=>q("h1")?.innerText.includes("交通灯")&&q("textarea").value==="","timer problem");
                write("async function cycle(){while(true){for(const [key,ms] of [['red',3000],['yellow',1000],['green',2000]]) {console.log(key);await new Promise(resolve=>setTimeout(resolve,ms))}}}");
                await delay(100);await saved();click("#run");
                await until(()=>all(".case.pass").length===4,"async virtual timers",7000);
                await choose("Debounce");
                await until(()=>q("h1")?.innerText.includes("防抖")&&q("textarea").value==="","exercise switch");
                write("function debounce(fn, wait) {\n  let timer;\n  return function (...args) {\n    clearTimeout(timer);\n    timer = setTimeout(() => fn.apply(this, args), wait);\n  };\n}");
                await delay(100);await saved();command("运行测试");await until(()=>all(".case.pass").length===5,"debounce");
                return "Queue dedup, history, syntax error, failed checks, cancel, simulated wake, timeout, escaped tags, switch, debounce: OK";
                """#
              ) { _ in
                web.setFrameSize(NSSize(width: 770, height: 570))
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) {
                  snapshot("room-compact") { exit(0) }
                }
              }
            }
          }
        }
      }
    }
    DispatchQueue.main.asyncAfter(deadline: .now() + 1.1, execute: start)
    DispatchQueue.main.asyncAfter(deadline: .now() + 38) { fail("desktop unresponsive") }
  }
#endif
