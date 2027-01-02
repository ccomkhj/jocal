// The app behind `jocal dictate`: hold the key, speak, let go, and the words are typed at the cursor. Held with its
// partner key, the words are a request to the local model, whose reply is shown first.
// machine.swift decides; this file is the keyboard, the microphone, the transcriber and the text field. The model is in
// writer.swift, the pill and the card in screen.swift.
//   --key <right-command|right-option|right-control> --never "<bundle id> ..."
//   --always "<bundle id> ..." --jocal <path>, with JOCAL_STATE set
// It keeps nothing: the audio is deleted after each run, and no key and no word is ever logged.

import AppKit
import AVFoundation
import Carbon.HIToolbox
import IOKit.hidsystem

enum TriggerKey: String {
    case rightCommand = "right-command", rightOption = "right-option", rightControl = "right-control"

    var code: Int {
        switch self {
        case .rightCommand: return kVK_RightCommand
        case .rightOption: return kVK_RightOption
        case .rightControl: return kVK_RightControl
        }
    }

    /// The bit that is set while this key is down; the usual ⌘, ⌥ and ⌃ flags don't tell right from left.
    var flag: UInt64 {
        switch self {
        case .rightCommand: return UInt64(NX_DEVICERCMDKEYMASK)
        case .rightOption: return UInt64(NX_DEVICERALTKEYMASK)
        case .rightControl: return UInt64(NX_DEVICERCTLKEYMASK)
        }
    }

    /// The key that makes it a request when both are held.
    var partner: TriggerKey { self == .rightOption ? .rightCommand : .rightOption }

    var name: String {
        switch self {
        case .rightCommand: return "right ⌘"
        case .rightOption: return "right ⌥"
        case .rightControl: return "right ⌃"
        }
    }
}

struct Settings {
    let key: TriggerKey
    let never: Set<String>   // bundle ids, as in `always`
    let always: Set<String>  // typed into without a text field to be seen, as terminals often show none
    let jocal: URL
    let audio: URL           // the folder recordings live in until they are transcribed

    /// nil unless `jocal dictate` started the app: it is what passes all of these.
    init?(_ arguments: [String], _ environment: [String: String]) {
        var options: [String: String] = [:]
        for i in stride(from: 1, to: arguments.count - 1, by: 2) { options[arguments[i]] = arguments[i + 1] }
        guard let key = options["--key"].flatMap(TriggerKey.init), let never = options["--never"], let always = options["--always"],
              let jocal = options["--jocal"], let state = environment["JOCAL_STATE"] else { return nil }
        self.key = key
        self.never = Set(never.split(separator: " ").map(String.init))
        self.always = Set(always.split(separator: " ").map(String.init))
        self.jocal = URL(fileURLWithPath: jocal)
        audio = URL(fileURLWithPath: state).appendingPathComponent("dictate")
    }
}

/// A run's audio, from the microphone to its words. All of it happens on `queue`: the keyboard never waits for it.
final class Speech {
    private let settings: Settings
    private let report: (Run, Progress) -> Void
    private let queue = DispatchQueue(label: "jocal.dictate.speech", qos: .userInitiated)
    private var recorder: AVAudioRecorder?
    private var transcriber: Process?

    init(_ settings: Settings, report: @escaping (Run, Progress) -> Void) {
        self.settings = settings
        self.report = report
        queue.async { self.deleteAll() }   // what a crash left behind
    }

    func record(_ run: Run) {
        queue.async { [self] in
            guard AVCaptureDevice.authorizationStatus(for: .audio) == .authorized else {
                return report(run, .failed("No microphone access (see the menu bar)"))
            }
            recorder = try? AVAudioRecorder(url: file(run), settings: [
                AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: 16000, AVNumberOfChannelsKey: 1,
                AVLinearPCMBitDepthKey: 16, AVLinearPCMIsFloatKey: false, AVLinearPCMIsBigEndianKey: false])
            report(run, recorder?.record() == true ? .microphoneOn : .failed("The microphone did not start"))
        }
    }

    func stop(_ run: Run) {
        queue.async { [self] in
            recorder?.stop()
            recorder = nil
            guard let samples = samples(file(run)) else { return report(run, .failed("The recording can't be read")) }
            report(run, isSilence(samples) ? .heardNothing : .recorded)
        }
    }

