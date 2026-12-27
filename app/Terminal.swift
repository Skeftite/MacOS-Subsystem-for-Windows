// Terminal windows: a Windows command prompt in a native window with tabs.
import AppKit

/// A program running in a pseudo-terminal.
final class Session {
    private let master: Int32
    private var pid: pid_t = 0
    private let writer = DispatchQueue(label: "msw.terminal.write")
    private var reader: DispatchSourceRead?
    private var exitWatch: DispatchSourceProcess?
    private var finished = false

    init?(_ arguments: [String], environment: [String: String], folder: String,
          columns: Int, rows: Int,
          output: @escaping (UnsafeBufferPointer<UInt8>) -> Void, exit: @escaping (Int32) -> Void) {
        var slave: Int32 = -1, fd: Int32 = -1
        var size = winsize(ws_row: UInt16(rows), ws_col: UInt16(columns), ws_xpixel: 0, ws_ypixel: 0)
        guard openpty(&fd, &slave, nil, nil, &size) == 0 else { return nil }
        master = fd
        let device = String(cString: ttyname(slave))

        var actions: posix_spawn_file_actions_t?
        var attributes: posix_spawnattr_t?
        posix_spawn_file_actions_init(&actions)
        posix_spawnattr_init(&attributes)
        defer {
            posix_spawn_file_actions_destroy(&actions)
            posix_spawnattr_destroy(&attributes)
            close(slave)
        }
        // A new session that opens the device gets it as its controlling terminal.
        posix_spawn_file_actions_addopen(&actions, 0, device, O_RDWR, 0)
        posix_spawn_file_actions_adddup2(&actions, 0, 1)
        posix_spawn_file_actions_adddup2(&actions, 0, 2)
        posix_spawn_file_actions_addchdir_np(&actions, folder)
        posix_spawnattr_setflags(&attributes, Int16(POSIX_SPAWN_SETSID | POSIX_SPAWN_CLOEXEC_DEFAULT))
        var argv: [UnsafeMutablePointer<CChar>?] = arguments.map { strdup($0) } + [nil]
        var envp: [UnsafeMutablePointer<CChar>?] = environment.map { strdup("\($0)=\($1)") } + [nil]
        defer { (argv + envp).forEach { free($0) } }
        guard posix_spawn(&pid, arguments[0], &actions, &attributes, &argv, &envp) == 0 else {
            close(master)
            return nil
        }

        let reader = DispatchSource.makeReadSource(fileDescriptor: fd, queue: .main)
        var buffer = [UInt8](repeating: 0, count: 65536)
        reader.setEventHandler { [weak self] in
            let count = read(fd, &buffer, buffer.count)
            if count > 0 {
                buffer.withUnsafeBufferPointer { output(UnsafeBufferPointer(rebasing: $0[0..<count])) }
            } else if count == 0 || errno != EINTR && errno != EAGAIN {
                self?.reader?.cancel()
            }
        }
        // Close only after pending writes, so the number is not reused under them.
        reader.setCancelHandler { [writer] in writer.async { close(fd) } }
        self.reader = reader
        reader.resume()

        let pid = self.pid
        let watch = DispatchSource.makeProcessSource(identifier: pid, eventMask: .exit, queue: .main)
        watch.setEventHandler { [weak self] in
            var status: Int32 = 0
            waitpid(pid, &status, 0)
            self?.finished = true
            self?.exitWatch?.cancel()
            // Let the last output arrive first.
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) {
                exit(status & 0x7F == 0 ? status >> 8 & 0xFF : 128 + status & 0x7F)
            }
        }
        exitWatch = watch
        watch.resume()
    }

    func write(_ text: String) {
        guard let reader, !reader.isCancelled, !finished else { return }
        let bytes = Array(text.utf8), fd = master
        writer.async {
            var sent = 0
            while sent < bytes.count {
                let count = bytes[sent...].withUnsafeBytes { Darwin.write(fd, $0.baseAddress, $0.count) }
                if count > 0 { sent += count } else if errno != EINTR { return }
            }
        }
    }

    /// Hang up, as closing a terminal window does.
    func hangUp() {
        if !finished { kill(-pid, SIGHUP) }
        reader?.cancel()
    }
}

/// Draws a Screen and turns keys into what the console expects.
final class TerminalView: NSView, NSTextInputClient {
    private(set) var screen: Screen
    var send: (String) -> Void = { _ in }

