// Checks app/Screen.swift; run by test_app.py.
import Foundation

var failures = 0
func check<T: Equatable>(_ got: T, _ want: T, _ what: String) {
    if got != want { failures += 1; print("FAIL \(what): got \(got), want \(want)") }
}
func screen(_ text: String, _ columns: Int = 20, _ rows: Int = 4, history: Int = 5000) -> Screen {
    let s = Screen(columns: columns, rows: rows, history: history)
    s.feed(text.utf8)
    return s
}
func all(_ s: Screen) -> String {
    s.text(from: Position(line: 0, column: 0), to: Position(line: s.lines.count - 1, column: s.columns))
}

@main struct Tests {
    static func main() {
        // Bytes recorded from Wine 11.23.
        var s = screen("\u{1B}]0;C:\\windows\\cmd.exe\u{07}\u{1B}[?25lWindows\r\r\n\u{1B}[?25h\r\r\nZ:\\>")
        check(all(s), "Windows\n\nZ:\\>\n", "prompt")
        check(s.title, "C:\\windows\\cmd.exe", "title")
        check(s.cursor, Position(line: 2, column: 4), "cursor")
        check(s.cursorVisible, true, "cursor shown")
        s.feed("echo ac\u{1B}[?25l\u{1B}[7D\u{1B}[K".utf8)
        check(all(s), "Windows\n\nZ:\\>\n", "Esc clears the typed line")
        check(s.cursorVisible, false, "cursor hidden")

        s = screen("abcde\r\r\nfg", 5, 3)
        check(all(s), "abcde\nfg\n", "a full line does not wrap early")
        s = screen("abcdefg", 5, 3)
        check(all(s), "abcde\nfg\n", "a long line wraps")

        s = screen("1\r\n2\r\n3\r\n4\r\n5", 5, 3)
        check(all(s), "1\n2\n3\n4\n5", "scrollback")
        s.feed("\u{1B}[HX".utf8)
        check(all(s), "1\n2\nX\n4\n5", "home is the screen, not the scrollback")

        s = screen("\u{1B}[93m\u{1B}[44mA\u{1B}[mB\u{1B}[38;5;200mC\u{1B}[48;2;1;2;3mD")
        check(s.lines[0][0].style, Style(fg: 11, bg: 4), "16 colours")
        check(s.lines[0][1].style, Style(), "reset")
        check(s.lines[0][2].style.fg, 200, "256 colours")
        check(s.lines[0][3].style.bg, 1 << 24 | 0x010203, "true colour")

        s = Screen(columns: 20, rows: 4)
        for byte in "tiếng Việt 漢".utf8 { s.feed([byte]) }
        check(all(s), "tiếng Việt 漢\n\n\n", "UTF-8 split between reads")
        check(s.x, 12, "one cell for each character")
        s = screen("a😀b")
        check(s.x, 4, "emoji take two cells")
        check(all(s), "a😀b\n\n\n", "emoji copied once")
        s = Screen(columns: 20, rows: 4)
        s.feed([0x61, 0xFF, 0xC3, 0x62])
        check(s.lines[0][3].char, "b", "bad UTF-8 does not swallow text")

        s = screen("abc\u{1B}[2;1Hdef\u{1B}[K")
        check(s.restarts, 0, "ordinary output is not a new picture")
        s = screen("abc\r\ndef\u{1B}[2J\u{1B}[H")
        check(s.restarts > 0, true, "a cleared screen is a new picture")
        check(all(s), "\n\n\n", "clear")
        s = screen("\u{1B}[999;999H\u{1B}[99999999999999999999Cz\u{1B}[0;0H\u{1B}[;H\u{1B}[99A")
        check(s.cursor, Position(line: 0, column: 0), "moves stay on the screen")
        var answer = ""
        s = Screen(columns: 9, rows: 3)
        s.reply = { answer += $0 }
        s.feed("ab\u{1B}[6n".utf8)
        check(answer, "\u{1B}[1;3R", "cursor report")

        s = Screen(columns: 5, rows: 3, history: 10)
        for i in 0..<2000 { s.feed("\(i)\r\n".utf8) }
        check(s.lines.count <= 513, true, "history is limited")
        check(s.dropped + s.lines.count, 2001, "dropped lines are counted")
        check(s.text(from: Position(line: 0, column: 0), to: Position(line: 0, column: 5)),
              "\(s.dropped)", "the oldest lines go first")
        check(s.text(from: Position(line: 9999, column: 0), to: Position(line: 10000, column: 1)), "", "text out of range")

        // Random bytes must never crash it.
        var random = SystemRandomNumberGenerator()
        let common = Array("\u{1B}[;?0123456789ABCDGHJKXdfhlmn]\r\n\u{08}\u{07} x".utf8)
        for _ in 0..<300 {
            let s = Screen(columns: Int.random(in: 1...12), rows: Int.random(in: 1...6), history: 5)
            s.feed((0..<2000).map { _ in Bool.random(using: &random) ? common.randomElement()! : UInt8.random(in: 0...255) })
            _ = all(s)
        }
        print(failures == 0 ? "ok" : "\(failures) failed")
        exit(failures == 0 ? 0 : 1)
    }
}
