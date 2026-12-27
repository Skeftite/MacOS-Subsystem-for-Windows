// MSW.app: a window over the msw command for choosing and running Windows files.
import SwiftUI
import UniformTypeIdentifiers

let fileTypes = ["exe", "msi", "bat", "cmd", "lnk"]
let home = FileManager.default.homeDirectoryForCurrentUser
let mswHome = home.appendingPathComponent(".msw")

struct Program: Identifiable {
    let url: URL
    var id: String { url.path }
    var name: String { url.deletingPathExtension().lastPathComponent }
    /// For programs without an icon of their own.
    var defaultIcon: NSImage? {
        Bundle.main.image(forResource: url.pathExtension.lowercased() == "msi" ? "msi" : "exe")
    }
}

final class Model: ObservableObject {
    static let shared = Model()
    @Published var bottles = ["default"]
    @Published var bottle = UserDefaults.standard.string(forKey: "bottle") ?? "default" {
        didSet {
            UserDefaults.standard.set(bottle, forKey: "bottle")
            if bottle != oldValue { refresh() }
        }
    }
    @Published var installed: [Program] = []
    @Published var recent: [Program] = []
    @Published var icons: [String: NSImage] = [:]
    @Published var hovered: String?
    @Published var message = ""
    @Published var hasEngine = false
    @Published var busy = false
    @Published var dropping = false
    @Published var running: [Running] = []
    private var watching = false

    private var script: String {
        Bundle.main.resourceURL!.appendingPathComponent("msw").path
    }

    private var bottleFolder: URL { folder(of: bottle) }

    private func folder(of bottle: String) -> URL {
        mswHome.appendingPathComponent(bottle == "default" ? "prefix" : "bottles/\(bottle)")
    }

    /// Browses the chosen bottle's drives in MSW's own window.
    func openExplorer() {
        guard FileManager.default.fileExists(atPath: bottleFolder.appendingPathComponent("drive_c").path) else {
            message = "Bottle này chưa có ổ C:. Chạy một app hoặc mở Terminal để tạo."
            return
        }
        ExplorerController.start(bottle: bottle, root: bottleFolder)
    }

    /// Shows the chosen bottle's C: drive in Finder.
    func openDrive() {
        let drive = bottleFolder.appendingPathComponent("drive_c")
        if !NSWorkspace.shared.open(drive) {
            message = "Bottle này chưa có ổ C:. Chạy một app hoặc mở Terminal để tạo."
        }
    }

    func refresh() {
        let files = FileManager.default
        let engine = mswHome.appendingPathComponent("engine")
        hasEngine = ((try? files.contentsOfDirectory(atPath: engine.path)) ?? [])
            .contains { $0.hasSuffix(".app") }

        let folder = mswHome.appendingPathComponent("bottles")
        bottles = ["default"] + ((try? files.contentsOfDirectory(atPath: folder.path)) ?? [])
            .filter { $0.range(of: "^[A-Za-z0-9][A-Za-z0-9 _-]{0,39}$", options: .regularExpression) != nil
                && files.fileExists(atPath: folder.appendingPathComponent("\($0)/system.reg").path) }
            .sorted { $0.localizedCaseInsensitiveCompare($1) == .orderedAscending }
        if !bottles.contains(bottle) { bottle = "default" }

        // Installers leave Start Menu shortcuts: those are the installed apps.
        let root = bottleFolder
        let drive = root.appendingPathComponent("drive_c")
        var menus = [drive.appendingPathComponent("ProgramData/Microsoft/Windows/Start Menu/Programs")]
        let users = drive.appendingPathComponent("users")
        for user in (try? files.contentsOfDirectory(atPath: users.path)) ?? [] {
            menus.append(users.appendingPathComponent(
                "\(user)/AppData/Roaming/Microsoft/Windows/Start Menu/Programs"))
        }
        var found: [String: Program] = [:]
        for menu in menus {
            guard let walk = files.enumerator(at: menu, includingPropertiesForKeys: nil) else { continue }
            for case let url as URL in walk where url.pathExtension.lowercased() == "lnk" {
                let program = Program(url: url)
                if !program.name.lowercased().contains("uninstall") { found[program.name] = program }
            }
        }
        installed = found.values.sorted { $0.name.localizedCaseInsensitiveCompare($1.name) == .orderedAscending }
        recent = (UserDefaults.standard.stringArray(forKey: "recent") ?? [])
            .filter { files.fileExists(atPath: $0) }
            .map { Program(url: URL(fileURLWithPath: $0)) }
        loadIcons(bottle: root)
    }

