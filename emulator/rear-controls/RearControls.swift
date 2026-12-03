import AppKit
import SwiftUI

struct RearPanel: View {
    @State private var socketPath = ""
    @State private var verifiedSocket = ""
    @State private var status = "请选择正在运行的 S5M2"
    @State private var busy = false

    private func discover() -> [String] {
        let folder = Bundle.main.bundleURL.deletingLastPathComponent()
            .appendingPathComponent("stock-fidelity")
        guard let runs = try? FileManager.default.contentsOfDirectory(at: folder,
            includingPropertiesForKeys: nil) else { return [] }
        let records = runs.map { $0.appendingPathComponent("loader1/observer.txt") }
            .compactMap { url -> (Date, String)? in
                guard let date = try? url.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate,
                      let first = try? String(contentsOf: url, encoding: .utf8).components(separatedBy: .newlines).first,
                      first.hasPrefix("QMP ") else { return nil }
                let path = String(first.dropFirst(4))
                return FileManager.default.fileExists(atPath: path) ? (date, path) : nil
            }
        return records.sorted { $0.0 > $1.0 }.map { $0.1 }
    }

    private func send(_ control: String, _ label: String, to discovered: [String]? = nil,
                      waitForStartup: Bool = false) {
        let candidates = discovered ?? [socketPath]
        guard !busy, let path = candidates.first, !path.isEmpty else { return }
        guard let helper = Bundle.main.url(forResource: "rear_input", withExtension: "py") else {
            status = "缺少机背输入组件，请重新构建面板"
            return
        }
        busy = true
        if control == "status" { status = "正在连接 S5M2…" }
        DispatchQueue.global(qos: .userInitiated).async {
            var connected = ""
            var failure = "请选择正在运行的 S5M2"
            for candidate in candidates {
                if let error = runInput(helper, candidate, control, waitForStartup) {
                    if discovered == nil { failure = error }
                } else {
                    connected = candidate
                    break
                }
            }
            let (socket, message) = (connected, failure)
            DispatchQueue.main.async {
                busy = false
                verifiedSocket = socket
                if socket.isEmpty {
                    status = message
                } else {
                    socketPath = socket
                    status = control == "status" ? "已连接 S5M2" : "已发送 · " + label
                }
            }
        }
    }

    private func key(_ label: String, _ control: String) -> some View {
        Button(action: { send(control, label) }) {
            Text(label).frame(minWidth: 57, minHeight: 24)
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 17) {
            Text("S5M2 机背控制").font(.title.bold())
            HStack {
                TextField("QMP 套接字路径", text: $socketPath)
                    .textFieldStyle(.roundedBorder).disabled(busy)
                Button("连接") { send("status", "") }.disabled(busy || socketPath.isEmpty)
            }
            HStack(alignment: .top, spacing: 24) {
                VStack(alignment: .leading, spacing: 10) {
                    Text("快门").font(.headline)
                    HStack { key("半按快门", "half-shutter"); key("按快门", "shutter") }
                    Text("机背按键").font(.headline)
                    HStack { key("回放", "play"); key("快捷菜单 Q", "quick") }
                    HStack { key("DISP.", "display"); key("取消 / 删除", "back") }
                    Text("缺少硬件映射").font(.caption).foregroundColor(.secondary)
                    HStack {
                        ForEach(["LVF", "AF 模式", "AF ON"], id: \.self) { Text($0).foregroundColor(.secondary) }
                    }
                }
                Divider()
                VStack(spacing: 8) {
                    Text("控制拨轮").font(.headline)
                    key("↑", "up")
                    HStack { key("←", "left"); key("MENU/SET", "menu"); key("→", "right") }
                    key("↓", "down")
                    HStack { key("↶ 上一项", "previous"); key("↷ 下一项", "next") }
                    Text("旋转通过方向键步进").font(.caption).foregroundColor(.secondary)
                }
            }
            .disabled(busy || socketPath.isEmpty || verifiedSocket != socketPath)
            Divider()
            Text(status).font(.callout).foregroundColor(.secondary).textSelection(.enabled)
        }
        .padding(22)
        .frame(minWidth: 560)
        .fixedSize(horizontal: false, vertical: true)
        .onAppear {
            guard socketPath.isEmpty else { return }
            let arguments = CommandLine.arguments
            if let index = arguments.firstIndex(of: "--s5m2-qmp"),
               let path = arguments.dropFirst(index + 1).first {
                socketPath = path
                send("status", "", waitForStartup: true)
            } else {
                send("status", "", to: discover())
            }
        }
    }
}

private func runInput(_ helper: URL, _ socket: String, _ control: String,
                      _ waitForStartup: Bool) -> String? {
    let task = Process()
    let errors = Pipe()
    task.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
    task.arguments = ["-B", helper.path, socket, control] + (waitForStartup ? ["--wait"] : [])
    task.standardError = errors
    do {
        try task.run()
        errors.fileHandleForWriting.closeFile()
        let data = errors.fileHandleForReading.readDataToEndOfFile()
        task.waitUntilExit()
        guard task.terminationStatus != 0 else { return nil }
        let message = String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
        return message.isEmpty ? "机背输入组件退出（\(task.terminationStatus)）" : message
    } catch {
        return error.localizedDescription
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        NSApp.activate(ignoringOtherApps: true)
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}

@main struct RearControls: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) var delegate
    var body: some Scene {
        WindowGroup("S5M2 机背控制") { RearPanel() }
    }
}
