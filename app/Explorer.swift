// File Explorer: a Mac window for the drives of a bottle, laid out as on Windows.
// Wine only starts when a Windows file is opened.
import AppKit
import SwiftUI
import UniformTypeIdentifiers

final class ExplorerModel: ObservableObject {
    let bottle: String
    let root: URL
    let drives: WindowsDrives
    let quick: [(name: String, symbol: String, url: URL)]
    static var pasteboard = NSPasteboard.general
    /// The page with the drives, "This PC", which is not a folder.
    static let computer = URL(string: "computer:")!
    static let folderColor = Color(red: 1, green: 0.78, blue: 0.27)
    @Published var folder = computer
    @Published var typing = false
    @Published var largeIcons = UserDefaults.standard.bool(forKey: "explorerLargeIcons") {
        didSet { UserDefaults.standard.set(largeIcons, forKey: "explorerLargeIcons") }
    }
    @Published private var cut: (urls: Set<URL>, change: Int) = ([], 0)
    @Published var address = ""
    @Published var search = ""
    @Published var files: [WindowsFile] = []
    @Published var selection: Set<String> = []
    @Published var icons: [String: NSImage] = [:]
    @Published var error = ""
    @Published var loading = false
    @Published var order = [KeyPathComparator(\WindowsFile.name)]
    @Published var hidden = false { didSet { reload() } }
    @Published private(set) var back: [URL] = []
    @Published private(set) var forward: [URL] = []
    var titleChanged: (String) -> Void = { _ in }
    private var watcher: DispatchSourceFileSystemObject?
    private var asked: Set<String> = []

    init(bottle: String, root: URL) {
        self.bottle = bottle
        self.root = root
        drives = WindowsDrives(bottle: root)
        let user = root.appendingPathComponent("drive_c/users/\(NSUserName())")
        quick = [("Desktop", "menubar.dock.rectangle", "Desktop"), ("Tải về", "arrow.down.circle", "Downloads"),
                 ("Tài liệu", "doc.text", "Documents"), ("Ảnh", "photo", "Pictures")]
            .map { ($0.0, $0.1, user.appendingPathComponent($0.2)) }
    }

    var shown: [WindowsFile] {
        let found = search.isEmpty ? files : files.filter { $0.name.localizedStandardContains(search) }
        let first = order.first ?? KeyPathComparator(\WindowsFile.name)
        let by: WindowsFile.Order = first.keyPath == \WindowsFile.modified ? .modified
            : first.keyPath == \WindowsFile.type ? .type : first.keyPath == \WindowsFile.size ? .size : .name
        return WindowsFile.sorted(found, by: by, ascending: first.order == .forward)
    }
    var selected: [WindowsFile] { files.filter { selection.contains($0.id) } }
    var isComputer: Bool { folder == Self.computer }
    var parent: URL? { isComputer ? nil : drives.parent(folder) ?? Self.computer }

    func name(_ drive: WindowsDrives.Drive) -> String {
        let name = drive.letter == "C" ? "Windows" : drive.root.path == "/" ? "Mac" : drive.root.lastPathComponent
        return "\(name) (\(drive.letter):)"
    }

    /// The places from "This PC" down to this folder.
    var trail: [(name: String, url: URL)] {
        var places: [(String, URL)] = []
        var url = folder
        while url != Self.computer {
            let above = drives.parent(url)
            places.append((above == nil ? drives.drives.first { drives.windowsPath($0.root) == drives.windowsPath(url) }.map(name)
                           ?? drives.windowsPath(url) : url.lastPathComponent, url))
            url = above ?? Self.computer
        }
        return [("PC này", Self.computer)] + places.reversed()
    }

    func go(_ url: URL) {
        guard url != folder else { return reload() }
        back.append(folder)
        forward = []
        show(url)
    }
    func goBack() {
        guard let url = back.popLast() else { return }
        forward.append(folder)
        show(url)
    }
    func goForward() {
        guard let url = forward.popLast() else { return }
        back.append(folder)
        show(url)
    }
    func goUp() { if let parent { go(parent) } }

    func goToAddress() {
        typing = false
        if ["pc này", "this pc"].contains(address.lowercased()) { return go(Self.computer) }
        guard let url = drives.url(address), FileManager.default.fileExists(atPath: url.path) else {
            error = "Không tìm thấy “\(address)”."
            return
        }
        if WindowsDrives.isFolder(url) { go(url) } else { open(url); address = drives.windowsPath(folder) }
    }