    func transcribe(_ run: Run) {
        queue.async { [self] in
            let process = Process(), words = Pipe(), errors = Pipe()
            process.executableURL = settings.jocal
            process.arguments = ["transcribe", file(run).path]
            process.standardInput = FileHandle.nullDevice
            process.standardOutput = words
            process.standardError = errors
            guard (try? process.run()) != nil else { return report(run, .failed("Can't run \(settings.jocal.path)")) }
            transcriber = process
            // Both read at once, so neither pipe fills up and blocks it.
            let text = Received(), why = Received(), done = DispatchGroup()
            DispatchQueue.global().async(group: done) { text.data = words.fileHandleForReading.readDataToEndOfFile() }
            DispatchQueue.global().async(group: done) { why.data = errors.fileHandleForReading.readDataToEndOfFile() }
            done.notify(queue: queue) { [self] in
                process.waitUntilExit()
                if transcriber === process { transcriber = nil }
                try? FileManager.default.removeItem(at: file(run))   // now, as a request goes on for a while
                report(run, process.terminationStatus == 0
                    ? .transcribed(String(decoding: text.data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines))
                    : .failed(reason(why.data)))
            }
        }
    }

    func discard(_ run: Run) {
        queue.async { [self] in
            end()
            try? FileManager.default.removeItem(at: file(run))
        }
    }

    /// Waits until nothing runs and no audio is left, for the app's own end.
    func close() {
        queue.sync {
            end()
            deleteAll()
        }
    }

    private func end() {
        recorder?.stop()
        recorder = nil
        transcriber?.terminate()   // jocal passes the signal on to whisper-cli
        transcriber = nil
    }

    private func file(_ run: Run) -> URL { settings.audio.appendingPathComponent("\(run).wav") }

    private func deleteAll() {
        let files = (try? FileManager.default.contentsOfDirectory(at: settings.audio, includingPropertiesForKeys: nil)) ?? []
        for file in files where file.pathExtension == "wav" { try? FileManager.default.removeItem(at: file) }
    }

    private func samples(_ url: URL) -> [Int16]? {
        guard let file = try? AVAudioFile(forReading: url, commonFormat: .pcmFormatInt16, interleaved: true) else { return nil }
        guard file.length > 0 else { return [] }
        guard let buffer = AVAudioPCMBuffer(pcmFormat: file.processingFormat, frameCapacity: AVAudioFrameCount(file.length)),
              (try? file.read(into: buffer)) != nil, let channel = buffer.int16ChannelData?[0] else { return nil }
        return Array(UnsafeBufferPointer(start: channel, count: Int(buffer.frameLength)))
    }
}

/// Types into the text field in focus, and reads what is selected there. Every accessibility call waits for the other
/// app, and so can the clipboard, so all of them are on `queue`.
final class Typist {
    /// What a request is about, as it was when the key was let go.
    private struct Target {
        let run: Run, app: pid_t, selection: String?
    }

    /// Where typed text goes.
    private enum Place: Equatable {
        case terminal, password, field(AXUIElement)
    }

    private let never: Set<String>, always: Set<String>
    private let queue = DispatchQueue(label: "jocal.dictate.typist", qos: .userInitiated)
    private let system = AXUIElementCreateSystemWide()
    private var target: Target?
    private var draft: (run: Run, text: String)?   // what the card said that this run replaced

    init(never: Set<String>, always: Set<String>) {
        self.never = never
        self.always = always
        AXUIElementSetMessagingTimeout(system, 0.5)   // on this element it holds for every call; the default is 6 s
    }

    /// Electron apps describe their text fields only once asked to, and take a moment: asked as listening starts.
    func wake(_ app: NSRunningApplication?) {
        guard let app else { return }
        queue.async {
            AXUIElementSetAttributeValue(AXUIElementCreateApplication(app.processIdentifier), "AXManualAccessibility" as CFString, kCFBooleanTrue)
        }
    }

