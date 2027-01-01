// The app behind `jocal dictate`: hold the key, speak, let go, and the words are typed at the cursor.
// machine.swift decides; this file is the keyboard, the microphone, the transcriber, the text field and the screen.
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
            let output = Output(), done = DispatchGroup()
            DispatchQueue.global().async(group: done) { output.words = words.fileHandleForReading.readDataToEndOfFile() }
            DispatchQueue.global().async(group: done) { output.errors = errors.fileHandleForReading.readDataToEndOfFile() }
            done.notify(queue: queue) { [self] in
                process.waitUntilExit()
                if transcriber === process { transcriber = nil }
                report(run, process.terminationStatus == 0 ? .transcribed(output.text) : .failed(output.why))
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

    private final class Output {
        var words = Data(), errors = Data()
        var text: String { String(decoding: words, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines) }
        /// jocal's last line says what went wrong.
        var why: String {
            let line = String(decoding: errors, as: UTF8.self).split(separator: "\n").last.map(String.init) ?? "jocal transcribe failed"
            return line.hasPrefix("jocal: ") ? String(line.dropFirst(7)) : line
        }
    }
}

/// Types into the text field in focus. Every accessibility call waits for the other app, so all of them are on `queue`.
final class Typist {
    private let never: Set<String>, always: Set<String>
    private let queue = DispatchQueue(label: "jocal.dictate.typist", qos: .userInitiated)
    private let system = AXUIElementCreateSystemWide()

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

    /// Types `text` into the field in focus in `app`, or calls `refused` where it must not or can't tell.
    func insert(_ text: String, into app: NSRunningApplication?, refused: @escaping () -> Void) {
        queue.async { [self] in
            guard let lead = lead(in: app), let events = keyEvents(lead + text) else { return refused() }
            for event in events {
                event.post(tap: .cghidEventTap)
                usleep(1000)   // a slow app drops events that all come at once
            }
        }
    }

    /// What to type before the words, a space or nothing; nil where they must not be typed or no text field shows.
    private func lead(in app: NSRunningApplication?) -> String? {
        guard let app, let front = app.bundleIdentifier, !never.contains(front) else { return nil }
        // The system's answer also covers a panel over the front app, like Spotlight; some apps answer only for themselves.
        let field = focus(of: system) ?? focus(of: AXUIElementCreateApplication(app.processIdentifier))
        var owner: pid_t = 0
        if let field { AXUIElementGetPid(field, &owner) }
        let id = NSRunningApplication(processIdentifier: owner)?.bundleIdentifier ?? front
        if never.contains(id) { return nil }
        // No space in a terminal or a password field: after `Password:` it would be part of the password.
        if always.contains(id) { return "" }
        guard let field, isEditable(field) else { return nil }
        return isSecret(field) ? "" : spaceBefore(field)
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

    /// A space when the cursor is right after a word, so two dictations in a row don't run together.
    private func spaceBefore(_ field: AXUIElement) -> String {
        guard let value = attribute(field, kAXSelectedTextRangeAttribute), CFGetTypeID(value) == AXValueGetTypeID() else { return "" }
        var range = CFRange()
        guard AXValueGetValue(value as! AXValue, .cfRange, &range), range.location > 0 else { return "" }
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
}

/// The small label near the bottom of the screen. It takes no focus and no clicks.
final class PillWindow {
    private let label = NSTextField(labelWithString: "")
    private let panel = NSPanel(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: true)
    private var hiding: DispatchWorkItem?

    init() {
        panel.level = .statusBar
        panel.ignoresMouseEvents = true
        panel.hidesOnDeactivate = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        panel.isOpaque = false
        panel.backgroundColor = .clear
        let background = NSView()
        background.wantsLayer = true
        background.layer?.backgroundColor = NSColor.black.withAlphaComponent(0.8).cgColor
        background.layer?.cornerRadius = 16
        label.textColor = .white
        label.font = .systemFont(ofSize: 13, weight: .medium)
        label.alignment = .center
        label.lineBreakMode = .byTruncatingTail
        background.addSubview(label)
        panel.contentView = background
    }

    func show(_ pill: Pill) {
        hiding?.cancel()
        switch pill {
        case .hidden: panel.orderOut(nil)
        case .listening: show("Listening…")
        case .transcribing: show("Transcribing…")
        case .message(let text):
            show(text)
            let hide = DispatchWorkItem { [panel] in panel.orderOut(nil) }
            hiding = hide
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.5, execute: hide)
        }
    }

    private func show(_ text: String) {
        guard let screen = NSScreen.main?.visibleFrame else { return }   // the screen with the keyboard focus
        label.stringValue = text
        label.sizeToFit()
        let size = label.frame.size, width = min(ceil(size.width), 560)
        label.frame = NSRect(x: 16, y: (32 - size.height) / 2, width: width, height: size.height)
        panel.setFrame(NSRect(x: screen.midX - width / 2 - 16, y: screen.minY + 24, width: width + 32, height: 32), display: true)
        panel.orderFrontRegardless()
    }
}

final class App: NSObject, NSApplicationDelegate, NSMenuDelegate {
    private let settings: Settings
    private var machine = Machine()
    private let typist: Typist
    private let pill = PillWindow()
    private lazy var speech = Speech(settings) { [weak self] run, progress in
        DispatchQueue.main.async { self?.send(.progress(run, progress)) }
    }
    private let statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    private var tap: CFMachPort?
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
    }

    func applicationWillTerminate(_ notification: Notification) { speech.close() }

    // MARK: the machine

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
        case .discard(let run): speech.discard(run)
        case .insert(let text):
            typist.insert(text, into: NSWorkspace.shared.frontmostApplication) {
                DispatchQueue.main.async {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(text, forType: .string)
                    self.send(.copied)
                }
            }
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

    /// Handles one key event and says whether the app in front must not see it. The whole system's typing waits for
    /// this, so it only asks the machine.
    private func swallows(_ type: CGEventType, _ event: CGEvent) -> Bool {
        if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput {
            if let tap { CGEvent.tapEnable(tap: tap, enable: true) }
            // The key may have been let go unseen meanwhile.
            if !CGEventSource.keyState(.combinedSessionState, key: CGKeyCode(settings.key.code)) { send(.triggerUp) }
            return false
        }
        if event.getIntegerValueField(.eventSourceUnixProcessID) == Int64(getpid()) { return false }   // the typist's
        let code = Int(event.getIntegerValueField(.keyboardEventKeycode))
        if type == .flagsChanged {
            if code != settings.key.code { send(.otherKey) }
            else { send(event.flags.rawValue & settings.key.flag != 0 ? .triggerDown : .triggerUp) }
            return false
        }
        guard code == kVK_Escape else { send(.otherKey); return false }
        let swallow = machine.takesEscape
        send(.escape)
        return swallow
    }

    // MARK: the menu

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        let microphone = AVCaptureDevice.authorizationStatus(for: .audio) == .authorized, accessibility = tap != nil
        if !microphone { menu.addItem(permission("Microphone", pane: "Privacy_Microphone")) }
        if !accessibility { menu.addItem(permission("Accessibility", pane: "Privacy_Accessibility")) }
        if microphone && accessibility {
            menu.addItem(withTitle: "Hold \(settings.key.name) and speak", action: nil, keyEquivalent: "")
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