    private func show(_ url: URL) {
        folder = url
        showPlace()
        files = []
        selection = []
        search = ""
        error = ""
        reload()
        watch()
    }

    func showPlace() {
        address = isComputer ? "PC này" : drives.windowsPath(folder)
        titleChanged(trail.last!.name)
    }

    func reload() {
        guard !isComputer else { loading = false; return }
        let (url, hidden) = (folder, hidden)
        loading = true
        // Not on the main thread: macOS may ask about Desktop, and disks can be slow.
        DispatchQueue.global(qos: .userInitiated).async {
            let result = Result { try WindowsFile.list(url, hidden: hidden) }
            DispatchQueue.main.async {
                guard url == self.folder, hidden == self.hidden else { return }
                self.loading = false
                switch result {
                case .success(let files):
                    self.files = files
                    self.selection.formIntersection(files.map(\.id))
                case .failure(let problem):
                    self.files = []
                    self.error = "Không mở được thư mục: \(problem.localizedDescription)"
                }
            }
        }
    }

    /// Shows what programs change in the folder.
    func watch() {
        watcher?.cancel()
        watcher = nil
        guard !isComputer else { return }
        let file = Darwin.open(folder.path, O_EVTONLY)
        guard file >= 0 else { return }
        let source = DispatchSource.makeFileSystemObjectSource(fileDescriptor: file, eventMask: [.write, .delete, .rename], queue: .main)
        var waiting = false
        source.setEventHandler { [weak self] in
            guard !waiting else { return }  // an installer writes many files
            waiting = true
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { waiting = false; self?.reload() }
        }
        source.setCancelHandler { close(file) }
        source.resume()
        watcher = source
    }
    func stop() { watcher?.cancel(); watcher = nil }

    func open(_ url: URL) {
        if WindowsDrives.isFolder(url) { return go(url) }
        error = ""
        if fileTypes.contains(url.pathExtension.lowercased()) {
            Model.shared.open(url, in: bottle, remember: false)
        } else if !NSWorkspace.shared.open(url) {
            error = "Không có app Mac nào mở được \(url.lastPathComponent)."
        }
    }

    func icon(_ file: WindowsFile) -> NSImage {
        if let icon = icons[file.id] { return icon }
        if ["exe", "msi", "lnk"].contains(file.type), let icon = Bundle.main.image(forResource: file.type) { return icon }
        return NSWorkspace.shared.icon(for: UTType(filenameExtension: file.type) ?? .data)
    }

    /// Reads the icon that a program or shortcut carries, once its row is visible.
    func loadIcon(_ file: WindowsFile) {
        guard ["exe", "lnk"].contains(file.type), !file.isFolder, asked.insert(file.id).inserted else { return }
        DispatchQueue.global(qos: .utility).async {
            guard let icon = WindowsIcon.load(file.url, bottle: self.root) else { return }
            DispatchQueue.main.async { self.icons[file.id] = icon }
        }
    }

    // MARK: Changing files

    private func attempt(_ work: () throws -> Void) {
        do { try work(); error = "" } catch { self.error = error.localizedDescription }
        reload()
    }

