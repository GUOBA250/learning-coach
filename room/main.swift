import Cocoa
import WebKit

final class Room: NSObject, WKScriptMessageHandlerWithReply, WKNavigationDelegate {
  let store: PracticeStore
  let index: URL
  weak var web: WKWebView?
  var watch: DispatchSourceFileSystemObject?
  var lastLoaded = false
  init(_ store: PracticeStore, _ index: URL) {
    self.store = store
    self.index = index
  }
  func userContentController(
    _ userContentController: WKUserContentController, didReceive message: WKScriptMessage,
    replyHandler: @escaping (Any?, String?) -> Void
  ) {
    guard message.frameInfo.isMainFrame, message.webView === web, message.webView?.url == index,
      let data = message.body as? [String: String], data.count <= 8
    else {
      replyHandler(nil, "无效的本机请求")
      return
    }
    do {
      let result = try store.handle(data)
      replyHandler(result, nil)
    } catch let problem as RoomProblem {
      replyHandler(nil, problem.reason)
    } catch {
      replyHandler(nil, "文件读写异常，已保留当前编辑内容")
    }
  }
  func webView(
    _ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
    decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
  ) {
    decisionHandler(
      action.request.url == index && action.targetFrame?.isMainFrame == true ? .allow : .cancel)
  }
  func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
    lastLoaded = true
  }
  func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
    lastLoaded = false
    webView.reload()
  }
  func refreshIfNeeded() {
    guard lastLoaded, let selected = store.selected,
      let data = try? Data(contentsOf: store.pointer),
      let current = try? JSONDecoder().decode(PracticeSession.self, from: data),
      current != selected
    else { return }
    web?.evaluateJavaScript("window.refreshPractice?.()")
  }
  func watchSelection() {
    let fd = Darwin.open(store.base.path, O_EVTONLY | O_CLOEXEC)
    guard fd >= 0 else { return }
    let source = DispatchSource.makeFileSystemObjectSource(
      fileDescriptor: fd, eventMask: [.write, .rename], queue: .main)
    source.setEventHandler { [weak self] in self?.refreshIfNeeded() }
    source.setCancelHandler { Darwin.close(fd) }
    source.resume()
    watch = source
  }
}

final class WindowHandler: NSObject, NSApplicationDelegate, NSWindowDelegate {
  var window: NSWindow?
  weak var room: Room?
  func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool
  {
    if !flag { window?.makeKeyAndOrderFront(nil) }
    return true
  }
  func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
  func applicationDidBecomeActive(_ notification: Notification) {
    room?.web?.evaluateJavaScript("window.refreshPractice?.()")
  }
  @objc func systemWoke(_ notification: Notification) {
    room?.web?.evaluateJavaScript("window.resumePractice?.()")
  }
}

let app = NSApplication.shared
let handler = WindowHandler()
app.delegate = handler
let args = CommandLine.arguments
let fm = FileManager.default
let base: URL
#if SMOKE
  if let location = ProcessInfo.processInfo.environment["ROOM_SMOKE_ROOT"] {
    base = URL(fileURLWithPath: location, isDirectory: true)
  } else {
    base = fm.temporaryDirectory.appendingPathComponent(UUID().uuidString)
  }
  app.setActivationPolicy(.prohibited)
#else
  if let i = args.firstIndex(of: "--practice-root"), i + 1 < args.count, args[i + 1].hasPrefix("/")
  {
    base = URL(fileURLWithPath: args[i + 1], isDirectory: true)
  } else {
    base = fm.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
      .appendingPathComponent("LearningCoach/Practice")
  }
  app.setActivationPolicy(.regular)
#endif
guard let index = Bundle.main.url(forResource: "index", withExtension: "html"),
  let catalog = Bundle.main.url(forResource: "exercises", withExtension: "json"),
  let store = try? PracticeStore(base: base, catalog: catalog)
else {
  fputs("CoachRoom: cannot open the local practice store.\n", stderr)
  exit(1)
}
let room = Room(store, index)
handler.room = room
NSWorkspace.shared.notificationCenter.addObserver(
  handler, selector: #selector(WindowHandler.systemWoke(_:)),
  name: NSWorkspace.didWakeNotification, object: nil)
let config = WKWebViewConfiguration()
config.websiteDataStore = WKWebsiteDataStore.nonPersistent()
config.preferences.javaScriptCanOpenWindowsAutomatically = false
config.userContentController.addScriptMessageHandler(room, contentWorld: .page, name: "room")
let web = WKWebView(frame: NSRect(x: 0, y: 0, width: 1100, height: 744), configuration: config)
room.web = web
web.navigationDelegate = room
web.allowsBackForwardNavigationGestures = false
let window = NSWindow(
  contentRect: NSRect(x: 0, y: 0, width: 1100, height: 744),
  styleMask: [.titled, .closable, .resizable, .miniaturizable], backing: .buffered, defer: false)
handler.window = window
window.delegate = handler
window.isReleasedWhenClosed = false
let menu = NSMenu()
let item = NSMenuItem()
menu.addItem(item)
let appMenu = NSMenu()
item.submenu = appMenu
appMenu.addItem(
  withTitle: "退出练习室", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
let edit = NSMenuItem()
menu.addItem(edit)
let editMenu = NSMenu(title: "编辑")
edit.submenu = editMenu
for (name, key, action) in [
  ("撤销", "z", "undo:"), ("剪切", "x", "cut:"), ("复制", "c", "copy:"), ("粘贴", "v", "paste:"),
  ("全选", "a", "selectAll:"),
] {
  editMenu.addItem(withTitle: name, action: NSSelectorFromString(action), keyEquivalent: key)
}
app.mainMenu = menu
window.title = "Learning Coach · 练习室"
window.minSize = NSSize(width: 760, height: 570)
window.contentView = web
window.center()
room.watchSelection()
#if SMOKE
  smoke(web: web, store: store)
#else
  window.makeKeyAndOrderFront(nil)
#endif
web.loadFileURL(index, allowingReadAccessTo: index.deletingLastPathComponent())
app.run()