    /// Types `text` into the field in focus in `app`. Where it must not or can't tell, it copies it and calls `copied`.
    func insert(_ text: String, into app: NSRunningApplication?, copied: @escaping () -> Void) {
        queue.async { [self] in
            guard let place = place(in: app), let events = keyEvents(space(before: place) + text) else { return copy(text, copied) }
            post(events)
        }
    }

    // MARK: requests

    func note(_ run: Run, in app: NSRunningApplication?) {
        queue.async { [self] in
            target = app.map { Target(run: run, app: $0.processIdentifier, selection: draft?.run == run ? draft?.text : selection(in: $0)) }
        }
    }

    func revise(_ run: Run, _ text: String) { queue.async { [self] in draft = (run, text) } }

    func withSelection(of run: Run, _ use: @escaping (String?) -> Void) {
        queue.async { [self] in use(target?.run == run ? target?.selection : nil) }
    }

    func forget(_ run: Run) {
        queue.async { [self] in
            if target?.run == run { target = nil }
            if draft?.run == run { draft = nil }
        }
    }

    /// Like `insert`, for what the model wrote: only into the app the request was made in, and over what is selected.
    func insertReply(_ text: String, of run: Run, into app: NSRunningApplication?, copied: @escaping () -> Void) {
        queue.async { [self] in
            guard let app, target?.run == run, target?.app == app.processIdentifier, let place = place(in: app) else { return copy(text, copied) }
            switch delivery(of: text, inTerminal: place == .terminal) {
            case .type:
                guard let events = keyEvents((replacesText(place) ? "" : space(before: place)) + text) else { return copy(text, copied) }
                post(events)
            case .paste: paste(text)
            case .copy: copy(text, copied)
            }
        }
    }

    func copy(_ text: String, copied: @escaping () -> Void) {
        queue.async { [self] in copy(text, copied) }
    }

    private func copy(_ text: String, _ copied: () -> Void) {
        NSPasteboard.general.copy(text)
        copied()
    }

    // MARK: typing

    /// Key events that carry the text itself, whatever the keyboard layout, with no modifier a held key could add.
    private func keyEvents(_ text: String) -> [CGEvent]? {
        var events: [CGEvent] = []
        for piece in keystrokes(text) {
            let units = Array(piece.utf16)
            for down in [true, false] {
                guard let event = CGEvent(keyboardEventSource: nil, virtualKey: 0, keyDown: down) else { return nil }
                event.flags = []
                event.keyboardSetUnicodeString(stringLength: units.count, unicodeString: units)
                events.append(event)
            }
        }
        return events
    }

    private func paste(_ text: String) {
        let events = [true, false].compactMap { CGEvent(keyboardEventSource: nil, virtualKey: CGKeyCode(kVK_ANSI_V), keyDown: $0) }
        events.forEach { $0.flags = .maskCommand }
        let putBack = NSPasteboard.general.lend(text)
        post(events)
        queue.asyncAfter(deadline: .now() + 1, execute: putBack)   // the app reads the clipboard only once it gets to the key
    }

    private func post(_ events: [CGEvent]) {
        for event in events {
            event.post(tap: .cghidEventTap)
            usleep(1000)   // a slow app drops events that all come at once
        }
    }

    // MARK: the field

    /// The element in focus in `app` and the bundle id of the app it is in; nil in an app of DICTATE_NEVER.
    private func focus(in app: NSRunningApplication?) -> (field: AXUIElement?, owner: String)? {
        guard let app, let front = app.bundleIdentifier, !never.contains(front) else { return nil }
        // The system's answer also covers a panel over the front app, like Spotlight; some apps answer only for themselves.
        let field = focus(of: system) ?? focus(of: AXUIElementCreateApplication(app.processIdentifier))
        var owner: pid_t = 0
        if let field { AXUIElementGetPid(field, &owner) }
        let id = NSRunningApplication(processIdentifier: owner)?.bundleIdentifier ?? front
        return never.contains(id) ? nil : (field, id)
    }

    /// nil where text must not be typed or no text field shows.
    private func place(in app: NSRunningApplication?) -> Place? {
        guard let (field, owner) = focus(in: app) else { return nil }
        if always.contains(owner) { return .terminal }
        guard let field, isEditable(field) else { return nil }
        return isSecret(field) ? .password : .field(field)
    }

