// The clipboard: a text left on it for the user, or lent to it for one ⌘V.

import AppKit

extension NSPasteboard {
    func copy(_ text: String) {
        clearContents()
        setString(text, forType: .string)
    }

    /// Puts `text` on it, marked so that clipboard managers don't keep it. The result puts back what was there before,
    /// unless something else was copied meanwhile.
    func lend(_ text: String) -> () -> Void {
        let before = (pasteboardItems ?? []).map { item in
            let copy = NSPasteboardItem()
            for type in item.types { if let data = item.data(forType: type) { copy.setData(data, forType: type) } }
            return copy
        }
        let lent = NSPasteboardItem()
        lent.setString(text, forType: .string)
        lent.setString("", forType: NSPasteboard.PasteboardType("org.nspasteboard.TransientType"))
        clearContents()
        writeObjects([lent])
        let ours = changeCount
        return { [self] in
            guard changeCount == ours else { return }
            clearContents()
            if !before.isEmpty { writeObjects(before) }
        }
    }
}