    private func loadIcons(bottle: URL) {
        let missing = (installed + recent).map(\.url).filter { icons[$0.path] == nil }
        guard !missing.isEmpty else { return }
        DispatchQueue.global(qos: .userInitiated).async {
            for url in missing {
                guard let icon = WindowsIcon.load(url, bottle: bottle) else { continue }
                DispatchQueue.main.async { self.icons[url.path] = icon }
            }
        }
    }

    func choose() {
        let panel = NSOpenPanel()
        panel.title = "Chọn file Windows"
        panel.allowedContentTypes = fileTypes.compactMap { UTType(filenameExtension: $0) }
        panel.directoryURL = home.appendingPathComponent("Downloads")
        if panel.runModal() == .OK, let url = panel.url { open(url) }
    }

    func open(_ url: URL, in chosen: String? = nil, remember: Bool = true) {
        let bottle = chosen ?? self.bottle
        guard fileTypes.contains(url.pathExtension.lowercased()) else {
            message = "Chỉ mở được file \(fileTypes.map { "." + $0 }.joined(separator: ", "))."
            return
        }
        refresh()
        guard hasEngine else {
            message = "Chưa có engine. Bấm “Cài engine” trước."
            return
        }
        // A second click while nothing shows yet would start it twice.
        if let run = running.first(where: { $0.program.url == url && !$0.hasShownWindow && !$0.commandEnded }) {
            message = "\(run.program.url.lastPathComponent) đang khởi động rồi, hãy chờ cửa sổ của nó."
            return
        }
        // Shortcuts are listed under installed apps already.
        if remember && url.pathExtension.lowercased() != "lnk" {
            var list = UserDefaults.standard.stringArray(forKey: "recent") ?? []
            list.removeAll { $0 == url.path }
            UserDefaults.standard.set(Array(([url.path] + list).prefix(8)), forKey: "recent")
        }
        message = ""
        let ready = FileManager.default.fileExists(atPath: folder(of: bottle).appendingPathComponent("system.reg").path)
        let run = Running(program: Program(url: url), firstRun: !ready)
        running.append(run)
        if !watching { watch() }
        msw(["--bottle", bottle, url.path], folder: url.deletingLastPathComponent(), run: run.id) { error in
            if let error {
                self.running.removeAll { $0.id == run.id }
                self.message = "\(url.lastPathComponent): \(error)"
            } else if let index = self.running.firstIndex(where: { $0.id == run.id }) {
                self.running[index].names = Array(Set(WindowsPrograms.started(by: run.id).values)).sorted()
                self.running[index].commandEnded = true
                self.removeEnded()
            }
        }
    }

    private func removeEnded() {
        for run in running where run.commandEnded && run.names.isEmpty {
            message = "\(run.program.url.lastPathComponent) đã đóng."
            running.removeAll { $0.id == run.id }
        }
    }

    /// Keeps `running` up to date until it is empty.
    private func watch() {
        watching = true
        let ids = running.map(\.id)
        DispatchQueue.global(qos: .utility).async {
            let found = ids.map { id -> (UUID, [String], Bool) in
                let programs = WindowsPrograms.started(by: id)
                return (id, Array(Set(programs.values)).sorted(), WindowsPrograms.haveWindow(Set(programs.keys)))
            }
            DispatchQueue.main.async {
                for (id, names, window) in found {
                    guard let index = self.running.firstIndex(where: { $0.id == id }) else { continue }
                    if self.running[index].names != names { self.running[index].names = names }
                    if window && !self.running[index].hasShownWindow { self.running[index].hasShownWindow = true }
                }
                let before = self.running.count
                self.removeEnded()
                if self.running.count != before { self.refresh() }  // it may have installed something
                guard !self.running.isEmpty else { self.watching = false; return }
                DispatchQueue.main.asyncAfter(deadline: .now() + 1) { self.watch() }
            }
        }
    }

