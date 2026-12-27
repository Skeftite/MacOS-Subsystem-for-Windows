// What was started from the MSW window and is still running.
import AppKit
import SwiftUI

struct Running: Identifiable {
    let id = UUID()
    let program: Program
    let firstRun: Bool      // Windows itself must be set up first
    let start = Date()
    var commandEnded = false
    var hasShownWindow = false
    var names: [String] = []

    var status: String {
        if commandEnded { return String(localized: "Still running: \(names.joined(separator: ", "))") }
        if hasShownWindow { return String(localized: "Running") }
        if firstRun && names.isEmpty { return String(localized: "Setting up Windows for the first time, which can take a few minutes…") }
        return Date().timeIntervalSince(start) < 20 ? String(localized: "Starting…")
            : String(localized: "Running, but with no window on this screen yet. Wait a little longer; there is no need to open it again.")
    }
}

/// The Windows programs that one run started. Many installers only start another
/// program and end, so the run is marked in the environment, which Wine passes on.
enum WindowsPrograms {
    static let mark = "MSW_RUN"
    // Wine starts these by itself, with the environment of the first program.
    private static let system: Set<String> = [
        "conhost", "explorer", "lsass", "plugplay", "rpcss", "services", "start",
        "svchost", "tabtip", "wineboot", "winedevice",
    ]

    static func started(by run: UUID) -> [pid_t: String] {
        var pids = [pid_t](repeating: 0, count: 8192)
        let count = proc_listallpids(&pids, Int32(pids.count * MemoryLayout<pid_t>.size))
        var found: [pid_t: String] = [:]
        for pid in pids.prefix(Int(max(count, 0))) where pid > 0 {
            guard let (name, marked) = inspect(pid, mark: "\(mark)=\(run.uuidString)"), marked,
                  !system.contains(name.lowercased()) else { continue }
            found[pid] = name
        }
        return found
    }

    /// The name of a Windows program, without .exe, and whether it has the mark.
    private static func inspect(_ pid: pid_t, mark: String) -> (String, Bool)? {
        var query = [CTL_KERN, KERN_PROCARGS2, pid]
        var size = 0
        guard sysctl(&query, 3, nil, &size, nil, 0) == 0, size > 4 else { return nil }
        var bytes = [UInt8](repeating: 0, count: size)
        guard sysctl(&query, 3, &bytes, &size, nil, 0) == 0, size > 4 else { return nil }
        // The number of arguments, the Mac program, the arguments, the environment.
        let parts = bytes[4..<size].split(separator: 0).map { String(decoding: $0, as: UTF8.self) }
        guard parts.first?.hasSuffix("/wine") == true,
              let path = parts.dropFirst().first(where: { $0.lowercased().hasSuffix(".exe") }),
              let file = path.split(whereSeparator: { $0 == "\\" || $0 == "/" }).last else { return nil }
        return (String(file.dropLast(4)), parts.contains(mark))
    }

    static func haveWindow(_ pids: Set<pid_t>) -> Bool {
        let windows = CGWindowListCopyWindowInfo(.optionOnScreenOnly, kCGNullWindowID) as? [[String: Any]] ?? []
        return windows.contains { window in
            guard let pid = window[kCGWindowOwnerPID as String] as? pid_t, pids.contains(pid),
                  let bounds = window[kCGWindowBounds as String] as? [String: Double] else { return false }
            return bounds["Width"] ?? 0 > 50 && bounds["Height"] ?? 0 > 50
        }
    }
}

struct RunningList: View {
    @ObservedObject var model = Model.shared

    var body: some View {
        VStack(spacing: 8) {
            ForEach(model.running) { run in
                HStack(spacing: 10) {
                    if let icon = model.icons[run.program.id] ?? run.program.defaultIcon {
                        Image(nsImage: icon).resizable().interpolation(.high).scaledToFit()
                            .frame(width: 32, height: 32)
                    }
                    VStack(alignment: .leading, spacing: 2) {
                        Text(run.program.url.lastPathComponent).font(.headline)
                            .lineLimit(1).truncationMode(.middle)
                        TimelineView(.periodic(from: run.start, by: 1)) { _ in
                            Text(run.status).font(.callout).foregroundStyle(.secondary).lineLimit(2)
                        }
                    }
                    Spacer()
                    Text(run.start, style: .timer).font(.callout).monospacedDigit()
                        .foregroundStyle(.secondary).multilineTextAlignment(.trailing).frame(width: 60)
                    ProgressView().controlSize(.small)
                }
                .accessibilityElement(children: .combine)
            }
        }
        .padding(12)
        .background(RoundedRectangle(cornerRadius: 12).fill(Color.accentColor.opacity(0.12)))
    }
}
