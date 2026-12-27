// The text grid of a terminal: turns the bytes Wine's console sends into cells.
import Foundation

struct Style: Equatable {
    // -1 is the default colour, 0...255 the palette, above that 1 << 24 | RGB.
    var fg = -1, bg = -1
    var bold = false, underline = false, inverse = false
}

struct Cell: Equatable {
    var char: Unicode.Scalar = " "
    var style = Style()
}

struct Position: Comparable {
    var line: Int, column: Int
    static func < (a: Position, b: Position) -> Bool { (a.line, a.column) < (b.line, b.column) }
}

final class Screen {
    let columns: Int, rows: Int
    let history: Int
    /// Scrollback first; the last `rows` lines are the screen itself.
    private(set) var lines: [[Cell]]
    private(set) var x = 0, y = 0
    private(set) var cursorVisible = true
    private(set) var title = ""
    /// How many old lines were dropped, so callers can notice that lines moved.
    private(set) var dropped = 0
    /// How many times the program began to draw the whole screen again.
    private(set) var restarts = 0
    /// Answers to questions the program asks the terminal.
    var reply: (String) -> Void = { _ in }

    private enum State { case text, escape, csi, osc, oscEscape, skip }
    private var state = State.text
    private var parameters = ""
    private var pending: [UInt8] = []  // an unfinished UTF-8 character
    private var style = Style()
    private var wrapNext = false  // the last column is filled; wrap on the next character

    init(columns: Int, rows: Int, history: Int = 5000) {
        self.columns = max(columns, 2)
        self.rows = max(rows, 2)
        self.history = history
        lines = Array(repeating: Array(repeating: Cell(), count: self.columns), count: self.rows)
    }

    var cursor: Position { Position(line: lines.count - rows + y, column: x) }

    func feed<Bytes: Sequence>(_ bytes: Bytes) where Bytes.Element == UInt8 {
        for byte in bytes {
            if byte < 0x80 {
                if !pending.isEmpty { pending = []; accept("\u{FFFD}") }
                accept(Unicode.Scalar(byte))
                continue
            }
            if byte >= 0xC0, !pending.isEmpty { pending = []; accept("\u{FFFD}") }
            pending.append(byte)
            let first = pending[0]
            let length = first >= 0xF0 ? 4 : first >= 0xE0 ? 3 : first >= 0xC0 ? 2 : 1
            if pending.count == length {
                let scalar = String(decoding: pending, as: UTF8.self).unicodeScalars.first!
                pending = []
                accept(scalar)
            }
        }
    }

    /// The text between two positions, without the padding at line ends.
    func text(from start: Position, to end: Position) -> String {
        var result: [String] = []
        for line in max(start.line, 0)...max(min(end.line, lines.count - 1), max(start.line, 0))
        where line < lines.count {
            let from = line == start.line ? min(max(start.column, 0), columns) : 0
            let to = line == end.line ? min(max(end.column, from), columns) : columns
            var text = String.UnicodeScalarView()
            // NUL marks the second half of a character that takes two cells.
            text.append(contentsOf: lines[line][from..<to].map(\.char).filter { $0 != "\0" })
            var string = String(text)
            while string.last == " " { string.removeLast() }
            result.append(string)
        }
        return result.joined(separator: "\n")
    }

    // MARK: Parsing

    private func accept(_ c: Unicode.Scalar) {
        switch state {
        case .text: c.value < 0x20 || c.value == 0x7F ? control(c) : put(c)
        case .escape:
            switch c {
            case "[": parameters = ""; state = .csi
            case "]": parameters = ""; state = .osc
            case "(", ")", "#", "%": state = .skip
            default: state = .text
            }
        case .skip: state = .text
        case .csi:
            if c == "\u{1B}" { state = .escape }
            else if c.value < 0x20 { control(c) }
            else if c.value >= 0x40 { state = .text; run(c) }
            else if parameters.utf8.count < 256 { parameters.unicodeScalars.append(c) }
        case .osc:
            if c == "\u{07}" { finishTitle() }
            else if c == "\u{1B}" { state = .oscEscape }
            else if parameters.utf8.count < 1024 { parameters.unicodeScalars.append(c) }
        case .oscEscape:
            finishTitle()
            if c != "\\" { state = .escape; accept(c) }
        }
    }

    private func finishTitle() {
        state = .text
        if parameters.hasPrefix("0;") || parameters.hasPrefix("2;") {
            title = String(parameters.dropFirst(2))
        }
    }

