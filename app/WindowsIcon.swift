// Finds the icon of a Windows program: follows .lnk shortcuts, reads .ico and .exe files.
import AppKit

/// Little-endian reads that return nil past the end: these files may be damaged.
struct Bytes {
    let data: Data
    init(_ data: Data) { self.data = data }

    func slice(_ offset: Int, _ count: Int) -> Data? {
        guard offset >= 0, count >= 0, offset <= data.count, count <= data.count - offset else { return nil }
        return data.subdata(in: data.startIndex + offset..<data.startIndex + offset + count)
    }
    func u16(_ offset: Int) -> Int? { slice(offset, 2).map { Int($0[0]) | Int($0[1]) << 8 } }
    func u32(_ offset: Int) -> Int? {
        guard let low = u16(offset), let high = u16(offset + 2) else { return nil }
        return low | high << 16
    }
}

struct Shortcut {
    var target: String?
    var icon: String?
    var iconIndex = 0

    init?(_ data: Data) {
        let file = Bytes(data)
        guard file.u32(0) == 0x4C, file.u32(4) == 0x21401, let flags = file.u32(20),
              let index = file.u32(56) else { return nil }
        iconIndex = Int(Int32(truncatingIfNeeded: index))
        var at = 0x4C
        if flags & 1 != 0 {  // a list of shell items
            guard let size = file.u16(at) else { return nil }
            at += 2 + size
        }
        if flags & 2 != 0 {  // where the target is
            guard let size = file.u32(at), let header = file.u32(at + 4), let kind = file.u32(at + 8)
            else { return nil }
            let info = Bytes(file.slice(at, size) ?? Data())
            if kind & 1 != 0 {
                if header >= 0x24, let start = info.u32(28), start > 0 {
                    target = Self.wide(info, start)
                } else if let start = info.u32(16), start > 0, start < info.data.count {
                    let text = info.data.dropFirst(start).prefix { $0 != 0 }
                    target = String(data: Data(text), encoding: .windowsCP1252)
                }
            }
            at += size
        }
        // Name, relative path, working folder, arguments, icon: each only if its flag is set.
        for flag in [4, 8, 0x10, 0x20, 0x40] where flags & flag != 0 {
            guard let count = file.u16(at) else { break }
            let size = flags & 0x80 != 0 ? count * 2 : count
            guard let text = file.slice(at + 2, size) else { break }
            if flag == 0x40 {
                icon = String(data: text, encoding: flags & 0x80 != 0 ? .utf16LittleEndian : .windowsCP1252)?
                    .trimmingCharacters(in: ["\0"])
            }
            at += 2 + size
        }
    }

    private static func wide(_ info: Bytes, _ start: Int) -> String {
        var units: [UInt16] = [], at = start
        while let unit = info.u16(at), unit != 0 { units.append(UInt16(unit)); at += 2 }
        return String(decoding: units, as: UTF16.self)
    }
}

enum WindowsIcon {
    /// The icon of a program or shortcut, or nil. `bottle` is the folder that holds drive_c.
    static func load(_ url: URL, bottle: URL) -> NSImage? {
        guard url.pathExtension.lowercased() == "lnk" else { return image(url, 0) }
        guard let data = try? Data(contentsOf: url), let link = Shortcut(data) else { return nil }
        if let path = link.icon, let file = macURL(path, bottle: bottle), let found = image(file, link.iconIndex) {
            return found
        }
        return link.target.flatMap { macURL($0, bottle: bottle) }.flatMap { image($0, 0) }
    }

    /// The Mac file behind a Windows path such as C:\Program Files\App\app.exe.
    static func macURL(_ path: String, bottle: URL) -> URL? {
        var path = path
        for name in ["%SystemRoot%", "%windir%"] {
            path = path.replacingOccurrences(of: name, with: "C:\\windows", options: .caseInsensitive)
        }
        for (name, folder) in [("%ProgramFiles(x86)%", "C:\\Program Files (x86)"), ("%ProgramFiles%", "C:\\Program Files")] {
            path = path.replacingOccurrences(of: name, with: folder, options: .caseInsensitive)
        }
        let parts = path.split(whereSeparator: { $0 == "\\" || $0 == "/" }).map(String.init)
        guard let drive = parts.first?.lowercased(), drive.count == 2, drive.last == ":",
              drive.first!.isASCII, drive.first!.isLetter, !parts.contains("..") else { return nil }
        let root = drive == "c:" ? bottle.appendingPathComponent("drive_c")
            : bottle.appendingPathComponent("dosdevices/\(drive)")
        return parts.dropFirst().reduce(root) { $0.appendingPathComponent($1) }
    }

