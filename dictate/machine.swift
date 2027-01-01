// What `jocal dictate` decides, with no macOS in it: the state machine behind the key, and the rules for the text.
// main.swift turns key events into `Event`s and carries out the `Effect`s. tests/machine_test.swift covers this file.

/// One hold of the key, from key down to its words or to nothing.
typealias Run = Int

enum State: Equatable {
    case idle
    case armed(Run)          // the key is down, maybe for a shortcut; the microphone is still off
    case listening(Run)
    case transcribing(Run)   // from the end of the recording until its words arrive

    var run: Run? {
        switch self {
        case .idle: return nil
        case .armed(let run), .listening(let run), .transcribing(let run): return run
        }
    }
}

enum Event: Equatable {
    case triggerDown, triggerUp
    case otherKey                // any other key or modifier
    case escape
    case progress(Run, Progress) // a timer or a result; ignored once its run is over
    case copied                  // the words could not be typed and are on the clipboard
}

enum Progress: Equatable {
    case held                // the key has been down too long for a shortcut
    case microphoneOn
    case limitReached
    case recorded            // the recording is finished and holds sound
    case heardNothing        // the recording is finished and is silence
    case transcribed(String)
    case failed(String)      // the microphone or the transcriber, and why
}

enum Effect: Equatable {
    case schedule(Run, Progress, after: Double)
    case startRecording(Run)
    case stopRecording(Run)
    case transcribe(Run)
    case discard(Run)        // end the run's recording or transcriber, and delete its audio
    case insert(String)
    case show(Pill)
}

enum Pill: Equatable {
    case hidden, listening, transcribing
    case message(String)     // shown for a moment, then hidden
}

struct Machine {
    static let holdDelay = 0.2, limit = 120.0

    private(set) var state = State.idle
    private var lastRun: Run = 0

    /// Whether Esc is dictation's now, not the app's in front.
    var takesEscape: Bool {
        switch state {
        case .listening, .transcribing: return true
        case .idle, .armed: return false
        }
    }

    mutating func handle(_ event: Event) -> [Effect] {
        if case .progress(let run, let progress) = event {
            return run == state.run ? advance(run, progress) : []
        }
        switch (state, event) {
        case (.idle, .triggerDown):
            lastRun += 1
            state = .armed(lastRun)
            return [.schedule(lastRun, .held, after: Self.holdDelay)]
        case (.idle, .copied):
            return [.show(.message("Copied. Press ⌘V to paste"))]
        case (.armed, .triggerUp), (.armed, .otherKey), (.armed, .escape):
            state = .idle
            return []
        case (.listening(let run), .triggerUp):
            return stop(run)
        case (.listening(let run), .otherKey), (.listening(let run), .escape), (.transcribing(let run), .escape):
            return finish(run, .hidden)
        default:
            return []
        }
    }

    private mutating func advance(_ run: Run, _ progress: Progress) -> [Effect] {
        switch (state, progress) {
        case (.armed, .held):
            state = .listening(run)
            return [.startRecording(run), .schedule(run, .limitReached, after: Self.limit)]
        case (.listening, .microphoneOn):   // not before: words spoken until then would be lost
            return [.show(.listening)]
        case (.listening, .limitReached):
            return stop(run)
        case (.transcribing, .recorded):
            return [.transcribe(run)]
        case (.transcribing, .heardNothing):
            return finish(run, .message("Heard nothing"))
        case (.transcribing, .transcribed(let text)):
            // whisper turns noise into nothing, or into a lone full stop.
            guard text.contains(where: { $0.isLetter || $0.isNumber }) else { return finish(run, .message("Heard nothing")) }
            return finish(run, .hidden) + [.insert(text)]
        case (.listening, .failed(let why)), (.transcribing, .failed(let why)):
            return finish(run, .message(why))
        default:
            return []
        }
    }

    private mutating func stop(_ run: Run) -> [Effect] {
        state = .transcribing(run)
        return [.stopRecording(run), .show(.transcribing)]
    }

    private mutating func finish(_ run: Run, _ pill: Pill) -> [Effect] {
        state = .idle
        return [.discard(run), .show(pill)]
    }
}

/// Whether 16 kHz samples hold no speech: no tenth of a second in them is louder than -50 dBFS. whisper makes words up
/// from silence ("you"), so a recording like that never reaches it.
func isSilence(_ samples: [Int16]) -> Bool {
    let window = 1600, threshold = 104.0   // 32768 * 10^(-50/20)
    return !stride(from: 0, to: samples.count - window + 1, by: window).contains { start in
        let power = samples[start ..< start + window].reduce(0.0) { $0 + Double($1) * Double($1) } / Double(window)
        return power > threshold * threshold
    }
}

/// `text` in pieces of at most 20 UTF-16 units, all that one key event carries. An emoji or an accented letter stays
/// whole unless it is longer than that by itself.
func keystrokes(_ text: String) -> [String] {
    let limit = 20
    var pieces = [""]
    func add(_ part: String) {
        if pieces[pieces.count - 1].utf16.count + part.utf16.count > limit { pieces.append("") }
        pieces[pieces.count - 1] += part
    }
    for character in text {
        if character.utf16.count <= limit { add(String(character)) }
        else { character.unicodeScalars.forEach { add(String($0)) } }
    }
    return pieces.filter { !$0.isEmpty }
}

/// Whether dictated words need a space after `previous`, the character before the cursor.
func needsSpace(after previous: Character) -> Bool {
    if previous.isWhitespace || previous == "\"" || previous == "'" { return false }
    switch previous.unicodeScalars.first!.properties.generalCategory {
    case .openPunctuation, .initialPunctuation: return false
    case .format: return false   // the invisible character some web editors keep in an empty field
    default: return true
    }
}
