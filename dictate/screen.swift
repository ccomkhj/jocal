// What dictation shows near the bottom of the screen: the pill, and the card with what the model wrote. Neither takes the
// focus from the app in front.

import AppKit

/// A dark, rounded panel with `view` in it.
private func darkPanel(_ view: NSView, cornerRadius: CGFloat) -> NSPanel {
    let panel = NSPanel(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: true)
    panel.level = .statusBar
    panel.hidesOnDeactivate = false
    panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
    panel.isOpaque = false
    panel.backgroundColor = .clear
    view.wantsLayer = true
    view.layer?.backgroundColor = NSColor.black.withAlphaComponent(0.8).cgColor
    view.layer?.cornerRadius = cornerRadius
    panel.contentView = view
    return panel
}

private extension NSPanel {
    /// Shows it, `size` large, at the bottom centre of the screen with the keyboard focus.
    func show(_ size: NSSize) {
        guard let screen = NSScreen.main?.visibleFrame else { return }
        setFrame(NSRect(x: screen.midX - size.width / 2, y: screen.minY + 24, width: size.width, height: size.height), display: true)
        orderFrontRegardless()
    }
}

/// The small label. It takes no clicks. The card is its other face: only one of them is up.
final class PillWindow {
    private let label = NSTextField(labelWithString: "")
    private let panel: NSPanel
    private let card: Card
    private var hiding: DispatchWorkItem?

    /// `send` gets what the card's buttons mean.
    init(send: @escaping (Event) -> Void) {
        let background = NSView()
        panel = darkPanel(background, cornerRadius: 16)
        panel.ignoresMouseEvents = true
        card = Card(send: send)
        label.textColor = .white
        label.font = .systemFont(ofSize: 13, weight: .medium)
        label.alignment = .center
        label.lineBreakMode = .byTruncatingTail
        background.addSubview(label)
    }

    func show(_ pill: Pill) {
        hiding?.cancel()
        card.hide()
        switch pill {
        case .hidden: panel.orderOut(nil)
        case .listening: show("Listening…")
        case .transcribing: show("Transcribing…")
        case .writing: show("Writing…")
        case .message(let text):
            show(text)
            let hide = DispatchWorkItem { [panel] in panel.orderOut(nil) }
            hiding = hide
            DispatchQueue.main.asyncAfter(deadline: .now() + seconds(toRead: text), execute: hide)
        case .card(let text):
            panel.orderOut(nil)
            card.show(text)
        }
    }

    private func show(_ text: String) {
        label.stringValue = text
        label.sizeToFit()
        let size = label.frame.size, width = min(ceil(size.width), 560)
        label.frame = NSRect(x: 16, y: (32 - size.height) / 2, width: width, height: size.height)
        panel.show(NSSize(width: width + 32, height: 32))
    }
}

/// What the model wrote, whole: it wraps, and scrolls when it is long.
final class Card {
    private static let margin: CGFloat = 16, buttonHeight: CGFloat = 26
    /// The text's. The tallest ends in the middle of a line, which shows that there is more.
    private static let widest: CGFloat = 528, tallest: CGFloat = 300

    let view = NSView()
    private let panel: NSPanel
    private let text = NSTextView()
    private let scroll = NSScrollView()
    private let buttons: [CardButton]

    init(send: @escaping (Event) -> Void) {
        panel = darkPanel(view, cornerRadius: 16)
        buttons = [CardButton("Insert ⏎", prominent: true) { send(.accept) },
                   CardButton("Copy") { send(.copy) },
                   CardButton("Close esc") { send(.escape) }]
        text.isEditable = false
        text.isSelectable = false
        text.drawsBackground = false
        text.textColor = .white
        text.font = .systemFont(ofSize: 14)
        text.textContainerInset = .zero
        text.textContainer?.lineFragmentPadding = 0
        text.textContainer?.widthTracksTextView = true
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.scrollerStyle = .overlay
        scroll.scrollerKnobStyle = .light
        scroll.documentView = text
        view.addSubview(scroll)
        buttons.forEach(view.addSubview)
    }

    func show(_ reply: String) {
        panel.show(lay(out: reply))
        scroll.flashScrollers()
    }

    func hide() { panel.orderOut(nil) }

    /// Puts `reply` and the buttons in place and returns the size of it all.
    func lay(out reply: String) -> NSSize {
        let margin = Self.margin, gap: CGFloat = 8
        text.string = reply
        text.frame.size.width = Self.widest
        text.layoutManager!.ensureLayout(for: text.textContainer!)
        let whole = text.layoutManager!.usedRect(for: text.textContainer!)
        let row = buttons.reduce(-gap) { $0 + $1.frame.width + gap }
        let width = min(max(ceil(whole.width) + 1, row), Self.widest), height = min(ceil(whole.height), Self.tallest)
        scroll.frame = NSRect(x: margin, y: margin + Self.buttonHeight + 12, width: width, height: height)
        text.frame = NSRect(x: 0, y: 0, width: width, height: ceil(whole.height))
        text.scroll(.zero)
        var right = margin + width
        for button in buttons.reversed() {
            button.frame = NSRect(x: right - button.frame.width, y: margin, width: button.frame.width, height: Self.buttonHeight)
            right -= button.frame.width + gap
        }
        return NSSize(width: width + 2 * margin, height: scroll.frame.maxY + margin)
    }
}

/// A button that works at the first click, though its window never has the focus.
private final class CardButton: NSButton {
    private let press: () -> Void

    init(_ title: String, prominent: Bool = false, press: @escaping () -> Void) {
        self.press = press
        super.init(frame: .zero)
        isBordered = false
        wantsLayer = true
        layer?.cornerRadius = 7
        layer?.backgroundColor = NSColor.white.withAlphaComponent(prominent ? 0.3 : 0.12).cgColor
        attributedTitle = NSAttributedString(string: title, attributes: [
            .foregroundColor: NSColor.white, .font: NSFont.systemFont(ofSize: 12, weight: .medium)])
        frame.size.width = ceil(attributedTitle.size().width) + 24
        target = self
        action = #selector(pressed)
    }

    required init?(coder: NSCoder) { fatalError("not from a nib") }

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    @objc private func pressed() { press() }
}
