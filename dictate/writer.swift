// The local model's part of a request: one `jocal write` a run (write.py has what it reads and prints).

import Foundation

/// Started while the user still speaks, so the model is loaded by the time the request is there.
final class Writer {
    private struct Work {
        let run: Run, process: Process, input: FileHandle
    }

    private struct Request: Encodable {
        let request: String, selection: String?
    }

    private struct Reply: Decodable {
        let text: String
    }

    private let jocal: URL
    private let report: (Run, Progress) -> Void
    private let queue = DispatchQueue(label: "jocal.dictate.writer", qos: .userInitiated)
    private var work: Work?   // until its reply: jocal then still stops the runtime, and is left to it

    init(_ jocal: URL, report: @escaping (Run, Progress) -> Void) {
        self.jocal = jocal
        self.report = report
    }

    func start(_ run: Run) {
        queue.async { [self] in
            let process = Process(), input = Pipe(), output = Pipe(), errors = Pipe()
            process.executableURL = jocal
            process.arguments = ["write"]
            process.standardInput = input
            process.standardOutput = output
            process.standardError = errors
            guard (try? process.run()) != nil else { return report(run, .failed("Can't run \(jocal.path)")) }
            work = Work(run: run, process: process, input: input.fileHandleForWriting)
            // Both read at once, so neither pipe fills up and blocks it.
            let why = Received(), drained = DispatchGroup()
            DispatchQueue.global().async(group: drained) { why.data = errors.fileHandleForReading.readDataToEndOfFile() }
            DispatchQueue.global().async { [self] in
                let reply = (try? JSONDecoder().decode(Reply.self, from: firstLine(of: output.fileHandleForReading)))?.text
                if reply == nil { drained.wait() }
                queue.async { [self] in
                    guard work?.process === process else { return }   // discarded
                    work = nil
                    report(run, reply.map(Progress.written) ?? .failed(reason(why.data)))
                }
            }
        }
    }

    func write(_ run: Run, _ request: String, about selection: String?) {
        queue.async { [self] in
            guard let work, work.run == run, let data = try? JSONEncoder().encode(Request(request: request, selection: selection)) else { return }
            // Not on `queue`: a long selection waits in the pipe until the model is loaded, and Esc must not wait for that.
            DispatchQueue.global().async {
                try? work.input.write(contentsOf: data)   // fails once jocal is gone, which then says why
                try? work.input.close()
            }
        }
    }

    func discard(_ run: Run) {
        queue.async { [self] in if work?.run == run { end() } }
    }

    /// For the app's own end.
    func close() { queue.sync { end() } }

    private func end() {
        work?.process.terminate()   // jocal ends its request and stops the runtime
        work = nil
    }

    private func firstLine(of file: FileHandle) -> Data {
        var line = Data()
        while !line.contains(UInt8(ascii: "\n")) {
            let more = file.availableData
            if more.isEmpty { break }
            line += more
        }
        return line
    }
}

/// What one thread reads and another uses after it.
final class Received {
    var data = Data()
}

/// Why a jocal command failed: its last line on stderr.
func reason(_ errors: Data) -> String {
    let line = String(decoding: errors, as: UTF8.self).split(separator: "\n").last.map(String.init) ?? "jocal failed"
    return line.hasPrefix("jocal: ") ? String(line.dropFirst(7)) : line
}
