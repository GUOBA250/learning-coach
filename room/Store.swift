import CryptoKit
import Darwin
import Foundation

struct Exercise: Codable {
  let id: String
  let title: String
  let signature: String
  let group: String
  let fn: String
  let description: String
  let rules: [String]
}

struct PracticeSession: Codable, Equatable {
  let version: Int
  let exercise: String
  let attempt: String
  let mode: String
  let reference: String

  init(
    exercise: String, mode: String = "practice", attempt: String = UUID().uuidString.lowercased()
  ) {
    self.version = 2
    self.exercise = exercise
    self.attempt = attempt
    self.mode = mode
    self.reference = ""
  }
}

struct PracticeEvent: Codable {
  let version: Int
  let exercise: String
  let attempt: String
  let kind: String
  let revision: String
  let first: String
  let helped: Bool
  let report: String
  let created: Int64
}

struct RoomProblem: LocalizedError {
  let reason: String
  init(_ reason: String) { self.reason = reason }
  var errorDescription: String? { reason }
}

func checksum(_ data: Data) -> String {
  SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
}

/// All mutation of the active draft is serialized with the local host.
final class PracticeStore {
  let files = FileManager.default
  let base: URL
  let exercises: [Exercise]
  let encoder = JSONEncoder()
  let decoder = JSONDecoder()
  var selected: PracticeSession?
  private var revision: String = ""
  var pointer: URL { base.appendingPathComponent("active.json") }

