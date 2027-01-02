// What `jocal dictate` decides, with no macOS in it: the state machine behind the key, and the rules for the text.
// main.swift turns key events into `Event`s and carries out the `Effect`s. tests/machine_test.swift covers this file.

/// One hold of the key, from key down to its words, to the end of its card, or to nothing.
typealias Run = Int

enum Mode: Equatable {
    case dictation           // the key alone: what was said is typed
    case request             // the key with its partner: what was said tells the model what to write
}

/// What the model wrote, on the card until it is inserted, copied or closed. It is never inserted unseen.
struct Offer: Equatable {
    let run: Run, text: String
}

enum State: Equatable {
    case idle
    case armed(Run, Mode = .dictation, over: Offer? = nil)   // the key is down, maybe for a shortcut; the microphone is still off
    case listening(Run, Mode = .dictation)
    case transcribing(Run, Mode = .dictation)   // from the end of the recording until its words arrive
    case writing(Run)        // from the request's words until the model's reply
    case offering(Offer)

    var run: Run? {
        switch self {
        case .idle: return nil
        case .armed(let run, _, _), .listening(let run, _), .transcribing(let run, _), .writing(let run): return run
        case .offering(let offer): return offer.run
        }
    }
}

enum Event: Equatable {
    case triggerDown, triggerUp
    case partnerDown, partnerUp  // the key that makes it a request; down already when the trigger comes, it follows that
    case otherKey                // any other key or modifier
    case escape
    case accept, copy            // the card's Insert, or Return, and its Copy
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
    case written(String)     // the model's reply
    case failed(String)      // the microphone, the transcriber or the writer, and why
}

enum Effect: Equatable {
    case schedule(Run, Progress, after: Double)
    case startRecording(Run)
    case stopRecording(Run)
    case transcribe(Run)
    case startWriter(Run)    // the model is loaded while the user still speaks
    case noteTarget(Run)     // the app in front and the text selected in it, which the request is about
    case write(Run, String)
    case discard(Run)        // end the run's recording, transcriber or writer, delete its audio and forget its target
    case insert(String)
    case insertReply(Run, String)
    case copy(String)
    case show(Pill)
}

enum Pill: Equatable {
    case hidden, listening, transcribing, writing
    case message(String)     // shown for a moment, then hidden
    case card(String)
}

struct Machine {
    static let holdDelay = 0.2, limit = 120.0

    private(set) var state = State.idle
    private var lastRun: Run = 0

    /// Whether Esc is dictation's now, not the app's in front.
    var takesEscape: Bool {
        switch state {
        case .listening, .transcribing, .writing, .offering, .armed(_, _, over: .some): return true
        case .idle, .armed(_, _, over: nil): return false
        }
    }

    /// Whether Return is the card's now.
    var takesReturn: Bool {
        if case .offering = state { return true } else { return false }
    }

    mutating func handle(_ event: Event) -> [Effect] {
        if case .progress(let run, let progress) = event {
            return run == state.run ? advance(run, progress) : []
        }
        switch (state, event) {
        case (.idle, .triggerDown):
            return arm(over: nil)
        case (.offering(let offer), .triggerDown):
            return arm(over: offer)
        case (.idle, .copied):
            return [.show(.message("Copied. Press ⌘V to paste"))]
        case (.armed(let run, _, let offer), .partnerDown):
            state = .armed(run, .request, over: offer)
            return []
        case (.armed(_, _, let offer), .triggerUp), (.armed(_, .request, let offer), .partnerUp), (.armed(_, _, let offer), .otherKey):
            state = offer.map(State.offering) ?? .idle
            return []
        case (.armed(_, _, nil), .escape):
            state = .idle
            return []
        case (.listening(let run, .dictation), .partnerDown):
            state = .listening(run, .request)
            return [.startWriter(run)]
        case (.listening(let run, let mode), .triggerUp):
            return stop(run, mode)
        case (.listening(let run, .request), .partnerUp):
            return stop(run, .request)
        case (.listening(let run, _), .otherKey), (.listening(let run, _), .escape), (.transcribing(let run, _), .escape),
             (.writing(let run), .escape):
            return finish(run, .hidden)
        case (.offering(let offer), .escape), (.armed(_, _, let offer?), .escape):
            return finish(offer.run, .hidden)
        case (.offering(let offer), .accept):   // inserted first: the run's target is forgotten with it
            return [.insertReply(offer.run, offer.text)] + finish(offer.run, .hidden)
        case (.offering(let offer), .copy):
            return finish(offer.run, .hidden) + [.copy(offer.text)]
        default:
            return []
        }
    }

    private mutating func advance(_ run: Run, _ progress: Progress) -> [Effect] {
        switch (state, progress) {
        case (.armed(_, let mode, let offer), .held):
            let replaced = offer.map { finish($0.run, .hidden) } ?? []
            state = .listening(run, mode)
            return replaced + [.startRecording(run), .schedule(run, .limitReached, after: Self.limit)]
                + (mode == .request ? [.startWriter(run)] : [])
        case (.listening, .microphoneOn):   // not before: words spoken until then would be lost
            return [.show(.listening)]
        case (.listening(_, let mode), .limitReached):
            return stop(run, mode)
        case (.transcribing, .recorded):
            return [.transcribe(run)]
        case (.transcribing, .heardNothing):
            return finish(run, .message("Heard nothing"))
        case (.transcribing(_, let mode), .transcribed(let text)):
            // whisper turns noise into nothing, or into a lone full stop.
            guard text.contains(where: { $0.isLetter || $0.isNumber }) else { return finish(run, .message("Heard nothing")) }
            if mode == .dictation { return finish(run, .hidden) + [.insert(text)] }
            state = .writing(run)
            return [.write(run, text), .show(.writing)]
        case (.writing, .written(let text)):
            state = .offering(Offer(run: run, text: text))
            return [.show(.card(text))]
        case (.listening, .failed(let why)), (.transcribing, .failed(let why)), (.writing, .failed(let why)):
            return finish(run, .message(why))
        default:
            return []
        }
    }

    private mutating func arm(over offer: Offer?) -> [Effect] {
        lastRun += 1
        state = .armed(lastRun, over: offer)
        return [.schedule(lastRun, .held, after: Self.holdDelay)]
    }

    private mutating func stop(_ run: Run, _ mode: Mode) -> [Effect] {
        state = .transcribing(run, mode)
        return (mode == .request ? [.noteTarget(run)] : []) + [.stopRecording(run), .show(.transcribing)]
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

enum Delivery: Equatable {
    case type, paste, copy
}

/// How a reply gets into a field. Only plain text on one line is typed: a line break sent as a key can send a chat
/// message, and a tab can leave the field. In a terminal such a text isn't pasted either, as its lines can run.
func delivery(of reply: String, inTerminal: Bool) -> Delivery {
    let typable = !reply.unicodeScalars.contains {
        [.control, .lineSeparator, .paragraphSeparator].contains($0.properties.generalCategory)
    }
    return typable ? .type : inTerminal ? .copy : .paste
}