    private static let margin: CGFloat = 6
    private static let background = NSColor(srgbRed: 0.047, green: 0.047, blue: 0.047, alpha: 1)
    private static let foreground = NSColor(srgbRed: 0.8, green: 0.8, blue: 0.8, alpha: 1)
    // The colours of Windows Terminal ("Campbell").
    private static let palette: [NSColor] = [
        0x0C0C0C, 0xC50F1F, 0x13A10E, 0xC19C00, 0x0037DA, 0x881798, 0x3A96DD, 0xCCCCCC,
        0x767676, 0xE74856, 0x16C60C, 0xF9F1A5, 0x3B78FF, 0xB4009E, 0x61D6D6, 0xF2F2F2,
    ].map(rgb) + (0..<216).map { n in
        let level = { (v: Int) in v == 0 ? 0 : 55 + v * 40 }
        return rgb(level(n / 36) << 16 | level(n / 6 % 6) << 8 | level(n % 6))
    } + (0..<24).map { rgb((8 + $0 * 10) * 0x010101) }

    private static func rgb(_ value: Int) -> NSColor {
        NSColor(srgbRed: CGFloat(value >> 16 & 255) / 255, green: CGFloat(value >> 8 & 255) / 255,
                blue: CGFloat(value & 255) / 255, alpha: 1)
    }

    static func font(_ size: CGFloat, bold: Bool = false) -> NSFont {
        NSFont(name: bold ? "Menlo-Bold" : "Menlo-Regular", size: size)
            ?? .monospacedSystemFont(ofSize: size, weight: bold ? .bold : .regular)
    }
    static func cellSize(_ size: CGFloat) -> NSSize {
        let font = font(size)
        return NSSize(width: ("M" as NSString).size(withAttributes: [.font: font]).width,
                      height: ceil(font.ascender - font.descender + font.leading) + 1)
    }
    static func contentSize(columns: Int, rows: Int, fontSize: CGFloat) -> NSSize {
        let cell = cellSize(fontSize)
        return NSSize(width: ceil(CGFloat(columns) * cell.width) + 2 * margin,
                      height: CGFloat(rows) * cell.height + 2 * margin)
    }
    static func grid(for size: NSSize, fontSize: CGFloat) -> (columns: Int, rows: Int) {
        let cell = cellSize(fontSize)
        return (min(max(Int((size.width - 2 * margin) / cell.width), 40), 400),
                min(max(Int((size.height - 2 * margin) / cell.height), 10), 200))
    }

    private var fontSize: CGFloat
    private var cell: NSSize
    private var regular: NSFont, bold: NSFont
    private var marked = ""  // what an input method is still composing
    private var anchor: Position?, head: Position?
    private var heldSince: CFTimeInterval?  // when a picture began that is not shown yet
    private var settled: DispatchWorkItem?

    init(screen: Screen, fontSize: CGFloat) {
        self.screen = screen
        self.fontSize = fontSize
        cell = Self.cellSize(fontSize)
        regular = Self.font(fontSize)
        bold = Self.font(fontSize, bold: true)
        super.init(frame: NSRect(origin: .zero, size: Self.contentSize(
            columns: screen.columns, rows: screen.rows, fontSize: fontSize)))
        registerForDraggedTypes([.fileURL])
        setAccessibilityElement(true)
        setAccessibilityRole(.textArea)
        setAccessibilityLabel("Command prompt")
    }
    required init?(coder: NSCoder) { fatalError() }

    override var isFlipped: Bool { true }
    override var isOpaque: Bool { true }
    override var acceptsFirstResponder: Bool { true }
    override func accessibilityValue() -> Any? {
        screen.text(from: Position(line: 0, column: 0),
                    to: Position(line: screen.lines.count - 1, column: screen.columns))
    }