    /// Runs the program's own uninstaller, after asking.
    func uninstall(_ program: Program) {
        let alert = NSAlert()
        alert.alertStyle = .warning
        alert.messageText = "Gỡ “\(program.name)”?"
        alert.informativeText = "App sẽ bị xoá khỏi bottle “\(bottle == "default" ? "Mặc định" : bottle)”. " +
            "Hãy đóng app này trước khi gỡ."
        alert.addButton(withTitle: "Gỡ cài đặt").hasDestructiveAction = true
        alert.addButton(withTitle: "Huỷ")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        busy = true
        message = "Đang gỡ \(program.name)…"
        msw(["--bottle", bottle, "--uninstall", program.url.path], input: "y\n") { error in
            self.busy = false
            if let error, error.contains("no uninstaller found") {
                self.message = "Không tìm thấy trình gỡ của \(program.name)."
                self.chooseUninstall()
            } else if let error {
                self.message = error
            } else if FileManager.default.fileExists(atPath: program.url.path) {
                // Some uninstallers carry on in a window of their own.
                self.message = "Nếu trình gỡ của \(program.name) đang mở, hãy làm tiếp trong cửa sổ đó."
            } else {
                self.icons[program.id] = nil
                self.message = "Đã gỡ \(program.name)."
            }
        }
    }

    func chooseUninstall() {
        let alert = NSAlert()
        alert.messageText = "Mở danh sách gỡ cài đặt của Windows?"
        alert.informativeText = "Danh sách này có mọi app Windows đã đăng ký trình gỡ trong bottle, để bạn tự chọn."
        alert.addButton(withTitle: "Mở danh sách")
        alert.addButton(withTitle: "Huỷ")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        msw(["--bottle", bottle, "--uninstall"]) { error in if let error { self.message = error } }
    }

    func setup() {
        let alert = NSAlert()
        alert.messageText = "Tải engine Windows?"
        alert.informativeText = "Wine 11.23 (226 MB) và DXVK-macOS (3 MB) từ GitHub của Gcenx. " +
            "Đây là bản do cộng đồng build, chưa được Apple công chứng."
        alert.addButton(withTitle: "Tải và cài")
        alert.addButton(withTitle: "Huỷ")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        busy = true
        message = "Đang tải và cài engine…"
        msw(["--setup"], input: "y\ny\n") { error in
            self.busy = false
            self.message = error ?? "Đã cài engine."
            self.refresh()
        }
    }

    func addBottle() {
        let alert = NSAlert()
        alert.messageText = "Thêm bottle"
        alert.informativeText = "Mỗi bottle là một ổ C: riêng. Tạo bottle trống, " +
            "hoặc chép một bottle Wine/CrossOver có sẵn."
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 240, height: 24))
        field.placeholderString = "Tên (chữ không dấu, số, - hoặc _)"
        alert.accessoryView = field
        alert.window.initialFirstResponder = field
        alert.addButton(withTitle: "Tạo mới")
        alert.addButton(withTitle: "Chép từ thư mục…")
        alert.addButton(withTitle: "Huỷ")
        let answer = alert.runModal()
        guard answer != .alertThirdButtonReturn else { return }
        let name = field.stringValue.trimmingCharacters(in: .whitespaces)
        guard !name.isEmpty else { message = "Bottle cần có tên."; return }
        var arguments = ["--add-bottle", name]
        if answer == .alertSecondButtonReturn {
            let panel = NSOpenPanel()
            panel.title = "Chọn thư mục bottle (có drive_c bên trong)"
            panel.canChooseDirectories = true
            panel.canChooseFiles = false
            panel.showsHiddenFiles = true
            guard panel.runModal() == .OK, let url = panel.url else { return }
            arguments.append(url.path)
        }
        busy = true
        message = "Đang thêm bottle \(name)… (có thể mất vài phút)"
        msw(arguments) { error in
            self.busy = false
            self.message = error ?? "Đã thêm bottle \(name)."
            self.refresh()
            if error == nil { self.bottle = name }
        }
    }

    func setupDrivers() {
        let alert = NSAlert()
        alert.messageText = "Cài driver cho bottle “\(bottle)”?"
        alert.informativeText = "Tải Visual C++ runtime từ Microsoft (khoảng 40 MB) và DXVK nếu còn thiếu. " +
            "Driver phần cứng của Windows (.sys, .inf) không dùng được trên Mac."
        alert.addButton(withTitle: "Tải và cài")
        alert.addButton(withTitle: "Huỷ")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        busy = true
        message = "Đang cài driver…"
        msw(["--bottle", bottle, "--drivers"], input: "y\n") { error in
            self.busy = false
            self.message = error ?? "Đã cài driver."
        }
    }

    func openTerminal() {
        refresh()
        guard hasEngine else {
            message = "Chưa có engine. Bấm “Cài engine” trước."
            return
        }
        TerminalController.start(bottle: bottle)
    }

    func stopAll() {
        msw(["--shutdown"]) { error in self.message = error ?? "Đã tắt mọi app Windows." }
    }

    private func msw(_ arguments: [String], folder: URL = home, input: String? = nil,
                     run: UUID? = nil, done: @escaping (String?) -> Void) {
        try? FileManager.default.createDirectory(at: mswHome, withIntermediateDirectories: true)
        // A file, not a pipe: background Wine processes would keep a pipe open.
        let log = FileManager.default.temporaryDirectory
            .appendingPathComponent("msw-\(UUID().uuidString).log")
        FileManager.default.createFile(atPath: log.path, contents: nil)
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        process.arguments = [script] + arguments
        process.currentDirectoryURL = folder
        var environment = ProcessInfo.processInfo.environment
        environment["PYTHONDONTWRITEBYTECODE"] = "1"  // keep the signed bundle unchanged
        if let run { environment[WindowsPrograms.mark] = run.uuidString }
        process.environment = environment
        let output = try? FileHandle(forWritingTo: log)
        process.standardOutput = output
        process.standardError = output
        let pipe = Pipe()
        process.standardInput = pipe
        process.terminationHandler = { finished in
            let text = (try? String(contentsOf: log, encoding: .utf8)) ?? ""
            try? FileManager.default.removeItem(at: log)
            let error = text.split(separator: "\n").last { $0.hasPrefix("msw: ") }
            DispatchQueue.main.async {
                done(finished.terminationStatus == 0 ? nil
                     : error.map(String.init) ?? "Đã kết thúc với mã \(finished.terminationStatus).")
                self.refresh()
            }
        }
        do {
            try process.run()
            if let input { pipe.fileHandleForWriting.write(Data(input.utf8)) }
            try? pipe.fileHandleForWriting.close()
        } catch {
            done("Không chạy được msw: \(error.localizedDescription)")
        }
    }
}

