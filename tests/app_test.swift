// The checks of dictate/writer.swift and dictate/clipboard.swift, run by tests/test_dictate_app.py with the real
// `jocal write` on the fake runtime: app_test <jocal>. Exits 1 if any fails. It never touches the user's clipboard.

import AppKit

var failures = 0

func check<T: Equatable>(_ name: String, _ got: T, _ want: T) {
    if got != want { failures += 1; print("FAIL \(name)\n  got  \(got)\n  want \(want)") }
}

/// A writer, and what it reported.
final class Watched {
    private let lock = NSCondition()
    private var reports: [String] = []
    private(set) var writer: Writer!

    init(_ jocal: String) {
        writer = Writer(URL(fileURLWithPath: jocal)) { [weak self] run, progress in
            guard let self else { return }
            lock.lock()
            reports.append("\(run) \(progress)")
            lock.broadcast()
            lock.unlock()
        }
    }

    /// The first report nobody has asked for yet, or "nothing".
    func next(within seconds: Double = 15) -> String {
        let end = Date(timeIntervalSinceNow: seconds)
        lock.lock()
        defer { lock.unlock() }
        while reports.isEmpty { if !lock.wait(until: end) { return "nothing" } }
        return reports.removeFirst()
    }
}

func children() -> String {
    let ps = Process(), out = Pipe()
    ps.executableURL = URL(fileURLWithPath: "/bin/sh")
    ps.arguments = ["-c", "ps -axo ppid=,stat=,command= | awk '$1 == \(getpid()) && !/ps -axo/'"]
    ps.standardOutput = out
    try! ps.run()
    let text = String(decoding: out.fileHandleForReading.readDataToEndOfFile(), as: UTF8.self)
    ps.waitUntilExit()
    return text
}

/// Whether the app has no child left, zombies included.
func childless(within seconds: Double = 15) -> Bool {
    let end = Date(timeIntervalSinceNow: seconds)
    while !children().isEmpty { if Date() > end { return false }; usleep(50_000) }
    return true
}

func checkWriter(_ jocal: String) {
    let watched = Watched(jocal), writer = watched.writer!
    writer.start(1)
    writer.write(1, "tell Anna \"hello\"\n안녕", about: nil)
    check("a reply", watched.next(), #"1 written("fake reply 2")"#)
    writer.discard(1)   // jocal still stops the runtime, and must not be ended while it does
    check("nothing is left running", childless(), true)

    writer.start(2)
    writer.write(1, "for another run", about: nil)
    check("another run's request is not taken", watched.next(within: 1), "nothing")
    let bystander = Process()   // as the transcriber: it must not keep the writer's input open
    bystander.executableURL = URL(fileURLWithPath: "/bin/sleep")
    bystander.arguments = ["20"]
    try! bystander.run()
    writer.write(2, "shorten", about: String(repeating: "long ", count: 10_000))
    check("a long selection", watched.next(), #"2 written("fake reply 4")"#)
    bystander.terminate()

    writer.start(3)
    writer.write(3, "shorten", about: String(repeating: "secret ", count: 100_000))
    let long = watched.next()
    check("a selection that is too long says so", long.hasPrefix(#"3 failed("the selected text is too long"#), true)

    writer.start(4)
    writer.write(4, "shorten", about: String(repeating: "secret ", count: 100_000))   // more than the pipe holds
    let asked = Date()
    writer.discard(4)
    writer.close()
    check("esc does not wait for the model", Date().timeIntervalSince(asked) < 1, true)
    check("a discarded run reports nothing", watched.next(within: 1), "nothing")
    check("and ends", childless(), true)

    let broken = Watched("/usr/bin/false")
    broken.writer.start(5)
    usleep(300_000)
    broken.writer.write(5, "hi", about: String(repeating: "secret ", count: 100_000))
    check("a writer that is gone", broken.next(), #"5 failed("jocal failed")"#)
    let missing = Watched("/nonexistent/jocal")
    missing.writer.start(6)
    check("no jocal", missing.next(), #"6 failed("Can\'t run /nonexistent/jocal")"#)
}

func checkClipboard() {
    let board = NSPasteboard.withUniqueName()
    defer { board.releaseGlobally() }
    let rich = NSPasteboardItem(), second = NSPasteboardItem()
    rich.setString("before", forType: .string)
    rich.setData(Data([1, 2, 3]), forType: .png)
    second.setString("another", forType: .string)
    board.clearContents()
    board.writeObjects([rich, second])

    let putBack = board.lend("one\ntwo")
    check("lent", board.string(forType: .string), "one\ntwo")
    check("marked as passing", board.types?.contains(NSPasteboard.PasteboardType("org.nspasteboard.TransientType")), true)
    putBack()
    check("put back", board.pasteboardItems?.map { $0.string(forType: .string) }, ["before", "another"])
    check("with every type", board.pasteboardItems?.first?.data(forType: .png), Data([1, 2, 3]))

    let late = board.lend("one\ntwo")
    board.copy("copied meanwhile")
    late()
    check("marked as not to be kept", board.types?.contains(NSPasteboard.PasteboardType("org.nspasteboard.ConcealedType")), true)
    check("what was copied meanwhile stays", board.string(forType: .string), "copied meanwhile")

    board.clearContents()
    board.lend("one\ntwo")()
    check("nothing before, nothing after", board.pasteboardItems?.count, 0)
}

@main struct Checks {
    static func main() {
        signal(SIGPIPE) { _ in }   // as the app does
        checkWriter(CommandLine.arguments[1])
        checkClipboard()
        if failures > 0 { print("\(failures) failed"); exit(1) }
        print("ok")
    }
}