  init(base: URL, catalog: URL) throws {
    self.base = base.standardizedFileURL.resolvingSymlinksInPath()
    self.exercises = try decoder.decode([Exercise].self, from: Data(contentsOf: catalog))
    guard !exercises.isEmpty, Set(exercises.map { $0.id }).count == exercises.count,
      exercises.allSatisfy({
        $0.id.range(of: "^[A-Z][A-Za-z0-9]{1,39}$", options: .regularExpression) != nil
      })
    else { throw RoomProblem("无法读取题库") }
    try files.createDirectory(
      at: self.base, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
    encoder.outputFormatting = [.sortedKeys]
  }

  private func locked<T>(_ operation: () throws -> T) throws -> T {
    let path = base.appendingPathComponent("lock").path
    let fd = Darwin.open(path, O_RDWR | O_CREAT | O_NOFOLLOW | O_CLOEXEC, 0o600)
    guard fd >= 0 else { throw RoomProblem("无法取得本地存档锁") }
    defer { Darwin.close(fd) }
    guard flock(fd, LOCK_EX) == 0 else { throw RoomProblem("存档正忙，请重试") }
    defer { flock(fd, LOCK_UN) }
    return try operation()
  }

  func checked(_ url: URL) throws -> URL {
    let path = url.standardizedFileURL.path
    guard path.hasPrefix(base.path + "/"), url.resolvingSymlinksInPath().path == path,
      (try? files.destinationOfSymbolicLink(atPath: path)) == nil
    else { throw RoomProblem("存档路径异常，已停止读写") }
    return url
  }

  func folder(_ session: PracticeSession) throws -> URL {
    guard session.version == 2, exercises.contains(where: { $0.id == session.exercise }),
      ["practice", "independent"].contains(session.mode),
      session.reference.isEmpty
        || session.reference.range(of: "^[0-9a-f]{64}$", options: .regularExpression) != nil,
      let parsed = UUID(uuidString: session.attempt),
      parsed.uuidString.lowercased() == session.attempt.lowercased()
    else { throw RoomProblem("练习标识异常") }
    return try checked(
      base.appendingPathComponent(session.exercise).appendingPathComponent(session.attempt))
  }

  private func read(_ url: URL, limit: Int = 240000) throws -> Data {
    let target = try checked(url)
    let info = try target.resourceValues(forKeys: [.fileSizeKey, .isRegularFileKey])
    guard info.isRegularFile == true, let size = info.fileSize, size <= limit else {
      throw RoomProblem("文件类型或大小异常")
    }
    return try Data(contentsOf: target)
  }

  private func write(_ data: Data, _ url: URL, once: Bool = false) throws {
    let target = try checked(url)
    if once && files.fileExists(atPath: target.path) {
      guard try read(target) == data else { throw RoomProblem("历史文件冲突，已保留旧版") }
      return
    }
    try data.write(to: target, options: .atomic)
    try files.setAttributes([.posixPermissions: 0o600], ofItemAtPath: target.path)
  }

  private func stored(_ url: URL) throws -> PracticeSession {
    try decoder.decode(PracticeSession.self, from: read(url, limit: 4096))
  }

  private func current(_ exercise: String, attempt: String? = nil) throws -> PracticeSession? {
    guard exercises.contains(where: { $0.id == exercise }) else { throw RoomProblem("找不到这道题") }
    let pointer = try checked(base.appendingPathComponent(exercise + "/current"))
    if attempt == nil && !files.fileExists(atPath: pointer.path) { return nil }
    let id: String
    if let attempt {
      id = attempt
    } else {
      id = String(decoding: try read(pointer, limit: 100), as: UTF8.self)
    }
    let legacy = PracticeSession(exercise: exercise, attempt: id)
    let dir = try folder(legacy)
    let meta = dir.appendingPathComponent("session.json")
    guard files.fileExists(atPath: dir.appendingPathComponent("draft.js").path) else {
      throw RoomProblem("历史草稿不存在，已停止切换")
    }
    if !files.fileExists(atPath: meta.path) {
      // The original desktop preview kept a UUID pointer and a draft without metadata.
      guard exercise == "PromiseAll" else { throw RoomProblem("练习元数据缺失") }
      try write(encoder.encode(legacy), meta, once: true)
      return legacy
    }
    let session = try stored(meta)
    guard session.exercise == exercise && session.attempt == id else {
      throw RoomProblem("草稿与练习记录不一致")
    }
    return session
  }

  private func create(_ exercise: String, mode: String) throws -> PracticeSession {
    let session = PracticeSession(exercise: exercise, mode: mode)
    let dir = try folder(session)
    guard !files.fileExists(atPath: dir.path) else { throw RoomProblem("练习标识重复") }
    try files.createDirectory(
      at: dir, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
    try write(Data(), dir.appendingPathComponent("draft.js"), once: true)
    try write(encoder.encode(session), dir.appendingPathComponent("session.json"), once: true)
    return session
  }

  private func report(_ dir: URL, _ version: String) throws -> String {
    let path = try checked(dir.appendingPathComponent("check-" + version + ".json"))
    if !files.fileExists(atPath: path.path) { return "" }
    return String(decoding: try read(path, limit: 40000), as: UTF8.self)
  }

  private func status(_ dir: URL, _ name: String) throws -> String {
    let event = try checked(dir.appendingPathComponent(name + ".js"))
    if !files.fileExists(atPath: event.path) { return "" }
    let path = try checked(dir.appendingPathComponent("receipt-" + name + ".json"))
    if !files.fileExists(atPath: path.path) { return "queued" }
    let note = try JSONSerialization.jsonObject(with: read(path, limit: 2048)) as? [String: String]
    guard let note, let state = note["status"], ["delivered", "assessed"].contains(state),
      note["revision"] == revision, name == ((note["kind"] ?? "") + "-" + revision)
    else { throw RoomProblem("送达证据不完整") }
    return state
  }

  private func load(_ session: PracticeSession) throws -> [String: Any] {
    let dir = try folder(session)
    guard try stored(dir.appendingPathComponent("session.json")) == session else {
      throw RoomProblem("当前版本已改变")
    }
    let data = try read(dir.appendingPathComponent("draft.js"))
    guard let code = String(data: data, encoding: .utf8) else { throw RoomProblem("草稿编码无法识别") }
    let hash = checksum(data)
    let reportText = try report(dir, hash)
    try write(
      Data(session.attempt.utf8), dir.deletingLastPathComponent().appendingPathComponent("current"))
    if (try? stored(pointer)) != session { try write(encoder.encode(session), pointer) }
    selected = session
    revision = hash
    let list = try JSONSerialization.jsonObject(with: encoder.encode(exercises))
    let first = dir.appendingPathComponent("first.js")
    let names = try files.contentsOfDirectory(atPath: dir.path)
    return [
      "exercises": list, "exercise": session.exercise, "attempt": session.attempt,
      "mode": session.mode,
      "code": code, "revision": hash, "report": reportText,
      "submit": try status(dir, "submit-" + hash), "help": try status(dir, "help-" + hash),
      "helped": names.contains(where: { $0.hasPrefix("help-") && $0.hasSuffix(".js") }),
      "first": files.fileExists(atPath: first.path) ? checksum(try read(first)) : "",
    ]
  }

  private func history(_ session: PracticeSession) throws -> [[String: Any]] {
    let root = try folder(session).deletingLastPathComponent()
    let names = try files.contentsOfDirectory(atPath: root.path)
    var rows: [[String: Any]] = []
    for id in names where UUID(uuidString: id) != nil {
      let dir = try checked(root.appendingPathComponent(id))
      let draft = try checked(dir.appendingPathComponent("draft.js"))
      guard files.fileExists(atPath: draft.path) else { continue }
      let info = try draft.resourceValues(forKeys: [.fileSizeKey, .contentModificationDateKey])
      let contents = try files.contentsOfDirectory(atPath: dir.path)
      rows.append([
        "attempt": id, "bytes": info.fileSize ?? 0,
        "time": (info.contentModificationDate?.timeIntervalSince1970 ?? 0) * 1000,
        "submitted": contents.contains(where: { $0.hasPrefix("submit-") && $0.hasSuffix(".js") }),
        "helped": contents.contains(where: { $0.hasPrefix("help-") && $0.hasSuffix(".js") }),
      ])
    }
    return rows.sorted { ($0["time"] as? Double ?? 0) > ($1["time"] as? Double ?? 0) }
  }

  private func mutate(_ session: PracticeSession, kind: String, data: [String: String]) throws
    -> [String: Any]
  {
    let dir = try folder(session)
    let draft = dir.appendingPathComponent("draft.js")
    guard let code = data["code"], code.utf8.count <= 240000 else {
      throw RoomProblem("代码超过本地保存上限")
    }
    let bytes = Data(code.utf8)
    guard try stored(dir.appendingPathComponent("session.json")) == session,
      checksum(try read(draft)) == revision
    else { throw RoomProblem("磁盘草稿已改变，当前输入暂未写回") }
    let hash = checksum(bytes)
    if kind == "save" {
      if hash != revision { try write(bytes, draft) }
      revision = hash
      return ["revision": hash]
    }
    guard hash == revision, try stored(pointer) == session else {
      throw RoomProblem("题目或版本已变化，请重新核对")
    }
    if kind == "submit" && code.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
      throw RoomProblem("请先写下你的代码")
    }
    let first = dir.appendingPathComponent("first.js")
    if !files.fileExists(atPath: first.path) { try write(bytes, first, once: true) }
    let firstHash = checksum(try read(first))
    if kind == "beginTest" { return ["revision": hash, "first": firstHash] }
    if kind == "tested" {
      guard let value = data["report"], value.utf8.count <= 40000,
        let report = try JSONSerialization.jsonObject(with: Data(value.utf8)) as? [String: Any],
        report["revision"] as? String == hash, report["exercise"] as? String == session.exercise
      else { throw RoomProblem("结果与代码版本不一致") }
      try write(Data(value.utf8), dir.appendingPathComponent("check-" + hash + ".json"))
      return ["revision": hash]
    }
    let name = kind + "-" + hash
    let event = try checked(dir.appendingPathComponent("event-" + name + ".json"))
    if !files.fileExists(atPath: event.path) {
      let filesHere = try files.contentsOfDirectory(atPath: dir.path)
      let record = PracticeEvent(
        version: 2, exercise: session.exercise, attempt: session.attempt, kind: kind,
        revision: hash,
        first: firstHash,
        helped: filesHere.contains(where: { $0.hasPrefix("help-") && $0.hasSuffix(".js") }),
        report: try report(dir, hash), created: Int64(Date().timeIntervalSince1970 * 1000))
      try write(encoder.encode(record), event, once: true)
    } else {
      let existing = try decoder.decode(PracticeEvent.self, from: read(event))
      guard
        existing.attempt == session.attempt && existing.kind == kind && existing.revision == hash
          && existing.first == firstHash
      else { throw RoomProblem("历史请求与版本不符") }
    }
    try write(bytes, dir.appendingPathComponent(name + ".js"), once: true)
    return ["status": try status(dir, name), "revision": hash, "first": firstHash]
  }

  func handle(_ data: [String: String]) throws -> [String: Any] {
    try locked {
      guard let kind = data["kind"] else { throw RoomProblem("操作缺少类型") }
      if kind == "load" || kind == "refresh" {
        if files.fileExists(atPath: pointer.path) { return try load(stored(pointer)) }
        let session = try current("PromiseAll") ?? create("PromiseAll", mode: "practice")
        return try load(session)
      }
      guard let session = selected, session.attempt == data["attempt"] else {
        throw RoomProblem("请核对当前练习")
      }
      switch kind {
      case "history": return ["history": try history(session)]
      case "choose", "new", "restore":
        guard try stored(pointer) == session else { throw RoomProblem("练习已由教练切换") }
        let target = data["exercise"] ?? session.exercise
        if kind == "new" { return try load(create(session.exercise, mode: session.mode)) }
        if kind == "restore" {
          guard let old = data["target"], let restored = try current(session.exercise, attempt: old)
          else { throw RoomProblem("历史不可用") }
          return try load(restored)
        }
        return try load(current(target) ?? create(target, mode: "practice"))
      case "save", "beginTest", "tested", "submit", "help":
        return try mutate(session, kind: kind, data: data)
      default: throw RoomProblem("不支持此操作")
      }
    }
  }
}