    func feed<Bytes: Sequence>(_ bytes: Bytes) where Bytes.Element == UInt8 {
        let dropped = screen.dropped, restarts = screen.restarts
        screen.feed(bytes)
        if screen.dropped != dropped { anchor = nil; head = nil }

        // Wine's console sends one picture of an animation in several parts. Showing
        // each part flickers, so keep the old picture until the new one is complete:
        // nothing more for 16 ms, or 40 ms in all.
        guard heldSince != nil || screen.restarts != restarts else { return present() }
        let now = CACurrentMediaTime(), since = heldSince ?? now
        heldSince = since
        settled?.cancel()
        if now - since > 0.04 { return present() }
        let work = DispatchWorkItem { [weak self] in self?.present() }
        settled = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.016, execute: work)
    }

    private func present() {
        heldSince = nil
        let follow = isAtBottom
        fit()
        if follow { scrollToBottom() }
        needsDisplay = true
    }

    func setFontSize(_ size: CGFloat) {
        fontSize = size
        cell = Self.cellSize(size)
        regular = Self.font(size)
        bold = Self.font(size, bold: true)
        fit()
        scrollToBottom()
        needsDisplay = true
    }

    /// Size the view to its text, or to the window if that is larger.
    func fit() {
        let text = Self.contentSize(columns: screen.columns, rows: screen.lines.count, fontSize: fontSize)
        let visible = enclosingScrollView?.contentSize ?? text
        let size = NSSize(width: max(text.width, visible.width), height: max(text.height, visible.height))
        if size != frame.size { setFrameSize(size) }
    }

    private var isAtBottom: Bool {
        guard let clip = enclosingScrollView?.contentView else { return true }
        return clip.bounds.maxY >= frame.height - cell.height
    }
    func scrollToBottom() {
        guard let scroll = enclosingScrollView else { return }
        let clip = scroll.contentView
        clip.scroll(to: NSPoint(x: clip.bounds.minX, y: max(frame.height - clip.bounds.height, 0)))
        scroll.reflectScrolledClipView(clip)
    }

    // MARK: Drawing

    private func rect(_ line: Int, _ column: Int, _ count: Int = 1) -> NSRect {
        NSRect(x: Self.margin + CGFloat(column) * cell.width, y: Self.margin + CGFloat(line) * cell.height,
               width: CGFloat(count) * cell.width, height: cell.height)
    }

    private func color(_ value: Int, _ fallback: NSColor) -> NSColor {
        value < 0 ? fallback : value < 256 ? Self.palette[value] : Self.rgb(value & 0xFFFFFF)
    }

    override func draw(_ dirty: NSRect) {
        Self.background.setFill()
        dirty.fill()
        let first = max(Int((dirty.minY - Self.margin) / cell.height), 0)
        let last = min(Int((dirty.maxY - Self.margin) / cell.height), screen.lines.count - 1)
        guard first <= last else { return }
        for line in first...last { drawLine(line) }
        drawSelection(first...last)
        drawCursor()
    }

    private func drawLine(_ line: Int) {
        let cells = screen.lines[line]
        var start = 0
        while start < cells.count {
            let style = cells[start].style
            var end = start + 1
            // Only ASCII is sure to be one cell wide in this font: draw the rest one by one.
            if cells[start].char.isASCII {
                while end < cells.count, cells[end].style == style, cells[end].char.isASCII { end += 1 }
            }
            var fg = color(style.fg, Self.foreground), bg = color(style.bg, Self.background)
            if style.inverse { swap(&fg, &bg) }
            if style.bg >= 0 || style.inverse {
                bg.setFill()
                // Whole pixels, or thin seams show between neighbours.
                backingAlignedRect(rect(line, start, end - start), options: .alignAllEdgesNearest).fill()
            }
            var text = String.UnicodeScalarView()
            text.append(contentsOf: cells[start..<end].map { $0.char == "\0" ? " " : $0.char })
            draw(String(text), at: rect(line, start), color: fg, bold: style.bold, underline: style.underline)
            start = end
        }
    }

    private func draw(_ text: String, at rect: NSRect, color: NSColor, bold: Bool = false, underline: Bool = false) {
        if !underline, text.allSatisfy({ $0 == " " }) { return }
        var attributes: [NSAttributedString.Key: Any] =
            [.font: bold ? self.bold : regular, .foregroundColor: color, .ligature: 0]
        if underline { attributes[.underlineStyle] = NSUnderlineStyle.single.rawValue }
        (text as NSString).draw(at: rect.origin, withAttributes: attributes)
    }

    private func drawSelection(_ visible: ClosedRange<Int>) {
        guard let (start, end) = selection else { return }
        NSColor.selectedTextBackgroundColor.withAlphaComponent(0.45).setFill()
        for line in visible where line >= start.line && line <= end.line {
            let from = line == start.line ? start.column : 0
            let to = line == end.line ? end.column : screen.columns
            if to > from { rect(line, from, to - from).fill(using: .sourceOver) }
        }
    }

    private func drawCursor() {
        let at = screen.cursor
        if !marked.isEmpty {
            let box = rect(at.line, at.column, marked.utf16.count)
            Self.background.setFill()
            box.fill()
            draw(marked, at: box, color: Self.foreground, underline: true)
        } else if screen.cursorVisible {
            Self.foreground.setFill()
            let box = rect(at.line, at.column)
            if window?.isKeyWindow == true, window?.firstResponder === self {
                box.fill()
                let cell = screen.lines[at.line][at.column]
                draw(String(Character(cell.char == "\0" ? " " : cell.char)), at: box, color: Self.background,
                     bold: cell.style.bold)
            } else {
                box.frame()
            }
        }
    }

    // MARK: Selection and clipboard

    private var selection: (Position, Position)? {
        guard let anchor, let head, anchor != head else { return nil }
        return (min(anchor, head), max(anchor, head))
    }

    private func position(_ event: NSEvent) -> Position {
        let point = convert(event.locationInWindow, from: nil)
        let line = Int(((point.y - Self.margin) / cell.height).rounded(.down))
        if line < 0 { return Position(line: 0, column: 0) }
        if line >= screen.lines.count { return Position(line: screen.lines.count - 1, column: screen.columns) }
        let column = Int(((point.x - Self.margin) / cell.width).rounded())
        return Position(line: line, column: min(max(column, 0), screen.columns))
    }

    override func mouseDown(with event: NSEvent) {
        window?.makeFirstResponder(self)
        let at = position(event)
        if event.clickCount == 2 {
            let cells = screen.lines[at.line]
            var from = min(at.column, cells.count - 1), to = from
            while from > 0, cells[from - 1].char != " " { from -= 1 }
            while to < cells.count, cells[to].char != " " { to += 1 }
            anchor = Position(line: at.line, column: from)
            head = Position(line: at.line, column: max(from, to))
        } else if event.clickCount > 2 {
            anchor = Position(line: at.line, column: 0)
            head = Position(line: at.line, column: screen.columns)
        } else if event.modifierFlags.contains(.shift), anchor != nil {
            head = at
        } else {
            anchor = at
            head = at
        }
        needsDisplay = true
    }
    override func mouseDragged(with event: NSEvent) {
        guard anchor != nil else { return }
        head = position(event)
        autoscroll(with: event)
        needsDisplay = true
    }
    override func resetCursorRects() { addCursorRect(visibleRect, cursor: .iBeam) }

    override func menu(for event: NSEvent) -> NSMenu? {
        let menu = NSMenu()
        menu.addItem(withTitle: String(localized: "Copy"), action: #selector(copy(_:)), keyEquivalent: "")
        menu.addItem(withTitle: String(localized: "Paste"), action: #selector(paste(_:)), keyEquivalent: "")
        menu.addItem(withTitle: String(localized: "Select All"), action: #selector(selectAll(_:)), keyEquivalent: "")
        return menu
    }

    @objc func copy(_ sender: Any?) {
        guard let (start, end) = selection else { return }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(screen.text(from: start, to: end), forType: .string)
    }
    @objc func paste(_ sender: Any?) {
        guard let text = NSPasteboard.general.string(forType: .string) else { return }
        // Escape codes in pasted text must not act as keys.
        let safe = text.replacingOccurrences(of: "\r\n", with: "\r").replacingOccurrences(of: "\n", with: "\r")
            .unicodeScalars.filter { $0 == "\r" || $0 == "\t" || $0.value >= 0x20 && !(0x7F...0x9F).contains($0.value) }
        type(String(String.UnicodeScalarView(safe)))
    }
    override func selectAll(_ sender: Any?) {
        anchor = Position(line: 0, column: 0)
        head = Position(line: screen.lines.count - 1, column: screen.columns)
        needsDisplay = true
    }

    // Dropping a file types its Windows path.
    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation { .copy }
    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        let urls = sender.draggingPasteboard.readObjects(
            forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL] ?? []
        guard !urls.isEmpty else { return false }
        type(urls.map { "\"Z:" + $0.path.replacingOccurrences(of: "/", with: "\\") + "\"" }.joined(separator: " "))
        window?.makeFirstResponder(self)
        return true
    }

    // MARK: Keyboard

    private func type(_ text: String) {
        guard !text.isEmpty else { return }
        anchor = nil
        head = nil
        scrollToBottom()
        // Wine's console puts each code unit in its own cell, so send é as one character.
        send(text.precomposedStringWithCanonicalMapping)
        needsDisplay = true
    }

    private static let keys: [Int: String] = [
        0x7E: "[A", 0x7D: "[B", 0x7C: "[C", 0x7B: "[D", 0x73: "[H", 0x77: "[F",
        0x74: "[5~", 0x79: "[6~", 0x72: "[2~", 0x75: "[3~",
        0x7A: "OP", 0x78: "OQ", 0x63: "OR", 0x76: "OS", 0x60: "[15~", 0x61: "[17~",
        0x62: "[18~", 0x64: "[19~", 0x65: "[20~", 0x6D: "[21~", 0x67: "[23~", 0x6F: "[24~",
    ]

    override func keyDown(with event: NSEvent) {
        if marked.isEmpty {
            if let key = Self.keys[Int(event.keyCode)] {
                var code = key
                // Ctrl with an arrow moves by a word.
                if event.modifierFlags.contains(.control), key.count == 2, key.hasPrefix("[") {
                    code = "[1;5" + key.dropFirst()
                }
                return type("\u{1B}" + code)
            }
            if event.modifierFlags.contains(.control), !event.modifierFlags.contains(.command),
               let c = event.charactersIgnoringModifiers?.lowercased().unicodeScalars.first,
               ("a"..."z").contains(c) || "[\\]".unicodeScalars.contains(c) {
                return type(String(Character(Unicode.Scalar(UInt8(c.value & 0x1F)))))
            }
        }
        interpretKeyEvents([event])
    }

    override func doCommand(by selector: Selector) {
        switch selector {
        case #selector(insertNewline(_:)): type("\r")
        case #selector(insertTab(_:)): type("\t")
        case #selector(deleteBackward(_:)): type("\u{7F}")
        case #selector(cancelOperation(_:)): type("\u{1B}")
        default: break
        }
    }

    func insertText(_ string: Any, replacementRange: NSRange) {
        marked = ""
        type((string as? NSAttributedString)?.string ?? string as? String ?? "")
        needsDisplay = true
    }
    func setMarkedText(_ string: Any, selectedRange: NSRange, replacementRange: NSRange) {
        marked = (string as? NSAttributedString)?.string ?? string as? String ?? ""
        needsDisplay = true
    }
    func unmarkText() {
        let text = marked
        marked = ""
        type(text)
    }
    func hasMarkedText() -> Bool { !marked.isEmpty }
    func markedRange() -> NSRange {
        marked.isEmpty ? NSRange(location: NSNotFound, length: 0) : NSRange(location: 0, length: marked.utf16.count)
    }
    func selectedRange() -> NSRange { NSRange(location: marked.utf16.count, length: 0) }
    func validAttributesForMarkedText() -> [NSAttributedString.Key] { [] }
    func attributedSubstring(forProposedRange range: NSRange, actualRange: NSRangePointer?) -> NSAttributedString? { nil }
    func characterIndex(for point: NSPoint) -> Int { NSNotFound }
    func firstRect(forCharacterRange range: NSRange, actualRange: NSRangePointer?) -> NSRect {
        window?.convertToScreen(convert(rect(screen.cursor.line, screen.cursor.column), to: nil)) ?? .zero
    }
}

final class TerminalController: NSWindowController, NSWindowDelegate {
    private static var open: [TerminalController] = []
    private static var fontSize: CGFloat {
        get { min(max(UserDefaults.standard.object(forKey: "terminalFont") as? CGFloat ?? 13, 8), 36) }
        set { UserDefaults.standard.set(min(max(newValue, 8), 36), forKey: "terminalFont") }
    }

    private let bottle: String
    private let view: TerminalView
    private let scroll = NSScrollView()
    private var session: Session?
    private var ended = false

    static var current: TerminalController? {
        open.first { $0.window?.isKeyWindow == true }
    }

    /// Open a command prompt, as a tab of `parent` if there is one.
    static func start(bottle: String, tabOf parent: NSWindow? = nil) {
        let saved = UserDefaults.standard.array(forKey: "terminalGrid") as? [Int] ?? []
        var grid = saved.count == 2 ? (columns: min(max(saved[0], 40), 400), rows: min(max(saved[1], 10), 200))
            : (columns: 110, rows: 30)
        // Wine's console keeps the size it starts with, so a tab takes the window's size now.
        if let size = (parent?.contentView as? NSScrollView)?.contentSize {
            grid = TerminalView.grid(for: size, fontSize: fontSize)
        }
        let controller = TerminalController(bottle: bottle, columns: grid.columns, rows: grid.rows)
        open.append(controller)
        if let parent {
            parent.addTabbedWindow(controller.window!, ordered: .above)
        } else {
            controller.window?.center()
        }
        controller.window?.makeKeyAndOrderFront(nil)
        controller.run()
    }

    private init(bottle: String, columns: Int, rows: Int) {
        self.bottle = bottle
        view = TerminalView(screen: Screen(columns: columns, rows: rows), fontSize: Self.fontSize)
        let window = NSWindow(contentRect: view.frame, styleMask: [.titled, .closable, .miniaturizable, .resizable],
                              backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.isRestorable = false
        window.tabbingIdentifier = "msw.terminal"
        window.tabbingMode = .preferred
        window.appearance = NSAppearance(named: .darkAqua)
        super.init(window: window)
        window.delegate = self
        scroll.frame = view.frame
        scroll.documentView = view
        scroll.hasVerticalScroller = true
        scroll.hasHorizontalScroller = true
        scroll.autohidesScrollers = true
        scroll.scrollerStyle = .overlay
        scroll.backgroundColor = .black
        window.contentView = scroll
        window.contentMinSize = NSSize(width: 320, height: 160)
        window.makeFirstResponder(view)
        setTitle()
    }
    required init?(coder: NSCoder) { fatalError() }

    private func setTitle() {
        // cmd's title is its own path until something changes it.
        let title = view.screen.title
        let name = title.isEmpty || title.lowercased().hasSuffix("\\cmd.exe") ? "Command Prompt" : title
        window?.title = bottle == "default" ? name : "\(name) — \(bottle)"
    }

    private func run() {
        var environment = ProcessInfo.processInfo.environment
        environment["TERM"] = "xterm-256color"
        environment["PYTHONDONTWRITEBYTECODE"] = "1"  // keep the signed bundle unchanged
        let script = Bundle.main.resourceURL!.appendingPathComponent("msw").path
        view.send = { [weak self] text in
            guard let self else { return }
            if self.ended { if text == "\r" { self.window?.close() } } else { self.session?.write(text) }
        }
        view.screen.reply = { [weak self] in self?.session?.write($0) }
        session = Session(["/usr/bin/python3", script, "--bottle", bottle], environment: environment,
                          folder: home.path, columns: view.screen.columns, rows: view.screen.rows,
                          output: { [weak self] bytes in
                              self?.view.feed(bytes)
                              self?.setTitle()
                          },
                          exit: { [weak self] code in self?.finish(code) })
        if session == nil { finish(-1) }
    }

    private func finish(_ code: Int32) {
        ended = true
        if code == 0 { window?.close(); return }
        view.feed(("\r\n\u{1B}[m[" + String(localized: "Ended with code \(code). Press Return to close.") + "]").utf8)
    }

    func zoom(by step: CGFloat?) {
        Self.fontSize = step.map { Self.fontSize + $0 } ?? 13
        Self.open.forEach { $0.view.setFontSize(Self.fontSize) }
    }

    func newTab() { Self.start(bottle: bottle, tabOf: window) }
    // The + button in the tab bar.
    override func newWindowForTab(_ sender: Any?) { newTab() }

    func windowDidResize(_ notification: Notification) {
        view.fit()
        view.scrollToBottom()
    }
    func windowDidEndLiveResize(_ notification: Notification) {
        let grid = TerminalView.grid(for: scroll.contentSize, fontSize: Self.fontSize)
        UserDefaults.standard.set([grid.columns, grid.rows], forKey: "terminalGrid")
    }
    func windowDidBecomeKey(_ notification: Notification) { view.needsDisplay = true }
    func windowDidResignKey(_ notification: Notification) { view.needsDisplay = true }
    func windowWillClose(_ notification: Notification) {
        session?.hangUp()
        session = nil
        Self.open.removeAll { $0 === self }
    }

    static func closeAll() { open.forEach { $0.session?.hangUp() } }
}
