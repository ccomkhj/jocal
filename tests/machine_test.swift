// The checks of dictate/machine.swift, compiled with it and run by tests/test_dictate_app.py. Exits 1 if any fails.

import Foundation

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

let request = "reply that Thursday works", reply = "Thursday works."
let offer = Offer(run: 1, text: reply)
let armedRequest: [Event] = [.triggerDown, .partnerDown]
let asking: [Event] = armedRequest + [held]
let heard: [Event] = asking + [.progress(1, .microphoneOn), .triggerUp, .progress(1, .recorded)]
let writing: [Event] = heard + [.progress(1, .transcribed(request))]
let offering: [Event] = writing + [.progress(1, .written(reply))]
let overOffer: [Event] = offering + [.triggerDown]   // armed(2), with run 1's card still up
let startAsking: [Effect] = [.startRecording(1), .schedule(1, .limitReached, after: 120), .startWriter(1)]
let stopAsking: [Effect] = [.noteTarget(1), .stopRecording(1), .show(.transcribing)]

let requestTransitions: [(String, [Event], Event, [Effect], State)] = [
    ("the partner first, then the key", [.partnerDown, .triggerDown], .partnerDown, [], .armed(1, .request)),
    ("the partner alone", [], .partnerDown, [], .idle),
    ("both held listen and load the model", armedRequest, held, startAsking, .listening(1, .request)),
    ("a tap of both", armedRequest, .triggerUp, [], .idle),
    ("a tap of both, the partner up first", armedRequest, .partnerUp, [], .idle),
    ("a shortcut with both", armedRequest, .otherKey, [], .idle),
    ("escape while armed for a request", armedRequest, .escape, [], .idle),
    ("dictation becomes a request", listening, .partnerDown, [.startWriter(1)], .listening(1, .request)),
    ("and is no other recording", listening + [.partnerDown], .triggerUp, stopAsking, .transcribing(1, .request)),
    ("a partner let go that was never seen down", listening, .partnerUp, [], .listening(1)),

    ("the pill waits for the microphone", asking, .progress(1, .microphoneOn), [.show(.listening)], .listening(1, .request)),
    ("the key up ends the speaking", asking, .triggerUp, stopAsking, .transcribing(1, .request)),
    ("so does the partner up", asking, .partnerUp, stopAsking, .transcribing(1, .request)),
    ("and the limit", asking, .progress(1, .limitReached), stopAsking, .transcribing(1, .request)),
    ("the other of the two up", asking + [.partnerUp], .triggerUp, [], .transcribing(1, .request)),
    ("another key while asking", asking, .otherKey, gone, .idle),
    ("escape while asking", asking, .escape, gone, .idle),
    ("no model, while still speaking", asking, .progress(1, .failed("why")), [.discard(1), .show(.message("why"))], .idle),

    ("a request is transcribed", asking + [.triggerUp], .progress(1, .recorded), [.transcribe(1)], .transcribing(1, .request)),
    ("a silent request", asking + [.triggerUp], .progress(1, .heardNothing), heardNothing, .idle),
    ("the request goes to the writer", heard, .progress(1, .transcribed(request)), [.write(1, request), .show(.writing)], .writing(1)),
    ("a request of no words", heard, .progress(1, .transcribed(".")), heardNothing, .idle),
    ("the partner after the speaking", transcribing, .partnerDown, [], .transcribing(1)),
    ("no model, while transcribing", heard, .progress(1, .failed("why")), [.discard(1), .show(.message("why"))], .idle),
    ("escape while the request is transcribed", heard, .escape, gone, .idle),

    ("the reply is shown, not inserted", writing, .progress(1, .written(reply)), [.show(.card(reply))], .offering(offer)),
    ("a failed writer", writing, .progress(1, .failed("why")), [.discard(1), .show(.message("why"))], .idle),
    ("escape while writing", writing, .escape, gone, .idle),
    ("typing while writing", writing, .otherKey, [], .writing(1)),
    ("key down while writing", writing, .triggerDown, [], .writing(1)),
    ("a reply after escape", writing + [.escape], .progress(1, .written(reply)), [], .idle),
    ("an earlier run's reply", writing + [.escape, .triggerDown, .progress(2, .held)], .progress(1, .written(reply)), [], .listening(2)),
    ("a reply to a dictation", transcribing, .progress(1, .written(reply)), [], .transcribing(1)),

    ("the card is accepted", offering, .accept, [.insertReply(1, reply)] + gone, .idle),
    ("the card is copied", offering, .copy, gone + [.copy(reply)], .idle),
    ("the card is closed", offering, .escape, gone, .idle),
    ("accepted twice", offering + [.accept], .accept, [], .idle),
    ("accepted before there is a card", writing, .accept, [], .writing(1)),
    ("typing under the card", offering, .otherKey, [], .offering(offer)),
    ("a late failure under the card", offering, .progress(1, .failed("why")), [], .offering(offer)),
    ("a tap of the partner under the card", offering, .partnerDown, [], .offering(offer)),

    ("key down under the card", offering, .triggerDown, [.schedule(2, .held, after: 0.2)], .armed(2, over: offer)),
    ("a tap leaves the card", overOffer, .triggerUp, [], .offering(offer)),
    ("a shortcut leaves the card", overOffer, .otherKey, [], .offering(offer)),
    ("a tap of both leaves the card", overOffer + [.partnerDown], .partnerUp, [], .offering(offer)),
    ("the card after a tap is still this one's", overOffer + [.triggerUp], .accept, [.insertReply(1, reply)] + gone, .idle),
    ("a tap's timer under the card", overOffer + [.triggerUp], .progress(2, .held), [], .offering(offer)),
    ("escape closes the card though the key is down", overOffer, .escape, gone, .idle),
    ("a hold replaces the card", overOffer, .progress(2, .held),
     gone + [.revise(2, reply), .startRecording(2), .schedule(2, .limitReached, after: 120)], .listening(2)),
    ("a hold of both replaces it too", overOffer + [.partnerDown], .progress(2, .held),
     gone + [.revise(2, reply), .startRecording(2), .schedule(2, .limitReached, after: 120), .startWriter(2)], .listening(2, .request)),
]