struct ContentView: View {
    @ObservedObject var model = Model.shared

    var body: some View {
        VStack(spacing: 14) {
            VStack(spacing: 10) {
                Image(systemName: "arrow.down.app").font(.system(size: 40))
                    .foregroundStyle(.tint)
                Text("Kéo file .exe hoặc .msi vào đây").font(.headline)
                Button("Chọn file…") { model.choose() }
                    .buttonStyle(.borderedProminent).controlSize(.large)
            }
            .frame(maxWidth: .infinity).padding(.vertical, 22)
            .background(RoundedRectangle(cornerRadius: 12)
                .strokeBorder(model.dropping ? Color.accentColor : .secondary.opacity(0.4),
                              style: StrokeStyle(lineWidth: 2, dash: [7])))

            if !model.running.isEmpty { RunningList() }

            HStack {
                Picker("Bottle", selection: $model.bottle) {
                    ForEach(model.bottles, id: \.self) { Text($0 == "default" ? "Mặc định" : $0).tag($0) }
                }
                .fixedSize()
                Button("Thêm bottle…") { model.addBottle() }
                Spacer()
                Button("File Explorer", systemImage: "list.bullet.rectangle") { model.openExplorer() }
                Button("Terminal", systemImage: "terminal") { model.openTerminal() }
                Button("Cài driver…") { model.setupDrivers() }
            }
            .disabled(model.busy || !model.hasEngine)

            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    HStack {
                        Text("Đã cài trong bottle “\(model.bottle == "default" ? "Mặc định" : model.bottle)”")
                            .font(.headline)
                        Spacer()
                        Menu("Gỡ app", systemImage: "trash") {
                            ForEach(model.installed) { program in
                                Button("\(program.name)…") { model.uninstall(program) }
                            }
                            Divider()
                            Button("App khác…") { model.chooseUninstall() }
                        }
                        .fixedSize()
                        .disabled(model.busy || !model.hasEngine)
                        .help("Gỡ một app Windows khỏi bottle này")
                        Button("Mở ổ C:", systemImage: "folder") { model.openDrive() }
                            .help("Mở drive_c của bottle này trong Finder")
                    }
                    if model.installed.isEmpty {
                        Text("Chưa có app nào. Kéo file cài đặt vào khung ở trên để cài vào bottle này.")
                            .foregroundStyle(.secondary)
                    }
                    grid(model.installed, canUninstall: true)
                    if !model.recent.isEmpty {
                        Text("Mở gần đây").font(.headline).padding(.top, 8)
                        grid(model.recent)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }

            if !model.message.isEmpty {
                Text(model.message).font(.callout).textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            HStack {
                if !model.hasEngine {
                    Button("Cài engine") { model.setup() }.disabled(model.busy)
                }
                if model.busy { ProgressView().controlSize(.small) }
                Spacer()
                Button("Tắt tất cả") { model.stopAll() }.disabled(!model.hasEngine)
            }
            Text("Chỉ chạy file bạn tin tưởng: app Windows đọc và xoá được file trên Mac.")
                .font(.caption).foregroundStyle(.secondary)
        }
        .padding(16)
        .frame(minWidth: 600, minHeight: 520)
        .onDrop(of: [.fileURL], isTargeted: $model.dropping) { providers in
            _ = providers.first?.loadObject(ofClass: URL.self) { url, _ in
                if let url { DispatchQueue.main.async { model.open(url) } }
            }
            return true
        }
        .onAppear { model.refresh() }
        // Show what was installed or removed while another app was in front.
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            model.refresh()
        }
    }