    private func control(_ c: Unicode.Scalar) {
        switch c.value {
        case 0x08: x = max(x - 1, 0); wrapNext = false
        case 0x09: x = min((x / 8 + 1) * 8, columns - 1); wrapNext = false
        case 0x0A, 0x0B, 0x0C: lineFeed()
        case 0x0D: x = 0; wrapNext = false
        case 0x1B: state = .escape
        default: break
        }
    }

    private func put(_ c: Unicode.Scalar) {
        // Wine's console counts UTF-16 units: an emoji takes two cells.
        let width = c.value > 0xFFFF ? 2 : 1
        if wrapNext || x + width > columns { x = 0; lineFeed() }
        let line = lines.count - rows + y
        lines[line][x] = Cell(char: c, style: style)
        if width == 2 { lines[line][x + 1] = Cell(char: "\0", style: style) }
        x += width
        wrapNext = x >= columns
        if wrapNext { x = columns - 1 }
    }

    private func lineFeed() {
        wrapNext = false
        if y < rows - 1 { y += 1; return }
        lines.append(Array(repeating: blank, count: columns))
        // Drop old lines in blocks; moving the array on every line is slow.
        if lines.count > rows + history + 500 {
            let extra = lines.count - rows - history
            lines.removeFirst(extra)
            dropped += extra
        }
    }

    private var blank: Cell { Cell(char: " ", style: Style(bg: style.bg)) }

    private func erase(_ row: Int, _ range: Range<Int>) {
        let line = lines.count - rows + row
        for column in range { lines[line][column] = blank }
    }

    private func run(_ command: Unicode.Scalar) {
        let isPrivate = parameters.hasPrefix("?")
        let numbers = parameters.drop { "?>=<".contains($0) }
            .split(omittingEmptySubsequences: false) { $0 == ";" || $0 == ":" }
            .map { min(Int($0) ?? 0, 0xFFFF) }
        func number(_ index: Int, or fallback: Int = 1) -> Int {
            index < numbers.count && numbers[index] > 0 ? numbers[index] : fallback
        }
        if isPrivate {
            if numbers.contains(25) {
                if command == "h" { cursorVisible = true }
                if command == "l" { cursorVisible = false }
            }
            return
        }
        switch command {
        case "A": move(x, y - number(0))
        case "B": move(x, y + number(0))
        case "C": move(x + number(0), y)
        case "D": move(x - number(0), y)
        case "G": move(number(0) - 1, y)
        case "d": move(x, number(0) - 1)
        case "H", "f":
            move(number(1) - 1, number(0) - 1)
            if x == 0, y == 0 { restarts += 1 }
        case "J":
            let mode = number(0, or: 0)
            if mode == 2 { restarts += 1 }
            if mode == 0 { erase(y, x..<columns) }
            if mode == 1 { erase(y, 0..<x + 1) }
            let whole = mode == 0 ? y + 1..<rows : mode == 1 ? 0..<y : mode == 2 ? 0..<rows : 0..<0
            for row in whole { erase(row, 0..<columns) }
        case "K":
            let mode = number(0, or: 0)
            erase(y, mode == 0 ? x..<columns : mode == 1 ? 0..<x + 1 : 0..<columns)
        case "X": erase(y, x..<min(x + number(0), columns))
        case "m": setStyle(numbers)
        case "n" where number(0) == 6: reply("\u{1B}[\(y + 1);\(x + 1)R")
        case "c" where parameters.isEmpty: reply("\u{1B}[?6c")
        default: break
        }
    }

    private func move(_ column: Int, _ row: Int) {
        x = min(max(column, 0), columns - 1)
        y = min(max(row, 0), rows - 1)
        wrapNext = false
    }

    private func setStyle(_ numbers: [Int]) {
        var rest = (numbers.isEmpty ? [0] : numbers)[...]
        func extended() -> Int? {
            switch rest.popFirst() {
            case 5: return rest.popFirst().map { min($0, 255) }
            case 2 where rest.count >= 3:
                let rgb = rest.prefix(3).reduce(0) { $0 << 8 | min($1, 255) }
                rest = rest.dropFirst(3)
                return 1 << 24 | rgb
            default: return nil
            }
        }
        while let n = rest.popFirst() {
            switch n {
            case 0: style = Style()
            case 1: style.bold = true
            case 4: style.underline = true
            case 7: style.inverse = true
            case 22: style.bold = false
            case 24: style.underline = false
            case 27: style.inverse = false
            case 30...37: style.fg = n - 30
            case 38: style.fg = extended() ?? style.fg
            case 39: style.fg = -1
            case 40...47: style.bg = n - 40
            case 48: style.bg = extended() ?? style.bg
            case 49: style.bg = -1
            case 90...97: style.fg = n - 82
            case 100...107: style.bg = n - 92
            default: break
            }
        }
    }
}