    private static func image(_ url: URL, _ index: Int) -> NSImage? {
        guard let data = try? Data(contentsOf: url, options: .mappedIfSafe) else { return nil }
        // Installers may name an icon file .exe, so go by the contents.
        let file = Bytes(data)
        let icon = file.u16(0) == 0x5A4D ? fromProgram(file, index) : file.u32(0) == 0x10000 ? data : nil
        guard let icon, let image = NSImage(data: icon),
              let best = image.representations.max(by: { $0.pixelsWide < $1.pixelsWide }) else { return nil }
        let result = NSImage(size: NSSize(width: best.pixelsWide, height: best.pixelsHigh))
        result.addRepresentation(best)
        return result
    }

    /// An .ico file made from the icon resources of an .exe or .dll.
    static func fromProgram(_ file: Bytes, _ index: Int) -> Data? {
        guard let pe = file.u32(0x3C), file.u32(pe) == 0x4550, let count = file.u16(pe + 6),
              let optional = file.u16(pe + 20), let magic = file.u16(pe + 24),
              let resources = file.u32(pe + 24 + (magic == 0x20B ? 112 : 96) + 16), resources > 0
        else { return nil }
        let sections = (0..<min(count, 96)).compactMap { n -> (Int, Int, Int)? in
            let at = pe + 24 + optional + n * 40
            guard let address = file.u32(at + 12), let size = file.u32(at + 16), let raw = file.u32(at + 20)
            else { return nil }
            return (address, size, raw)
        }
        func offset(_ address: Int) -> Int? {
            sections.first { address >= $0.0 && address < $0.0 + $0.1 }.map { address - $0.0 + $0.2 }
        }
        guard let root = offset(resources) else { return nil }

        // The resource tree has three levels: type, name, language.
        func children(_ table: Int) -> [(id: Int, at: Int)] {
            guard let named = file.u16(root + table + 12), let ids = file.u16(root + table + 14) else { return [] }
            return (0..<min(named + ids, 4096)).compactMap { n in
                let at = root + table + 16 + n * 8
                guard let id = file.u32(at), let child = file.u32(at + 4) else { return nil }
                return (id, child)
            }
        }
        func names(_ type: Int) -> [(id: Int, at: Int)] {
            children(0).first { $0.id == type && $0.at >> 31 == 1 }.map { children($0.at & 0x7FFF_FFFF) } ?? []
        }
        func contents(_ name: Int) -> Data? {
            guard name >> 31 == 1, let leaf = children(name & 0x7FFF_FFFF).first?.at, leaf >> 31 == 0,
                  let address = file.u32(root + leaf), let size = file.u32(root + leaf + 4),
                  let at = offset(address) else { return nil }
            return file.slice(at, size)
        }

        let groups = names(14)
        // A negative index is a resource number, otherwise it counts from zero.
        let chosen = index < 0 ? groups.first { $0.id == -index } : groups.indices.contains(index) ? groups[index] : nil
        guard let group = (chosen ?? groups.first).flatMap({ contents($0.at) }).map(Bytes.init),
              let entries = group.u16(4) else { return nil }
        let icons = names(3)
        var pictures: [(Data, Data)] = []
        for n in 0..<min(entries, 64) {
            let at = 6 + n * 14
            guard let header = group.slice(at, 8), let id = group.u16(at + 12),
                  let picture = icons.first(where: { $0.id == id }).flatMap({ contents($0.at) }) else { continue }
            pictures.append((header, picture))
        }
        guard !pictures.isEmpty else { return nil }

        func little(_ value: Int, _ bytes: Int) -> Data { Data((0..<bytes).map { UInt8(value >> ($0 * 8) & 255) }) }
        var result = little(0, 2) + little(1, 2) + little(pictures.count, 2)
        var start = 6 + pictures.count * 16
        for (header, picture) in pictures {
            result += header + little(picture.count, 4) + little(start, 4)
            start += picture.count
        }
        return pictures.reduce(result) { $0 + $1.1 }
    }
}