    private func grid(_ programs: [Program], canUninstall: Bool = false) -> some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 96), spacing: 8, alignment: .top)], spacing: 8) {
            ForEach(programs) { program in
                ProgramTile(program: program, icon: model.icons[program.id], canUninstall: canUninstall) {
                    model.open(program.url)
                }
            }
        }
    }
}

struct ProgramTile: View {
    let program: Program
    let icon: NSImage?
    let canUninstall: Bool
    let run: () -> Void
    // Not @State: its macro needs all of Xcode, not only the command line tools.
    @ObservedObject var model = Model.shared

    var body: some View {
        Button(action: run) {
            VStack(spacing: 6) {
                Group {
                    if let icon = icon ?? program.defaultIcon {
                        Image(nsImage: icon).resizable().interpolation(.high).scaledToFit()
                    } else {
                        Image(systemName: "app.dashed").resizable().scaledToFit()
                            .fontWeight(.ultraLight).foregroundStyle(.secondary)
                    }
                }
                .frame(width: 56, height: 56)
                Text(program.name).font(.callout).lineLimit(2).multilineTextAlignment(.center)
                    .frame(maxWidth: .infinity)
            }
            .padding(8)
            .background(RoundedRectangle(cornerRadius: 10).fill(.primary.opacity(model.hovered == program.id ? 0.08 : 0)))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { inside in
            if inside { model.hovered = program.id } else if model.hovered == program.id { model.hovered = nil }
        }
        .help("Chạy \(program.name)")
        .contextMenu {
            Button("Chạy", action: run)
            Button("Hiện trong Finder") { NSWorkspace.shared.activateFileViewerSelecting([program.url]) }
            if canUninstall {
                Divider()
                Button("Gỡ cài đặt…", role: .destructive) { model.uninstall(program) }.disabled(model.busy)
            }
        }
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    // Files opened from Finder with "Open With > MSW".
    func application(_ application: NSApplication, open urls: [URL]) {
        urls.forEach { Model.shared.open($0) }
    }
    func applicationDidFinishLaunching(_ notification: Notification) {
        // macOS gives .exe files to the Wine inside MSW's own engine, which shows
        // its icon and opens them outside any bottle. Leave any other app alone.
        guard let type = UTType(filenameExtension: "exe"),
              let current = NSWorkspace.shared.urlForApplication(toOpen: type),
              current.path.hasPrefix(mswHome.appendingPathComponent("engine").path + "/") else { return }
        NSWorkspace.shared.setDefaultApplication(at: Bundle.main.bundleURL, toOpen: type) { _ in }
    }
    func applicationWillTerminate(_ notification: Notification) { TerminalController.closeAll() }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}

@main
struct MSWApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) var delegate
    var body: some Scene {
        Window("MSW", id: "main") { ContentView() }
            .commands {
                CommandGroup(before: .newItem) {
                    Button("Terminal mới") { Model.shared.openTerminal() }.keyboardShortcut("n")
                    Button("File Explorer mới") { Model.shared.openExplorer() }.keyboardShortcut("e")
                    Button("Tab mới") {
                        if let terminal = TerminalController.current { terminal.newTab() } else { Model.shared.openTerminal() }
                    }.keyboardShortcut("t")
                }
                CommandGroup(before: .toolbar) {
                    Button("Chữ to hơn") { TerminalController.current?.zoom(by: 1) }.keyboardShortcut("+")
                    Button("Chữ nhỏ hơn") { TerminalController.current?.zoom(by: -1) }.keyboardShortcut("-")
                    Button("Cỡ chữ gốc") { TerminalController.current?.zoom(by: nil) }.keyboardShortcut("0")
                }
            }
    }
}
