// The drives of a bottle as Mac folders, without Wine; Explorer.swift shows them.
import Foundation

struct WindowsDrives {
    struct Drive: Identifiable {
        let letter: String
        let root: URL
        var id: String { letter }
    }
    let drives: [Drive]

    /// A bottle keeps its drives as links such as "dosdevices/d:".
    init(bottle: URL) {
        var found = [Drive(letter: "C", root: bottle.appendingPathComponent("drive_c"))]
        let links = bottle.appendingPathComponent("dosdevices")
        for name in ((try? FileManager.default.contentsOfDirectory(atPath: links.path)) ?? []).sorted()
        where name.count == 2 && name.hasSuffix(":") && name.lowercased() != "c:" {
            let root = links.appendingPathComponent(name).resolvingSymlinksInPath()
            guard Self.isFolder(root) else { continue }  // an unplugged disk
            found.append(Drive(letter: String(name.prefix(1)).uppercased(), root: root))
        }
        drives = found
    }

    static func isFolder(_ url: URL) -> Bool {
        var folder: ObjCBool = false
        return FileManager.default.fileExists(atPath: url.path, isDirectory: &folder) && folder.boolValue
    }

    private func place(_ url: URL) -> (drive: Drive, parts: [String])? {
        let path = url.standardizedFileURL.pathComponents
        return drives.filter { path.starts(with: $0.root.standardizedFileURL.pathComponents) }
            .max { $0.root.standardizedFileURL.pathComponents.count < $1.root.standardizedFileURL.pathComponents.count }
            .map { ($0, Array(path.dropFirst($0.root.standardizedFileURL.pathComponents.count))) }
    }

    /// C:\users\me for the folder drive_c/users/me.
    func windowsPath(_ url: URL) -> String {
        guard let (drive, parts) = place(url) else { return url.path }
        return "\(drive.letter):\\" + parts.joined(separator: "\\")
    }

    func url(_ path: String) -> URL? {
        let path = path.trimmingCharacters(in: CharacterSet(charactersIn: " \"\t\n"))
        if path.hasPrefix("/") { return URL(fileURLWithPath: path) }
        guard path.dropFirst().first == ":",
              let drive = drives.first(where: { $0.letter == path.prefix(1).uppercased() }) else { return nil }
        var parts: [String] = []
        for part in path.dropFirst(2).split(whereSeparator: { $0 == "\\" || $0 == "/" }) where part != "." {
            if part == ".." { _ = parts.popLast() } else { parts.append(String(part)) }
        }
        return parts.reduce(drive.root) { $0.appendingPathComponent($1) }
    }

    /// The folder above, or nil at the top of a drive.
    func parent(_ url: URL) -> URL? {
        guard let (_, parts) = place(url), !parts.isEmpty else { return nil }
        return url.deletingLastPathComponent()
    }

    /// What Windows or the Mac needs: not to be renamed or put in the Trash.
    func isProtected(_ url: URL) -> Bool {
        guard let (drive, parts) = place(url), parts.count > 1 else { return true }
        if (try? url.resourceValues(forKeys: [.isSymbolicLinkKey]))?.isSymbolicLink == true { return true }
        if url.standardizedFileURL.path == NSHomeDirectory() { return true }
        guard drive.letter == "C" else { return false }
        let first = parts[0].lowercased()
        return first == "windows" || (first == "users" && parts.count == 2)
    }
}

struct WindowsFile: Identifiable {
    let url: URL
    let isFolder: Bool
    let size: Int
    let modified: Date
    var id: String { url.path }
    var name: String { url.lastPathComponent }
    var type: String { url.pathExtension.lowercased() }

    static func list(_ folder: URL, hidden: Bool) throws -> [WindowsFile] {
        // By path: that follows a link, such as Desktop, and keeps its Windows path.
        try FileManager.default.contentsOfDirectory(atPath: folder.path)
            .filter { hidden || !$0.hasPrefix(".") }
            .map { name in
                let url = folder.appendingPathComponent(name)
                let real = url.resolvingSymlinksInPath()
                let values = try? real.resourceValues(forKeys: [.fileSizeKey, .contentModificationDateKey])
                return WindowsFile(url: url, isFolder: WindowsDrives.isFolder(real), size: values?.fileSize ?? 0,
                                   modified: values?.contentModificationDate ?? .distantPast)
            }
    }

    enum Order { case name, modified, type, size }

    /// Folders come first, as on Windows.
    static func sorted(_ files: [WindowsFile], by order: Order, ascending: Bool) -> [WindowsFile] {
        files.sorted { a, b in
            if a.isFolder != b.isFolder { return a.isFolder }
            let names = a.name.localizedStandardCompare(b.name)
            let result: ComparisonResult
            switch order {
            case .name: result = names
            case .modified: result = a.modified == b.modified ? names : a.modified < b.modified ? .orderedAscending : .orderedDescending
            case .type: result = a.type == b.type ? names : a.type < b.type ? .orderedAscending : .orderedDescending
            case .size: result = a.size == b.size ? names : a.size < b.size ? .orderedAscending : .orderedDescending
            }
            return result == (ascending ? .orderedAscending : .orderedDescending)
        }
    }

    /// Why Windows would not accept a name, or nil.
    static func problem(withName name: String) -> String? {
        let reserved = ["con", "prn", "aux", "nul"] + (1...9).flatMap { ["com\($0)", "lpt\($0)"] }
        if name.isEmpty { return String(localized: "The name cannot be empty.") }
        if name.rangeOfCharacter(from: CharacterSet(charactersIn: "<>:\"/\\|?*").union(.controlCharacters)) != nil {
            return String(localized: "A name cannot contain < > : \" / \\ | ? *")
        }
        if name.hasSuffix(".") || name.hasSuffix(" ") { return String(localized: "A name cannot end with a period or a space.") }
        if reserved.contains(name.split(separator: ".").first.map { $0.lowercased() } ?? "") {
            return String(localized: "Windows does not allow this name.")
        }
        return nil
    }

    /// A place in the folder that no file has yet: a.txt, a (2).txt, a (3).txt.
    static func free(_ name: String, in folder: URL) -> URL {
        let wanted = folder.appendingPathComponent(name)
        var url = wanted
        var number = 2
        while (try? url.checkResourceIsReachable()) == true {
            let base = wanted.deletingPathExtension().lastPathComponent
            let end = wanted.pathExtension.isEmpty ? "" : "." + wanted.pathExtension
            url = folder.appendingPathComponent("\(base) (\(number))\(end)")
            number += 1
        }
        return url
    }
}