    /// The selected text in `app`, also where it can't be edited, like a message to reply to. Never a password.
    private func selection(in app: NSRunningApplication) -> String? {
        guard let field = focus(in: app)?.field, !isSecret(field),
              let text = attribute(field, kAXSelectedTextAttribute) as? String ?? webSelection(in: field), !text.isEmpty else { return nil }
        return text
    }

    /// The text selected on a web page outside its fields, like a mail that is read: browsers tell it only this way.
    private func webSelection(in page: AXUIElement) -> String? {
        var text: CFTypeRef?
        guard let range = attribute(page, "AXSelectedTextMarkerRange"),
              AXUIElementCopyParameterizedAttributeValue(page, "AXStringForTextMarkerRange" as CFString, range, &text) == .success else { return nil }
        return text as? String
    }

    private func isSecret(_ field: AXUIElement) -> Bool {
        IsSecureEventInputEnabled() || attribute(field, kAXSubroleAttribute) as? String == kAXSecureTextFieldSubrole
    }

    private func focus(of element: AXUIElement) -> AXUIElement? {
        guard let value = attribute(element, kAXFocusedUIElementAttribute), CFGetTypeID(value) == AXUIElementGetTypeID() else { return nil }
        return (value as! AXUIElement)
    }

    private func isEditable(_ field: AXUIElement) -> Bool {
        if attribute(field, "AXEditableAncestor") != nil { return true }   // rich text in a web page or an Electron app
        guard let role = attribute(field, kAXRoleAttribute) as? String,
              [kAXTextFieldRole, kAXTextAreaRole, kAXComboBoxRole].contains(role) else { return false }
        var writable: DarwinBoolean = false
        return AXUIElementIsAttributeSettable(field, kAXValueAttribute as CFString, &writable) == .success && writable.boolValue
    }

    private func selectedRange(_ field: AXUIElement) -> CFRange? {
        guard let value = attribute(field, kAXSelectedTextRangeAttribute), CFGetTypeID(value) == AXValueGetTypeID() else { return nil }
        var range = CFRange()
        return AXValueGetValue(value as! AXValue, .cfRange, &range) ? range : nil
    }

    private func replacesText(_ place: Place) -> Bool {
        if case .field(let field) = place { return (selectedRange(field)?.length ?? 0) > 0 } else { return false }
    }

    /// A space when the cursor is right after a word, so two dictations in a row don't run together. None in a terminal
    /// or a password field: after `Password:` it would be part of the password.
    private func space(before place: Place) -> String {
        guard case .field(let field) = place, var range = selectedRange(field), range.location > 0 else { return "" }
        range = CFRange(location: range.location - 1, length: 1)
        var previous: CFTypeRef?
        guard let before = AXValueCreate(.cfRange, &range),
              AXUIElementCopyParameterizedAttributeValue(field, kAXStringForRangeParameterizedAttribute as CFString, before, &previous) == .success,
              let character = (previous as? String)?.last else { return "" }
        return needsSpace(after: character) ? " " : ""
    }

    private func attribute(_ element: AXUIElement, _ name: String) -> CFTypeRef? {
        var value: CFTypeRef?
        return AXUIElementCopyAttributeValue(element, name as CFString, &value) == .success ? value : nil
    }
}

final class App: NSObject, NSApplicationDelegate, NSMenuDelegate {
    private let settings: Settings
    private var machine = Machine()
    private let typist: Typist
    private lazy var pill = PillWindow { [weak self] event in self?.send(event) }
    private lazy var speech = Speech(settings, report: report)
    private lazy var writer = Writer(settings.jocal, report: report)
    private let statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    private var tap: CFMachPort?
    private var swallowed: Int?   // the key whose press the app in front didn't see, so that its repeats don't get there either
    private var keys = KeyWatch()
    private var awake: NSObjectProtocol?
    private var termination: DispatchSourceSignal?