    private func ask(_ title: String, name: String, button: String) -> String? {
        let alert = NSAlert()
        alert.messageText = title
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 260, height: 24))
        field.stringValue = name
        alert.accessoryView = field
        alert.window.initialFirstResponder = field
        alert.addButton(withTitle: button)
        alert.addButton(withTitle: "Huỷ")
        guard alert.runModal() == .alertFirstButtonReturn else { return nil }
        let answer = field.stringValue.trimmingCharacters(in: .whitespaces)
        if let problem = WindowsFile.problem(withName: answer) { error = problem; return nil }
        return answer
    }

    func newFolder() {
        guard let name = ask("Thư mục mới", name: "Thư mục mới", button: "Tạo") else { return }
        attempt {
            try FileManager.default.createDirectory(at: folder.appendingPathComponent(name), withIntermediateDirectories: false)
        }
    }

    func newTextFile() {
        attempt { try Data().write(to: WindowsFile.free("Tài liệu mới.txt", in: folder), options: .withoutOverwriting) }
    }

    func rename(_ file: WindowsFile) {
        guard !drives.isProtected(file.url) else { error = "Windows cần “\(file.name)”, nên không đổi tên được."; return }
        guard let name = ask("Đổi tên “\(file.name)”", name: file.name, button: "Đổi tên"), name != file.name else { return }
        attempt { try FileManager.default.moveItem(at: file.url, to: folder.appendingPathComponent(name)) }
    }

    func trash(_ files: [WindowsFile]) {
        guard !files.isEmpty else { return }
        if let file = files.first(where: { drives.isProtected($0.url) }) {
            error = "Windows cần “\(file.name)”, nên không xoá được."
            return
        }
        let alert = NSAlert()
        alert.messageText = files.count == 1 ? "Chuyển “\(files[0].name)” vào Thùng rác?" : "Chuyển \(files.count) mục vào Thùng rác?"
        alert.informativeText = "Bạn có thể lấy lại từ Thùng rác của Mac."
        alert.addButton(withTitle: "Chuyển vào Thùng rác").hasDestructiveAction = true
        alert.addButton(withTitle: "Huỷ")
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        attempt { for file in files { try FileManager.default.trashItem(at: file.url, resultingItemURL: nil) } }
    }

    func copy(_ files: [WindowsFile]) {
        guard !files.isEmpty else { return }
        Self.pasteboard.clearContents()
        Self.pasteboard.writeObjects(files.map { $0.url as NSURL })
        cut = ([], 0)
    }

    func cut(_ files: [WindowsFile]) {
        if let file = files.first(where: { drives.isProtected($0.url) }) {
            error = "Windows cần “\(file.name)”, nên không cắt được."
            return
        }
        copy(files)
        cut = (Set(files.map(\.url)), Self.pasteboard.changeCount)
    }
    func isCut(_ file: WindowsFile) -> Bool { cut.urls.contains(file.url) && cut.change == Self.pasteboard.changeCount }

    func paste() {
        let urls = Self.pasteboard.readObjects(forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL]
        // Cut files move once; anything copied since then has replaced them.
        let move = !cut.urls.isEmpty && cut.change == Self.pasteboard.changeCount
        add(move ? Array(cut.urls) : urls ?? [], move: move)
        if move { cut = ([], 0); Self.pasteboard.clearContents() }
    }

    /// Copies or moves files into this folder; a file with the same name stays.
    func add(_ urls: [URL], move: Bool = false) {
        let urls = move ? urls.filter { $0.deletingLastPathComponent().path != folder.path } : urls
        guard !urls.isEmpty, !isComputer else { return }
        let target = folder
        error = "Đang \(move ? "chuyển" : "chép") \(urls.count) mục…"
        DispatchQueue.global(qos: .userInitiated).async {
            var problem = ""
            for url in urls {
                let inside = target.resolvingSymlinksInPath().path + "/"
                if inside.hasPrefix(url.resolvingSymlinksInPath().path + "/") {
                    problem = "Không đưa được một thư mục vào chính nó."
                    continue
                }
                let place = WindowsFile.free(url.lastPathComponent, in: target)
                do {
                    if move { try FileManager.default.moveItem(at: url, to: place) }
                    else { try FileManager.default.copyItem(at: url, to: place) }
                }
                catch { problem = error.localizedDescription }
            }
            DispatchQueue.main.async { self.attempt { if !problem.isEmpty { throw Failure(errorDescription: problem) } } }
        }
    }
    private struct Failure: LocalizedError { let errorDescription: String? }
}

struct ExplorerView: View {
    @ObservedObject var model: ExplorerModel
    @ObservedObject var app = Model.shared

