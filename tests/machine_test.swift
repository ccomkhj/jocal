// The checks of dictate/machine.swift, compiled with it and run by tests/test_dictate_app.py. Exits 1 if any fails.

var failures = 0

func check<T: Equatable>(_ name: String, _ got: T, _ want: T) {
    if got != want { failures += 1; print("FAIL \(name)\n  got  \(got)\n  want \(want)") }
}

let words = "Call Anna."
let held = Event.progress(1, .held)
let listening: [Event] = [.triggerDown, held]
let transcribing: [Event] = listening + [.progress(1, .microphoneOn), .triggerUp]
let secondRun: [Event] = [.triggerDown, .triggerUp, .triggerDown]   // armed(2), with run 1's timer still out
let heardNothing: [Effect] = [.discard(1), .show(.message("Heard nothing"))]
let gone: [Effect] = [.discard(1), .show(.hidden)]

// What happened before, the event, the effects it must have, the state it must leave.
let transitions: [(String, [Event], Event, [Effect], State)] = [
    ("key down arms", [], .triggerDown, [.schedule(1, .held, after: 0.2)], .armed(1)),
    ("key up in idle", [], .triggerUp, [], .idle),
    ("other key in idle", [], .otherKey, [], .idle),
    ("escape in idle", [], .escape, [], .idle),

    ("a tap does nothing", [.triggerDown], .triggerUp, [], .idle),
    ("a shortcut does nothing", [.triggerDown], .otherKey, [], .idle),
    ("escape while armed", [.triggerDown], .escape, [], .idle),
    ("a hold listens", [.triggerDown], held, [.startRecording(1), .schedule(1, .limitReached, after: 120)], .listening(1)),

    ("the pill waits for the microphone", listening, .progress(1, .microphoneOn), [.show(.listening)], .listening(1)),
    ("a slow shortcut is discarded", listening, .otherKey, gone, .idle),
    ("escape while listening", listening, .escape, gone, .idle),
    ("release transcribes", listening, .triggerUp, [.stopRecording(1), .show(.transcribing)], .transcribing(1)),
    ("the limit transcribes", listening, .progress(1, .limitReached), [.stopRecording(1), .show(.transcribing)], .transcribing(1)),
    ("no microphone", listening, .progress(1, .failed("No microphone")), [.discard(1), .show(.message("No microphone"))], .idle),

    ("sound is transcribed", transcribing, .progress(1, .recorded), [.transcribe(1)], .transcribing(1)),
    ("silence is not", transcribing, .progress(1, .heardNothing), heardNothing, .idle),
    ("words are inserted", transcribing, .progress(1, .transcribed(words)), gone + [.insert(words)], .idle),
    ("no words", transcribing, .progress(1, .transcribed("")), heardNothing, .idle),
    ("a lone full stop", transcribing, .progress(1, .transcribed(".")), heardNothing, .idle),
    ("words without Latin letters", transcribing, .progress(1, .transcribed("네")), gone + [.insert("네")], .idle),
    ("escape kills the transcriber", transcribing, .escape, gone, .idle),
    ("a failed transcriber", transcribing, .progress(1, .failed("why")), [.discard(1), .show(.message("why"))], .idle),
    ("key down while transcribing", transcribing, .triggerDown, [], .transcribing(1)),
    ("key up while transcribing", transcribing, .triggerUp, [], .transcribing(1)),
    ("typing while transcribing", transcribing, .otherKey, [], .transcribing(1)),
    ("the limit after release", transcribing, .progress(1, .limitReached), [], .transcribing(1)),
    ("the microphone after release", transcribing, .progress(1, .microphoneOn), [], .transcribing(1)),

    ("words after escape", transcribing + [.escape], .progress(1, .transcribed(words)), [], .idle),
    ("a recording after escape", transcribing + [.escape], .progress(1, .recorded), [], .idle),
    ("a timer after a tap", [.triggerDown, .triggerUp], held, [], .idle),
    ("an earlier run's timer", secondRun, held, [], .armed(2)),
    ("an earlier run's limit", secondRun + [.progress(2, .held)], .progress(1, .limitReached), [], .listening(2)),
    ("an earlier run's words", secondRun + [.progress(2, .held), .triggerUp], .progress(1, .transcribed(words)), [], .transcribing(2)),
    ("an earlier run's failure", secondRun + [.progress(2, .held)], .progress(1, .failed("why")), [], .listening(2)),

    ("copied", [], .copied, [.show(.message("Copied. Press ⌘V to paste"))], .idle),
    ("copied, but a new run has the pill", [.triggerDown, held], .copied, [], .listening(1)),
]

@main struct Checks {
    static func main() {
        for (name, before, event, effects, state) in transitions {
            var machine = Machine()
            for earlier in before { _ = machine.handle(earlier) }
            check(name, machine.handle(event), effects)
            check("\(name): state", machine.state, state)
        }

        for (name, before, takes) in [("idle", [], false), ("armed", [.triggerDown], false),
                                      ("listening", listening, true), ("transcribing", transcribing, true),
                                      ("over", transcribing + [.escape], false)] as [(String, [Event], Bool)] {
            var machine = Machine()
            for event in before { _ = machine.handle(event) }
            check("takes escape: \(name)", machine.takesEscape, takes)
        }

        let quiet = (0 ..< 32000).map { Int16($0 % 2 == 0 ? 75 : -75) }   // -53 dBFS, a quiet room
        var oneWord = quiet
        for i in 16000 ..< 19200 { oneWord[i] = i % 2 == 0 ? 600 : -600 }
        check("silence", isSilence(quiet), true)
        check("a word in silence", isSilence(oneWord), false)
        check("the loudest sample there is", isSilence([Int16](repeating: .min, count: 1600)), false)
        check("too short for a word", isSilence([Int16](repeating: 9000, count: 1000)), true)
        check("no samples", isSilence([]), true)

        let family = "👨‍👩‍👧‍👦"   // one character, 11 UTF-16 units
        let long = "e" + String(repeating: "\u{1F3FD}\u{0301}", count: 15)
        for text in ["short", String(repeating: "abcdefghi ", count: 9), String(repeating: family, count: 3),
                     "x" + String(repeating: "👍", count: 21), long, "안녕하세요 여러분, 만나서 정말 반갑습니다 오늘은"] {
            let pieces = keystrokes(text)
            check("typed whole: \(text)", pieces.joined(), text)
            check("at most 20 units: \(text)", pieces.allSatisfy { 1 ... 20 ~= $0.utf16.count }, true)
        }
        check("emoji stay whole", keystrokes(family + family), [family, family])
        check("nothing to type", keystrokes(""), [])

        for (previous, space) in [("a", true), (".", true), (")", true), ("”", true), ("👍", true), ("한", true),
                                  (" ", false), ("\n", false), ("\u{00a0}", false), ("(", false), ("[", false),
                                  ("“", false), ("„", false), ("\"", false), ("\u{200b}", false)] as [(Character, Bool)] {
            check("space after \(previous.debugDescription)", needsSpace(after: previous), space)
        }

        if failures > 0 { fatalError("\(failures) failed") }
        print("ok: \(transitions.count) transitions")
    }
}
