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
}

final class Model: ObservableObject {
    static let shared = Model()
    @Published var installed: [Program] = []
    @Published var recent: [Program] = []
    @Published var message = ""
    @Published var hasEngine = false
    @Published var busy = false
    @Published var dropping = false

    private var script: String {
        Bundle.main.resourceURL!.appendingPathComponent("msw").path
    }

    func refresh() {
        let files = FileManager.default
        let engine = mswHome.appendingPathComponent("engine")
        hasEngine = ((try? files.contentsOfDirectory(atPath: engine.path)) ?? [])
            .contains { $0.hasSuffix(".app") }

        // Installers leave Start Menu shortcuts: those are the installed apps.
        let drive = mswHome.appendingPathComponent("prefix/drive_c")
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
    }

    func choose() {
        let panel = NSOpenPanel()
        panel.title = "Chọn file Windows"
        panel.allowedContentTypes = fileTypes.compactMap { UTType(filenameExtension: $0) }
        panel.directoryURL = home.appendingPathComponent("Downloads")
        if panel.runModal() == .OK, let url = panel.url { open(url) }
    }

    func open(_ url: URL) {
        guard fileTypes.contains(url.pathExtension.lowercased()) else {
            message = "Chỉ mở được file \(fileTypes.map { "." + $0 }.joined(separator: ", "))."
            return
        }
        refresh()
        guard hasEngine else {
            message = "Chưa có engine. Bấm “Cài engine” trước."
            return
        }
        // Shortcuts are listed under installed apps already.
        if url.pathExtension.lowercased() != "lnk" {
            var list = UserDefaults.standard.stringArray(forKey: "recent") ?? []
            list.removeAll { $0 == url.path }
            UserDefaults.standard.set(Array(([url.path] + list).prefix(8)), forKey: "recent")
        }
        message = "Đang chạy \(url.lastPathComponent)… (lần đầu có thể mất vài phút)"
        msw([url.path], folder: url.deletingLastPathComponent()) { error in
            self.message = error ?? "\(url.lastPathComponent) đã đóng."
        }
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

    func stopAll() {
        msw(["--shutdown"]) { error in self.message = error ?? "Đã tắt mọi app Windows." }
    }

    private func msw(_ arguments: [String], folder: URL = home, input: String? = nil,
                     done: @escaping (String?) -> Void) {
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
                done(finished.terminationStatus == 0 ? nil : error.map(String.init))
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

            List {
                Section("Đã cài") {
                    if model.installed.isEmpty {
                        Text("Chưa có app nào").foregroundStyle(.secondary)
                    }
                    ForEach(model.installed) { row($0, icon: "app.fill") }
                }
                if !model.recent.isEmpty {
                    Section("Mở gần đây") {
                        ForEach(model.recent) { row($0, icon: "clock") }
                    }
                }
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
        .frame(minWidth: 420, minHeight: 520)
        .onDrop(of: [.fileURL], isTargeted: $model.dropping) { providers in
            _ = providers.first?.loadObject(ofClass: URL.self) { url, _ in
                if let url { DispatchQueue.main.async { model.open(url) } }
            }
            return true
        }
        .onAppear { model.refresh() }
    }

    private func row(_ program: Program, icon: String) -> some View {
        HStack {
            Label(program.name, systemImage: icon).help(program.url.path)
            Spacer()
            Button("Chạy") { model.open(program.url) }
        }
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    // Files opened from Finder with "Open With > MSW".
    func application(_ application: NSApplication, open urls: [URL]) {
        urls.forEach { Model.shared.open($0) }
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}

@main
struct MSWApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) var delegate
    var body: some Scene {
        Window("MSW", id: "main") { ContentView() }
    }
}