@main struct Checks {
    static func main() {
        for (name, before, event, effects, state) in transitions + requestTransitions {
            var machine = Machine()
            for earlier in before { _ = machine.handle(earlier) }
            check(name, machine.handle(event), effects)
            check("\(name): state", machine.state, state)
        }

        for (name, before, escape, enter) in [
            ("idle", [], false, false), ("armed", [.triggerDown], false, false), ("listening", listening, true, false),
            ("transcribing", transcribing, true, false), ("over", transcribing + [.escape], false, false),
            ("writing", writing, true, false), ("offering", offering, true, true), ("key down under the card", overOffer, true, false),
            ("accepted", offering + [.accept], false, false)] as [(String, [Event], Bool, Bool)] {
            var machine = Machine()
            for event in before { _ = machine.handle(event) }
            check("takes escape: \(name)", machine.takesEscape, escape)
            check("takes return: \(name)", machine.takesReturn, enter)
        }

        let quiet = (0 ..< 32000).map { Int16($0 % 2 == 0 ? 75 : -75) }   // -53 dBFS, a quiet room
        var oneWord = quiet
        for i in 16000 ..< 19200 { oneWord[i] = i % 2 == 0 ? 600 : -600 }
        check("silence", isSilence(quiet), true)
        func tone(_ level: Int16, _ tenths: Range<Int>, in samples: [Int16]) -> [Int16] {
            samples.indices.map { tenths.contains($0 / 1600) ? ($0 % 2 == 0 ? level : -level) : samples[$0] }
        }
        let stillRoom = tone(8, 0 ..< 20, in: quiet)   // -72 dBFS
        check("a still room", isSilence(stillRoom), true)
        check("a quiet voice in it", isSilence(tone(60, 5 ..< 12, in: stillRoom)), false)   // -55 dBFS
        check("a click in it", isSilence(tone(60, 5 ..< 7, in: stillRoom)), true)
        check("a whisper too faint to tell", isSilence(tone(20, 5 ..< 12, in: stillRoom)), true)
        check("a word in silence", isSilence(oneWord), false)
        check("the loudest sample there is", isSilence([Int16](repeating: .min, count: 1600)), false)
        check("too short for a word", isSilence([Int16](repeating: 9000, count: 1000)), true)
        check("no samples", isSilence([]), true)

        // Polls of the keys, and the events each must give.
        typealias Keys = (hidden: Bool, trigger: Bool, partner: Bool, other: Bool, escape: Bool)
        let none: Keys = (true, false, false, false, false), held: Keys = (true, true, false, false, false)
        let both: Keys = (true, true, true, false, false)
        for (name, polls, events) in [
            ("hold and release", [none, held, held, none], [[], [.triggerDown], [], [.triggerUp]]),
            ("both at once", [both, none], [[.triggerDown, .partnerDown], [.partnerUp, .triggerUp]]),
            ("the partner later", [held, both, held], [[.triggerDown], [.partnerDown], [.partnerUp]]),
            ("the partner first", [(true, false, true, false, false), both], [[.partnerDown], [.triggerDown, .partnerDown]]),
            ("a shortcut", [held, (true, true, false, true, false)], [[.triggerDown], [.otherKey]]),
            ("escape once", [(true, false, false, false, true), (true, false, false, false, true)], [[.escape], []]),
            ("seen keys give nothing new", [(false, true, true, true, true)], [[]]),
            ("a missed release", [(false, true, false, false, false), (false, false, false, false, false)], [[], [.triggerUp]]),
            ("polling that sees nothing", [(false, false, false, false, false)], [[]]),
        ] as [(String, [Keys], [[Event]])] {
            var watch = KeyWatch()
            check("polled: \(name)", polls.map { watch.poll(hidden: $0.hidden, trigger: $0.trigger, partner: $0.partner, other: $0.other, escape: $0.escape) }, events)
        }
        check("a short message", seconds(toRead: "Heard nothing"), 1.5)
        check("a long one stays longer", seconds(toRead: String(repeating: "x", count: 80)), 4)
        check("but not forever", seconds(toRead: String(repeating: "x", count: 900)), 6)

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

        for (text, field, terminal) in [
            ("Thursday works.", .type, .type), ("목요일 좋아요 👍 “ok”", .type, .type), ("", .type, .type),
            ("one\ntwo", .paste, .copy), ("one\r\ntwo", .paste, .copy), ("one\rtwo", .paste, .copy),
            ("one\u{2028}two", .paste, .copy), ("one\u{2029}two", .paste, .copy), ("a\tb", .paste, .copy),
            ("\u{3}", .paste, .copy)] as [(String, Delivery, Delivery)] {
            check("into a field: \(text.debugDescription)", delivery(of: text, inTerminal: false), field)
            check("into a terminal: \(text.debugDescription)", delivery(of: text, inTerminal: true), terminal)
        }

        if failures > 0 { print("\(failures) failed"); exit(1) }
        print("ok: \(transitions.count + requestTransitions.count) transitions")
    }
}