    var body: some View {
        VStack(spacing: 0) {
            navigation.padding(.horizontal, 8).padding(.vertical, 6)
            Divider()
            commands.padding(.horizontal, 8).padding(.vertical, 5)
            Divider()
            HStack(spacing: 0) {
                sidebar.frame(width: 180)
                Divider()
                Group {
                    if model.isComputer { computer } else if model.largeIcons { largeIcons } else { table }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            Divider()
            status.padding(.horizontal, 10).padding(.vertical, 6)
        }
        .frame(minWidth: 700, minHeight: 360)
        .onAppear { model.showPlace(); model.reload(); model.watch() }
    }

    private func key(_ code: Int) -> KeyEquivalent { KeyEquivalent(Character(UnicodeScalar(code)!)) }

    private var navigation: some View {
        HStack(spacing: 4) {
            Button("Quay lại", systemImage: "arrow.left") { model.goBack() }
                .disabled(model.back.isEmpty).keyboardShortcut("[").help("Quay lại (⌘[)")
            Button("Tiến tới", systemImage: "arrow.right") { model.goForward() }
                .disabled(model.forward.isEmpty).keyboardShortcut("]").help("Tiến tới (⌘])")
            Button("Lên một cấp", systemImage: "arrow.up") { model.goUp() }
                .disabled(model.parent == nil).keyboardShortcut(.upArrow).help("Lên một cấp (⌘↑)")
            Button("Làm mới", systemImage: "arrow.clockwise") { model.reload() }
                .keyboardShortcut(key(NSF5FunctionKey), modifiers: []).help("Làm mới (F5)")
            address.padding(.horizontal, 4)
            HStack(spacing: 4) {
                TextField("Tìm trong \(model.trail.last!.name)", text: $model.search).textFieldStyle(.plain)
                Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
            }
            .padding(.horizontal, 8).frame(width: 190, height: 28)
            .background(RoundedRectangle(cornerRadius: 5).fill(.primary.opacity(0.07)))
            .disabled(model.isComputer)
        }
        .labelStyle(.iconOnly).buttonStyle(BarButton())
    }

    /// The path as buttons; a click beside them lets you type one.
    private var address: some View {
        Group {
            if model.typing {
                TextField("Địa chỉ", text: $model.address).textFieldStyle(.plain)
                    .onSubmit { model.goToAddress() }
                    .onExitCommand { model.typing = false; model.showPlace() }
            } else {
                HStack(spacing: 0) {
                    Image(systemName: model.isComputer ? "desktopcomputer" : "folder.fill")
                        .foregroundStyle(model.isComputer ? Color.accentColor : ExplorerModel.folderColor).padding(.trailing, 4)
                    let places = model.trail
                    let shown = places.suffix(4)
                    if places.count > shown.count { Text("…").foregroundStyle(.secondary).padding(.horizontal, 4) }
                    ForEach(Array(shown.enumerated()), id: \.element.url) { index, place in
                        if index > 0 { Image(systemName: "chevron.right").font(.system(size: 9)).foregroundStyle(.secondary) }
                        Button(place.name) { model.go(place.url) }.lineLimit(1).truncationMode(.middle)
                    }
                    Color.clear.contentShape(Rectangle()).frame(minWidth: 30)
                        .onTapGesture { model.showPlace(); model.typing = true }
                        .help("Bấm để gõ đường dẫn")
                }
                .buttonStyle(BarButton(tight: true))
            }
        }
        .padding(.horizontal, 8).frame(maxWidth: .infinity, minHeight: 28, maxHeight: 28, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 5).fill(.primary.opacity(0.07)))
        .background(Button("") { model.showPlace(); model.typing = true }.keyboardShortcut("l").opacity(0))
    }

    private var commands: some View {
        HStack(spacing: 4) {
            Menu {
                Button("Thư mục", systemImage: "folder") { model.newFolder() }
                    .keyboardShortcut("n", modifiers: [.command, .shift])
                Button("Tài liệu văn bản", systemImage: "doc.text") { model.newTextFile() }
            } label: { Label("Mới", systemImage: "plus.circle").labelStyle(.titleAndIcon) }
            .menuStyle(.borderlessButton).fixedSize().disabled(model.isComputer)
            Divider().frame(height: 18).padding(.horizontal, 4)
            Group {
                Button("Cắt", systemImage: "scissors") { model.cut(model.selected) }.help("Cắt")
                Button("Sao chép", systemImage: "doc.on.doc") { model.copy(model.selected) }.help("Sao chép")
            }
            .disabled(model.selected.isEmpty)
            Button("Dán", systemImage: "doc.on.clipboard") { model.paste() }.help("Dán").disabled(model.isComputer)
            Button("Đổi tên", systemImage: "character.cursor.ibeam") { model.rename(model.selected[0]) }
                .keyboardShortcut(key(NSF2FunctionKey), modifiers: []).help("Đổi tên (F2)").disabled(model.selected.count != 1)
            Button("Xoá", systemImage: "trash") { model.trash(model.selected) }
                .help("Chuyển vào Thùng rác").disabled(model.selected.isEmpty)
            Divider().frame(height: 18).padding(.horizontal, 4)
            Menu {
                sort("Tên", \.name)
                sort("Ngày sửa", \.modified)
                sort("Loại", \.type)
                sort("Kích thước", \.size)
            } label: { Label("Sắp xếp", systemImage: "arrow.up.arrow.down").labelStyle(.titleAndIcon) }
            .menuStyle(.borderlessButton).fixedSize().disabled(model.isComputer)
            Menu {
                Picker("Kiểu xem", selection: $model.largeIcons) {
                    Text("Biểu tượng lớn").tag(true)
                    Text("Chi tiết").tag(false)
                }
                .pickerStyle(.inline)
                Toggle("Hiện file ẩn", isOn: $model.hidden)
            } label: { Label("Xem", systemImage: "square.grid.2x2").labelStyle(.titleAndIcon) }
            .menuStyle(.borderlessButton).fixedSize()
            Spacer()
            Button("Mở trong Finder", systemImage: "macwindow") { NSWorkspace.shared.open(model.folder) }
                .help("Mở thư mục này trong Finder").disabled(model.isComputer)
        }
        .labelStyle(.iconOnly).buttonStyle(BarButton())
    }

    private func sort<V: Comparable>(_ name: String, _ path: KeyPath<WindowsFile, V> & Sendable) -> some View {
        let current = model.order.first
        let chosen = current?.keyPath == path
        return Button {
            model.order = [KeyPathComparator(path, order: chosen && current?.order == .forward ? .reverse : .forward)]
        } label: {
            if chosen { Label(name, systemImage: current?.order == .forward ? "chevron.up" : "chevron.down") } else { Text(name) }
        }
    }

    private var computer: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 10) {
                Text("Thiết bị và ổ đĩa").font(.headline)
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 230), spacing: 10)], alignment: .leading, spacing: 10) {
                    ForEach(model.drives.drives) { drive in
                        Button { model.go(drive.root) } label: { DriveTile(name: model.name(drive), symbol: symbol(drive), root: drive.root) }
                            .buttonStyle(.plain)
                    }
                }
                Text("Thư mục").font(.headline).padding(.top, 10)
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 160), spacing: 10)], alignment: .leading, spacing: 10) {
                    ForEach(model.quick, id: \.name) { place in
                        Button { model.go(place.url) } label: {
                            HStack(spacing: 10) {
                                Image(systemName: "folder.fill").font(.system(size: 28)).foregroundStyle(ExplorerModel.folderColor)
                                Text(place.name)
                                Spacer(minLength: 0)
                            }
                            .padding(8).contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
            .padding(16)
        }
    }

    private func symbol(_ drive: WindowsDrives.Drive) -> String {
        drive.root.path == "/" ? "laptopcomputer" : drive.letter == "C" ? "internaldrive" : "externaldrive"
    }

    private var largeIcons: some View {
        ScrollView {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 100), spacing: 6, alignment: .top)], spacing: 6) {
                ForEach(model.shown) { file in
                    VStack(spacing: 4) {
                        picture(file, 52)
                        Text(file.name).font(.callout).lineLimit(2).multilineTextAlignment(.center)
                    }
                    .frame(maxWidth: .infinity).padding(6)
                    .background(RoundedRectangle(cornerRadius: 5)
                        .fill(Color.accentColor.opacity(model.selection.contains(file.id) ? 0.3 : 0)))
                    .contentShape(Rectangle())
                    .onAppear { model.loadIcon(file) }
                    .gesture(TapGesture(count: 2).onEnded { model.open(file.url) })
                    .simultaneousGesture(TapGesture().onEnded {
                        if NSEvent.modifierFlags.contains(.command) { model.selection.formSymmetricDifference([file.id]) }
                        else { model.selection = [file.id] }
                    })
                    .contextMenu { menu(model.selection.contains(file.id) ? model.selected : [file]) }
                }
            }
            .padding(10)
        }
        .background(Color.clear.contentShape(Rectangle()).onTapGesture { model.selection = [] })
        .contextMenu { menu([]) }
        .onDrop(of: [.fileURL], isTargeted: nil, perform: drop)
        .overlay { empty }
    }

    @ViewBuilder private func picture(_ file: WindowsFile, _ size: CGFloat) -> some View {
        Group {
            if file.isFolder {
                Image(systemName: "folder.fill").resizable().scaledToFit().foregroundStyle(ExplorerModel.folderColor)
            } else {
                Image(nsImage: model.icon(file)).resizable().interpolation(.high).scaledToFit()
            }
        }
        .frame(width: size, height: size).opacity(model.isCut(file) ? 0.45 : 1)
    }

    private func drop(_ providers: [NSItemProvider]) -> Bool {
        for provider in providers {
            _ = provider.loadObject(ofClass: URL.self) { url, _ in
                if let url { DispatchQueue.main.async { model.add([url]) } }
            }
        }
        return true
    }

    @ViewBuilder private var empty: some View {
        if !model.loading && model.error.isEmpty && model.shown.isEmpty {
            Text(model.search.isEmpty ? "Thư mục này trống." : "Không có file nào khớp.").foregroundStyle(.secondary)
        }
    }

    private var sidebar: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 2) {
                ForEach(model.quick, id: \.name) { place($0.name, $0.symbol, $0.url) }
                Divider().padding(.vertical, 6)
                place("PC này", "desktopcomputer", ExplorerModel.computer)
                ForEach(model.drives.drives) { place(model.name($0), symbol($0), $0.root).padding(.leading, 14) }
            }
            .padding(8)
        }
    }

    private func place(_ name: String, _ symbol: String, _ url: URL) -> some View {
        Button { model.go(url) } label: {
            Label(name, systemImage: symbol).lineLimit(1).truncationMode(.middle)
                .frame(maxWidth: .infinity, alignment: .leading).padding(.horizontal, 6).padding(.vertical, 5)
                .background(RoundedRectangle(cornerRadius: 6)
                    .fill(model.folder == url ? Color.accentColor.opacity(0.25) : .clear))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }

    private var table: some View {
        Table(model.shown, selection: $model.selection, sortOrder: $model.order) {
            TableColumn("Tên", value: \.name) { file in
                HStack(spacing: 6) {
                    picture(file, 18)
                    Text(file.name).lineLimit(1).truncationMode(.middle)
                }
                .onAppear { model.loadIcon(file) }
            }
            .width(min: 160, ideal: 280)
            TableColumn("Ngày sửa", value: \.modified) { file in
                Text(file.modified, format: .dateTime.day().month().year().hour().minute()).foregroundStyle(.secondary)
            }
            .width(min: 100, ideal: 140)
            TableColumn("Loại", value: \.type) { file in
                Text(kind(file)).foregroundStyle(.secondary).lineLimit(1)
            }
            .width(min: 60, ideal: 110)
            TableColumn("Kích thước", value: \.size) { file in
                Text(file.isFolder ? "" : ByteCountFormatter.string(fromByteCount: Int64(file.size), countStyle: .file))
                    .foregroundStyle(.secondary).monospacedDigit().frame(maxWidth: .infinity, alignment: .trailing)
            }
            .width(min: 70, ideal: 80)
        }
        .contextMenu(forSelectionType: String.self) { ids in menu(model.files.filter { ids.contains($0.id) }) }
            primaryAction: { ids in
                let files = model.files.filter { ids.contains($0.id) }
                if files.count == 1 { model.open(files[0].url) } else { files.filter { !$0.isFolder }.forEach { model.open($0.url) } }
            }
        .onDeleteCommand { model.trash(model.selected) }
        .onCopyCommand { model.selected.compactMap { NSItemProvider(contentsOf: $0.url) } }
        .onPasteCommand(of: [.fileURL]) { _ in model.paste() }
        .onDrop(of: [.fileURL], isTargeted: nil, perform: drop)
        .overlay { empty }
    }

    @ViewBuilder private func menu(_ files: [WindowsFile]) -> some View {
        if files.isEmpty {
            Button("Thư mục mới…") { model.newFolder() }
            Button("Dán") { model.paste() }
            Button("Mở trong Finder") { NSWorkspace.shared.open(model.folder) }
        } else {
            if files.count == 1 {
                Button(fileTypes.contains(files[0].type) && !files[0].isFolder ? "Chạy" : "Mở") { model.open(files[0].url) }
                Divider()
            }
            Button("Cắt") { model.cut(files) }
            Button("Sao chép") { model.copy(files) }
            Button("Chép đường dẫn Windows") {
                ExplorerModel.pasteboard.clearContents()
                ExplorerModel.pasteboard.setString(files.map { model.drives.windowsPath($0.url) }.joined(separator: "\n"), forType: .string)
            }
            Button("Hiện trong Finder") { NSWorkspace.shared.activateFileViewerSelecting(files.map(\.url)) }
            Divider()
            if files.count == 1 { Button("Đổi tên…") { model.rename(files[0]) } }
            Button("Chuyển vào Thùng rác…", role: .destructive) { model.trash(files) }
        }
    }

    private func kind(_ file: WindowsFile) -> String {
        if file.isFolder { return "Thư mục" }
        switch file.type {
        case "exe": return "Ứng dụng"
        case "msi": return "Bộ cài đặt"
        case "lnk": return "Lối tắt"
        case "bat", "cmd": return "File lệnh"
        case "": return "File"
        default: return "File \(file.type.uppercased())"
        }
    }

    private var status: some View {
        HStack(spacing: 8) {
            Text(model.isComputer ? "\(model.drives.drives.count) ổ đĩa" : model.selection.isEmpty ? "\(model.shown.count) mục" : "Đã chọn \(model.selection.count) / \(model.shown.count) mục")
                .foregroundStyle(.secondary)
            Spacer()
            if !model.error.isEmpty {
                Text(model.error).lineLimit(1).truncationMode(.middle).help(model.error)
            } else if let run = app.running.last {
                TimelineView(.periodic(from: run.start, by: 1)) { _ in
                    Text("\(run.program.url.lastPathComponent): \(run.status)").lineLimit(1).truncationMode(.middle)
                }
                ProgressView().controlSize(.mini)
            } else {
                Text(app.message).lineLimit(1).truncationMode(.middle)
            }
        }
        .font(.callout)
    }
}

