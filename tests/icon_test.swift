// Checks app/WindowsIcon.swift; run by test_app.py.
import AppKit

func le(_ value: Int, _ bytes: Int) -> Data { Data((0..<bytes).map { UInt8(value >> ($0 * 8) & 255) }) }
func wide(_ text: String) -> Data { text.data(using: .utf16LittleEndian)! }

func shortcut(target: String, icon: String?, index: Int = 0) -> Data {
    var d = le(0x4C, 4) + le(0x21401, 4) + Data(count: 12) + le(2 | 0x80 | (icon == nil ? 0 : 0x40), 4)
    d += Data(count: 32) + le(index, 4) + Data(count: 16)
    let path = target.data(using: .windowsCP1252)! + Data([0])
    d += le(28 + path.count, 4) + le(28, 4) + le(1, 4) + le(0, 4) + le(28, 4) + le(0, 8) + path
    if let icon { d += le(icon.utf16.count, 2) + wide(icon) }
    return d
}

/// An .exe holding one icon group for each picture; group numbers start at 10.
func program(_ pictures: [Data]) -> Data {
    func table(_ entries: [(Int, Int)]) -> Data {
        entries.reduce(Data(count: 12) + le(0, 2) + le(entries.count, 2)) { $0 + le($1.0, 4) + le($1.1, 4) }
    }
    let n = pictures.count, dir = 1 << 31, one = 24, name = 16 + 8 * n
    let icons = 32, groups = icons + name, iconLangs = groups + name, groupLangs = iconLangs + n * one
    let leaves = groupLangs + n * one, body = leaves + 2 * n * 16
    var blobs = Data(), leaf = Data()
    let contents = pictures + pictures.enumerated().map { i, p in
        le(0, 2) + le(1, 2) + le(1, 2) + Data([16, 16, 0, 0]) + le(1, 2) + le(32, 2) + le(p.count, 4) + le(i + 1, 2)
    }
    for c in contents { leaf += le(0x1000 + body + blobs.count, 4) + le(c.count, 4) + le(0, 8); blobs += c }
    var r = table([(3, dir | icons), (14, dir | groups)])
    r += table((0..<n).map { ($0 + 1, dir | iconLangs + $0 * one) })
    r += table((0..<n).map { ($0 + 10, dir | groupLangs + $0 * one) })
    for i in 0..<2 * n { r += table([(1033, leaves + i * 16)]) }
    r += leaf + blobs
    var d = le(0x5A4D, 2) + Data(count: 58) + le(64, 4) + le(0x4550, 4) + le(0x8664, 2) + le(1, 2)
    d += Data(count: 12) + le(240, 2) + le(0, 2) + le(0x20B, 2) + Data(count: 126) + le(0x1000, 4) + le(r.count, 4) + Data(count: 104)
    d += Data(count: 8) + le(r.count, 4) + le(0x1000, 4) + le(r.count, 4) + le(d.count + 40, 4) + Data(count: 16)
    return d + r
}
func png(_ size: Int) -> Data {
    NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: size, pixelsHigh: size, bitsPerSample: 8, samplesPerPixel: 4,
                     hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        .representation(using: .png, properties: [:])!
}

@main struct Tests {
    static func main() throws {
        var failures = 0
        func check(_ ok: Bool, _ what: String) { if !ok { failures += 1; print("FAIL \(what)") } }
        let bottle = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let folder = bottle.appendingPathComponent("drive_c/Program Files/App")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: bottle) }
        let exe = program([png(16), png(48)])
        try exe.write(to: folder.appendingPathComponent("app.exe"))
        func width(_ link: Data) throws -> CGFloat? {
            let url = bottle.appendingPathComponent("a.lnk")
            try link.write(to: url)
            return WindowsIcon.load(url, bottle: bottle)?.size.width
        }
        let path = "C:\\Program Files\\App\\app.exe"
        check(try width(shortcut(target: path, icon: nil)) == 16, "icon of the target")
        check(try width(shortcut(target: "C:\\none.exe", icon: path + "\0", index: 1)) == 48, "second icon")
        check(try width(shortcut(target: path, icon: "%ProgramFiles%\\App\\app.exe", index: -11)) == 48, "icon by number")
        check(try width(shortcut(target: path, icon: "C:\\gone.ico")) == 16, "falls back to the target")
        check(try width(shortcut(target: "C:\\none.exe", icon: nil)) == nil, "missing program")
        check(WindowsIcon.macURL("C:\\..\\..\\x", bottle: bottle) == nil, "no way out of the drive")
        check(WindowsIcon.macURL("\\\\server\\x", bottle: bottle) == nil, "network paths")

        // Damaged files must never crash it.
        let link = shortcut(target: path, icon: path)
        for source in [exe, link] {
            for _ in 0..<3000 {
                var bad = source.prefix(Int.random(in: 0...source.count))
                for _ in 0..<Int.random(in: 0...6) where !bad.isEmpty { bad[Int.random(in: 0..<bad.count)] = .random(in: 0...255) }
                _ = Shortcut(Data(bad))
                _ = WindowsIcon.fromProgram(Bytes(Data(bad)), Int.random(in: -12...3))
            }
        }
        print(failures == 0 ? "ok" : "\(failures) failed")
        exit(failures == 0 ? 0 : 1)
    }
}
