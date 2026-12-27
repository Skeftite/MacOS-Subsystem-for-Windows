// Checks app/WindowsFiles.swift; run by test_app.py.
import Foundation

@main struct Test {
    static func main() throws {
        var failed = false
        func check(_ ok: Bool, _ what: String) { if !ok { print("FAILED:", what); failed = true } }
        let files = FileManager.default
        let top = files.temporaryDirectory.appendingPathComponent(UUID().uuidString).resolvingSymlinksInPath()
        defer { try? files.removeItem(at: top) }
        let bottle = top.appendingPathComponent("bottle"), disk = top.appendingPathComponent("disk")
        let c = bottle.appendingPathComponent("drive_c")
        for folder in ["windows/system32", "users/me", "Program Files/App"] {
            try files.createDirectory(at: c.appendingPathComponent(folder), withIntermediateDirectories: true)
        }
        try files.createDirectory(at: disk.appendingPathComponent("Games"), withIntermediateDirectories: true)
        let links = bottle.appendingPathComponent("dosdevices")
        try files.createDirectory(at: links, withIntermediateDirectories: true)
        for (name, target) in [("c:", "../drive_c"), ("d:", disk.path), ("d::", "/dev/null"), ("e:", "/no/such/disk"), ("z:", "/")] {
            try files.createSymbolicLink(atPath: links.appendingPathComponent(name).path, withDestinationPath: target)
        }
        let desktop = c.appendingPathComponent("users/me/Desktop")
        try files.createSymbolicLink(atPath: desktop.path, withDestinationPath: disk.path)

        let drives = WindowsDrives(bottle: bottle)
        check(drives.drives.map(\.letter) == ["C", "D", "Z"], "drives \(drives.drives.map(\.letter))")
        let app = c.appendingPathComponent("Program Files/App")
        check(drives.windowsPath(app) == "C:\\Program Files\\App", "path \(drives.windowsPath(app))")
        check(drives.windowsPath(c) == "C:\\", "top of C:")
        check(drives.windowsPath(disk.appendingPathComponent("Games")) == "D:\\Games", "path on D:")
        check(drives.windowsPath(URL(fileURLWithPath: "/usr/bin")) == "Z:\\usr\\bin", "path on Z:")
        check(drives.windowsPath(desktop) == "C:\\users\\me\\Desktop", "a link keeps its Windows path")
        check(drives.url("c:/Program Files/./x/../App")?.path == app.path, "typed path")
        check(drives.url("C:\\..\\..\\..")?.path == c.path, "cannot leave a drive")
        check(drives.url("Q:\\x") == nil && drives.url("hello") == nil, "unknown path")
        check(drives.parent(c) == nil && drives.parent(app)?.lastPathComponent == "Program Files", "parent")

        for (path, expected) in [("C:\\", true), ("C:\\windows", true), ("C:\\windows\\system32", true), ("C:\\Program Files", true),
                                 ("C:\\Program Files\\App", false), ("C:\\users\\me", true), ("C:\\users\\me\\Desktop", true),
                                 ("Z:\\usr", true), ("D:\\Games\\x", false)] {
            check(drives.isProtected(drives.url(path)!) == expected, "protected \(path)")
        }
        check(drives.isProtected(files.homeDirectoryForCurrentUser), "home folder")

        try Data(count: 5).write(to: disk.appendingPathComponent("b10.txt"))
        try Data(count: 9).write(to: disk.appendingPathComponent("b9.exe"))
        try Data().write(to: disk.appendingPathComponent(".secret"))
        let list = try WindowsFile.list(desktop, hidden: false)
        func names(_ order: WindowsFile.Order, _ up: Bool) -> [String] { WindowsFile.sorted(list, by: order, ascending: up).map(\.name) }
        check(names(.name, true) == ["Games", "b9.exe", "b10.txt"], "by name \(names(.name, true))")
        check(names(.size, false) == ["Games", "b9.exe", "b10.txt"], "by size \(names(.size, false))")
        check(names(.type, false) == ["Games", "b10.txt", "b9.exe"], "by type \(names(.type, false))")
        check(try WindowsFile.list(disk, hidden: true).count == 4, "hidden files")
        let users = try WindowsFile.list(c.appendingPathComponent("users/me"), hidden: false)
        check(users.first?.isFolder == true, "a link to a folder is a folder")

        for bad in ["", "a:b", "a/b", "con", "NUL.txt", "a.", "x?"] { check(WindowsFile.problem(withName: bad) != nil, "name \(bad)") }
        for good in ["a b.txt", "Tài liệu", "console"] { check(WindowsFile.problem(withName: good) == nil, "name \(good)") }
        check(WindowsFile.free("b10.txt", in: disk).lastPathComponent == "b10 (2).txt", "free name")
        check(WindowsFile.free("new.txt", in: disk).lastPathComponent == "new.txt", "unused name")
        exit(failed ? 1 : 0)
    }
}