    init(_ settings: Settings) {
        self.settings = settings
        typist = Typist(never: settings.never, always: settings.always)
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.disableRelaunchOnLogin()   // `jocal dictate` starts it, and passes its settings
        // Every key press waits for the event tap, so macOS must not put this app to sleep in the background.
        awake = ProcessInfo.processInfo.beginActivity(options: .userInitiatedAllowingIdleSystemSleep, reason: "dictation key")
        // `jocal dictate off` sends SIGTERM. A handler, not SIG_IGN: the transcriber would inherit that and survive Esc.
        signal(SIGTERM) { _ in }
        signal(SIGPIPE) { _ in }   // writing to a writer that is gone fails, and must not end the app
        termination = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
        termination?.setEventHandler { NSApp.terminate(nil) }
        termination?.resume()

        _ = speech
        statusItem.button?.image = NSImage(systemSymbolName: "mic", accessibilityDescription: "jocal dictation")
        statusItem.menu = NSMenu()
        statusItem.menu?.delegate = self

        AVCaptureDevice.requestAccess(for: .audio) { _ in }
        AXIsProcessTrustedWithOptions([kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary)
        let timer = Timer(timeInterval: 2, repeats: true) { [weak self] _ in self?.followAccessibility() }
        RunLoop.main.add(timer, forMode: .common)
        followAccessibility()
        let polling = Timer(timeInterval: 0.1, repeats: true) { [weak self] _ in self?.pollKeys() }
        polling.tolerance = 0.05
        RunLoop.main.add(polling, forMode: .common)
    }

    func applicationWillTerminate(_ notification: Notification) {
        speech.close()
        writer.close()
    }

    // MARK: the machine

    private func report(_ run: Run, _ progress: Progress) {
        DispatchQueue.main.async { self.send(.progress(run, progress)) }
    }

    private func copied() { DispatchQueue.main.async { self.send(.copied) } }

    private func send(_ event: Event) {
        let effects = machine.handle(event)
        // After the key event that caused them has been let through.
        DispatchQueue.main.async { effects.forEach(self.perform) }
    }

    private func perform(_ effect: Effect) {
        switch effect {
        case .schedule(let run, let progress, let delay):
            DispatchQueue.main.asyncAfter(deadline: .now() + delay) { self.send(.progress(run, progress)) }
        case .startRecording(let run):
            speech.record(run)
            typist.wake(NSWorkspace.shared.frontmostApplication)
        case .stopRecording(let run): speech.stop(run)
        case .transcribe(let run): speech.transcribe(run)
        case .startWriter(let run): writer.start(run)
        case .revise(let run, let text): typist.revise(run, text)
        case .noteTarget(let run): typist.note(run, in: NSWorkspace.shared.frontmostApplication)
        case .write(let run, let request): typist.withSelection(of: run) { [writer] in writer.write(run, request, about: $0) }
        case .discard(let run):
            speech.discard(run)
            writer.discard(run)
            typist.forget(run)
        case .insert(let text): typist.insert(text, into: NSWorkspace.shared.frontmostApplication, copied: copied)
        case .insertReply(let run, let text):
            typist.insertReply(text, of: run, into: NSWorkspace.shared.frontmostApplication, copied: copied)
        case .copy(let text): typist.copy(text, copied: copied)
        case .show(let pill): self.pill.show(pill)
        }
    }

    // MARK: the keyboard

    /// Creates the event tap once Accessibility is granted, and drops it when that is taken back: a tap left without
    /// its permission can hold up the whole keyboard.
    private func followAccessibility() {
        let trusted = AXIsProcessTrusted()
        if trusted, tap == nil {
            tap = CGEvent.tapCreate(
                tap: .cgSessionEventTap, place: .headInsertEventTap, options: .defaultTap,
                eventsOfInterest: CGEventMask(1 << CGEventType.flagsChanged.rawValue | 1 << CGEventType.keyDown.rawValue),
                callback: { _, type, event, app in
                    let swallow = Unmanaged<App>.fromOpaque(app!).takeUnretainedValue().swallows(type, event)
                    return swallow ? nil : Unmanaged.passUnretained(event)
                },
                userInfo: Unmanaged.passUnretained(self).toOpaque())
            guard let tap else { return }
            CFRunLoopAddSource(CFRunLoopGetMain(), CFMachPortCreateRunLoopSource(nil, tap, 0), .commonModes)
        } else if !trusted, let lost = tap {
            CFMachPortInvalidate(lost)
            tap = nil
            send(.escape)
        }
    }

    /// The keys as they are, for what the tap isn't shown. Only looked at while it matters, and never kept.
    private func pollKeys() {
        let hidden = IsSecureEventInputEnabled()
        guard tap != nil, hidden || machine.isHeld else { return keys = KeyWatch() }
        func isDown(_ code: Int) -> Bool { CGEventSource.keyState(.combinedSessionState, key: CGKeyCode(code)) }
        let key = settings.key, aside = [key.code, key.partner.code, kVK_Escape, kVK_CapsLock, kVK_Function]
        keys.poll(hidden: hidden, trigger: isDown(key.code), partner: isDown(key.partner.code),
                  other: hidden && (0 ..< 128).contains { !aside.contains($0) && isDown($0) },
                  escape: isDown(kVK_Escape)).forEach(send)
    }

    /// Handles one key event and says whether the app in front must not see it. The whole system's typing waits for
    /// this, so it only asks the machine.
    private func swallows(_ type: CGEventType, _ event: CGEvent) -> Bool {
        if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput {
            if let tap { CGEvent.tapEnable(tap: tap, enable: true) }
            // The keys may have been let go unseen meanwhile.
            for (key, up) in [(settings.key, Event.triggerUp), (settings.key.partner, .partnerUp)]
            where !CGEventSource.keyState(.combinedSessionState, key: CGKeyCode(key.code)) { send(up) }
            return false
        }
        if event.getIntegerValueField(.eventSourceUnixProcessID) == Int64(getpid()) { return false }   // the typist's
        let code = Int(event.getIntegerValueField(.keyboardEventKeycode))
        if type == .flagsChanged {
            let key = settings.key, partner = key.partner
            func isDown(_ key: TriggerKey) -> Bool { event.flags.rawValue & key.flag != 0 }
            switch code {
            case key.code:
                send(isDown(key) ? .triggerDown : .triggerUp)
                if isDown(key) && isDown(partner) { send(.partnerDown) }   // it came first
            case partner.code: send(isDown(partner) ? .partnerDown : .partnerUp)
            default: send(.otherKey)
            }
            return false
        }
        // A Return held a moment too long on the card must not go on to send a chat message.
        let repeated = event.getIntegerValueField(.keyboardEventAutorepeat) != 0
        if repeated && code == swallowed { return true }
        let plain = event.flags.isDisjoint(with: [.maskCommand, .maskAlternate, .maskControl, .maskShift])
        let accepts = code == kVK_Return && plain && !repeated && machine.takesReturn
        let swallow = accepts || code == kVK_Escape && machine.takesEscape
        swallowed = swallow ? code : nil
        send(accepts ? .accept : code == kVK_Escape ? .escape : .otherKey)
        return swallow
    }

    // MARK: the menu

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        let microphone = AVCaptureDevice.authorizationStatus(for: .audio) == .authorized, accessibility = tap != nil
        if !microphone { menu.addItem(permission("Microphone", pane: "Privacy_Microphone")) }
        if !accessibility { menu.addItem(permission("Accessibility", pane: "Privacy_Accessibility")) }
        if microphone && accessibility {
            menu.addItem(withTitle: "Hold \(settings.key.name) and speak; add \(settings.key.partner.name) to ask for text", action: nil, keyEquivalent: "")
        }
        menu.addItem(.separator())
        menu.addItem(withTitle: "Quit", action: #selector(NSApplication.terminate), keyEquivalent: "q")
    }

    private func permission(_ name: String, pane: String) -> NSMenuItem {
        let item = NSMenuItem(title: "Needs \(name): open System Settings…", action: #selector(openSettings), keyEquivalent: "")
        item.target = self
        item.representedObject = URL(string: "x-apple.systempreferences:com.apple.preference.security?\(pane)")
        return item
    }

    @objc private func openSettings(_ item: NSMenuItem) {
        if let url = item.representedObject as? URL { NSWorkspace.shared.open(url) }
    }
}

guard let settings = Settings(CommandLine.arguments, ProcessInfo.processInfo.environment) else {
    let alert = NSAlert()
    alert.messageText = "Start dictation in a terminal with: jocal dictate"
    alert.runModal()
    exit(2)
}
let app = App(settings)
NSApplication.shared.delegate = app
NSApplication.shared.run()