/// Flat, and grey under the pointer, like the bars of Windows 11.
private struct BarButton: ButtonStyle {
    var tight = false
    func makeBody(configuration: Configuration) -> some View { Face(configuration: configuration, tight: tight) }
    private struct Face: View {
        let configuration: Configuration
        let tight: Bool
        @Environment(\.isEnabled) var enabled
        var body: some View {
            configuration.label.padding(.horizontal, tight ? 5 : 7).frame(height: tight ? 22 : 28)
                .background(RoundedRectangle(cornerRadius: 4).fill(.primary.opacity(configuration.isPressed ? 0.15 : 0)))
                .contentShape(Rectangle()).opacity(enabled ? 1 : 0.35)
        }
    }
}

private struct DriveTile: View {
    let name: String, symbol: String, root: URL

    var body: some View {
        let values = try? root.resourceValues(forKeys: [.volumeTotalCapacityKey, .volumeAvailableCapacityForImportantUsageKey, .volumeAvailableCapacityKey])
        let total = Int64(values?.volumeTotalCapacity ?? 0)
        let important = values?.volumeAvailableCapacityForImportantUsage ?? 0
        let free = important > 0 ? important : Int64(values?.volumeAvailableCapacity ?? 0)
        HStack(spacing: 10) {
            Image(systemName: symbol).font(.system(size: 30)).foregroundStyle(.secondary).frame(width: 40)
            VStack(alignment: .leading, spacing: 4) {
                Text(name).lineLimit(1)
                if total > 0 {
                    ProgressView(value: Double(max(total - free, 0)), total: Double(total)).controlSize(.small)
                        .tint(Double(free) < Double(total) * 0.1 ? .red : .accentColor)
                    Text("Còn trống \(ByteCountFormatter.string(fromByteCount: free, countStyle: .file)) / \(ByteCountFormatter.string(fromByteCount: total, countStyle: .file))")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
        }
        .padding(10).frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 6).fill(.primary.opacity(0.05))).contentShape(Rectangle())
    }
}

final class ExplorerController: NSWindowController, NSWindowDelegate {
    private static var open: [ExplorerController] = []
    private let model: ExplorerModel

    static func start(bottle: String, root: URL) {
        let controller = ExplorerController(ExplorerModel(bottle: bottle, root: root))
        open.append(controller)
        controller.showWindow(nil)
        NSApp.activate()
    }

    private init(_ model: ExplorerModel) {
        self.model = model
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 940, height: 560),
                              styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.isRestorable = false
        super.init(window: window)
        window.delegate = self
        window.contentView = NSHostingView(rootView: ExplorerView(model: model))
        model.titleChanged = { [weak window] name in
            window?.title = model.bottle == "default" ? "\(name) – File Explorer" : "\(name) – File Explorer (\(model.bottle))"
        }
        if let last = Self.open.last?.window {
            window.setFrameTopLeftPoint(last.cascadeTopLeft(from: NSPoint(x: last.frame.minX + 24, y: last.frame.maxY - 24)))
        } else { window.center() }
    }
    required init?(coder: NSCoder) { fatalError("not used") }

    func windowWillClose(_ notification: Notification) {
        model.stop()
        Self.open.removeAll { $0 === self }
    }
}
