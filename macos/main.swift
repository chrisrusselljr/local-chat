// The Mac app: one window around the local web interface, plus the parts a web
// page cannot do (menus, folder and save panels, starting and stopping Python).

import AppKit
import UniformTypeIdentifiers
import WebKit

// MARK: - The Python server

/// Runs `python3 -m localchat`. Its lifetime is tied to ours: when this process
/// ends for any reason, its standard input closes and it shuts itself down.
final class Backend {
    private let process = Process()
    private let input = Pipe()
    var onReady: (URL) -> Void = { _ in }
    var onExit: () -> Void = {}

    func start() throws {
        let output = Pipe()
        process.executableURL = try Backend.findPython()
        process.arguments = ["-B", "-P", "-m", "localchat", "--attached"]
        process.environment = ProcessInfo.processInfo.environment.merging(
            ["PYTHONPATH": Bundle.main.resourcePath!]
        ) { $1 }
        process.standardInput = input
        process.standardOutput = output
        process.terminationHandler = { [weak self] _ in
            DispatchQueue.main.async { self?.onExit() }
        }
        try process.run()

        DispatchQueue.global().async { [weak self] in
            let line = output.fileHandleForReading.availableData
            guard let message = try? JSONDecoder().decode([String: String].self, from: line),
                let url = message["url"].flatMap(URL.init)
            else { return }
            DispatchQueue.main.async { self?.onReady(url) }
        }
    }

    func stop() {
        onExit = {}
        guard process.isRunning else { return }
        try? input.fileHandleForWriting.close()
        let deadline = Date().addingTimeInterval(15)
        while process.isRunning && Date() < deadline { usleep(50_000) }
        if process.isRunning { process.terminate() }
    }

    private static func findPython() throws -> URL {
        let own = Bundle.main.resourcePath! + "/runtime/python/bin/python3"
        if FileManager.default.isExecutableFile(atPath: own) { return URL(fileURLWithPath: own) }
        let folders = ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"]
        for path in folders.map({ $0 + "/python3" }) where isRecent(path) {
            return URL(fileURLWithPath: path)
        }
        throw AppError("Python 3.11 or newer is needed. Run “brew install python”, then reopen.")
    }

    private static func isRecent(_ path: String) -> Bool {
        guard FileManager.default.isExecutableFile(atPath: path) else { return false }
        let check = Process()
        check.executableURL = URL(fileURLWithPath: path)
        check.arguments = ["-c", "import sys; sys.exit(sys.version_info < (3, 11))"]
        check.standardError = FileHandle.nullDevice
        guard (try? check.run()) != nil else { return false }
        check.waitUntilExit()
        return check.terminationStatus == 0
    }
}

struct AppError: LocalizedError {
    let errorDescription: String?
    init(_ description: String) { errorDescription = description }
}

// MARK: - The window

final class ChatWindow: NSWindow, NSWindowDelegate {
    static let barHeight: CGFloat = 52

    init(content: NSView) {
        super.init(
            contentRect: NSRect(x: 0, y: 0, width: 1120, height: 780),
            styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
            backing: .buffered, defer: false)
        title = "Local Chat"
        titlebarAppearsTransparent = true
        titleVisibility = .hidden
        minSize = NSSize(width: 460, height: 420)
        isReleasedWhenClosed = false
        contentView = content
        delegate = self
        center()
        setFrameAutosaveName("Main")
        centerTrafficLights()
    }

    /// Line the close, minimise and zoom buttons up with the page's own toolbar.
    private func centerTrafficLights() {
        let buttons = [.closeButton, .miniaturizeButton, .zoomButton].compactMap(standardWindowButton)
        guard let container = buttons.first?.superview?.superview else { return }
        container.frame = NSRect(
            x: 0, y: frame.height - Self.barHeight, width: frame.width, height: Self.barHeight)
        for (index, button) in buttons.enumerated() {
            button.setFrameOrigin(
                NSPoint(x: 19 + CGFloat(index) * 20, y: (Self.barHeight - button.frame.height) / 2))
        }
    }

    func windowDidResize(_ notification: Notification) { centerTrafficLights() }
    func windowDidExitFullScreen(_ notification: Notification) { centerTrafficLights() }
    func windowDidBecomeKey(_ notification: Notification) { centerTrafficLights() }
}

// MARK: - The app

final class AppDelegate: NSObject, NSApplicationDelegate {
    private let backend = Backend()
    private let dictation = Dictation()
    private var window: ChatWindow!
    private var web: WKWebView!

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.mainMenu = makeMenu()

        let configuration = WKWebViewConfiguration()
        configuration.userContentController.addScriptMessageHandler(
            self, contentWorld: .page, name: "app")
        web = WKWebView(frame: .zero, configuration: configuration)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.underPageBackgroundColor = .windowBackgroundColor
        web.setValue(false, forKey: "drawsBackground")  // No white flash before the first paint.
        window = ChatWindow(content: web)
        window.makeKeyAndOrderFront(nil)

        dictation.onText = { [weak self] session, text, done, problem in
            let heard: [String: Any] = [
                "session": session, "text": text, "done": done, "problem": problem ?? "",
            ]
            self?.web.callAsyncJavaScript(
                "localChat.heard(heard)", arguments: ["heard": heard], in: nil, in: .page)
        }
        backend.onReady = { [weak self] url in self?.web.load(URLRequest(url: url)) }
        backend.onExit = { [weak self] in self?.fail("Local Chat’s helper stopped unexpectedly.") }
        do { try backend.start() } catch { fail(error.localizedDescription) }
    }

    private func fail(_ reason: String) {
        let alert = NSAlert()
        alert.messageText = "Local Chat has to close"
        alert.informativeText = reason
        alert.runModal()
        exit(1)
    }

    /// Closing the window quits, which hands the model's memory back.
    func applicationShouldTerminateAfterLastWindowClosed(_ app: NSApplication) -> Bool { true }

    func applicationShouldTerminate(_ app: NSApplication) -> NSApplication.TerminateReply {
        web.callAsyncJavaScript(
            "return window.localChat ? await window.localChat.isReplying() : false",
            in: nil, in: .page
        ) { result in
            let replying = (try? result.get()) as? Bool ?? false
            app.reply(toApplicationShouldTerminate: !replying || self.confirmQuit())
        }
        return .terminateLater
    }

    private func confirmQuit() -> Bool {
        window.makeKeyAndOrderFront(nil)
        let alert = NSAlert()
        alert.messageText = "A reply is still being written"
        alert.informativeText = "Quitting stops the reply. What it has written so far is kept."
        alert.addButton(withTitle: "Quit")
        alert.addButton(withTitle: "Cancel")
        return alert.runModal() == .alertFirstButtonReturn
    }

    func applicationWillTerminate(_ notification: Notification) { backend.stop() }

    // MARK: Menus

    private func makeMenu() -> NSMenu {
        typealias Item = NSMenuItem
        func item(_ title: String, _ action: Selector?, _ key: String = "",
                  _ modifiers: NSEvent.ModifierFlags = .command) -> Item {
            let item = Item(title: title, action: action, keyEquivalent: key)
            item.keyEquivalentModifierMask = modifiers
            return item
        }
        func menu(_ title: String, _ items: [Item]) -> Item {
            let parent = Item()
            parent.submenu = NSMenu(title: title)
            items.forEach(parent.submenu!.addItem)
            return parent
        }
        let daily = item("Check for Updates Daily", #selector(toggleDailyCheck))
        daily.state = checksDaily ? .on : .off
        let bar = NSMenu()
        bar.addItem(menu("Local Chat", [
            item("About Local Chat", #selector(showAbout)),
            item("Check for Updates…", #selector(checkForUpdates)),
            daily,
            .separator(),
            item("Web Search Key…", #selector(addSearchKey)),
            item("Open Source Licences", #selector(showLicences)),
            .separator(),
            item("Hide Local Chat", #selector(NSApplication.hide(_:)), "h"),
            item("Hide Others", #selector(NSApplication.hideOtherApplications(_:)), "h", [.command, .option]),
            .separator(),
            item("Quit Local Chat", #selector(NSApplication.terminate(_:)), "q"),
        ]))
        bar.addItem(menu("File", [
            item("New Chat", #selector(newChat), "n"),
            item("Search Chats", #selector(searchChats), "k"),
            .separator(),
            item("Show Data Folder", #selector(showData)),
            .separator(),
            item("Close", #selector(NSWindow.performClose(_:)), "w"),
        ]))
        bar.addItem(menu("Edit", [
            item("Undo", Selector(("undo:")), "z"),
            item("Redo", Selector(("redo:")), "z", [.command, .shift]),
            .separator(),
            item("Cut", #selector(NSText.cut(_:)), "x"),
            item("Copy", #selector(NSText.copy(_:)), "c"),
            item("Paste", #selector(NSText.paste(_:)), "v"),
            item("Select All", #selector(NSText.selectAll(_:)), "a"),
            .separator(),
            item("Dictate", #selector(dictate), "d"),
        ]))
        bar.addItem(menu("View", [
            item("Show or Hide Sidebar", #selector(toggleSidebar), "s", [.command, .control]),
            .separator(),
            item("Actual Size", #selector(resetZoom), "0"),
            item("Zoom In", #selector(zoomIn), "+"),
            item("Zoom Out", #selector(zoomOut), "-"),
            .separator(),
            item("Enter Full Screen", #selector(NSWindow.toggleFullScreen(_:)), "f", [.command, .control]),
        ]))
        let windowMenu = menu("Window", [
            item("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m"),
            item("Zoom", #selector(NSWindow.performZoom(_:))),
        ])
        bar.addItem(windowMenu)
        NSApp.windowsMenu = windowMenu.submenu
        let helpMenu = menu("Help", [
            item("Local Chat Help", #selector(showHelp), "?"),
            item("Report a Problem…", #selector(reportProblem)),
        ])
        bar.addItem(helpMenu)
        NSApp.helpMenu = helpMenu.submenu
        return bar
    }

    private func call(_ function: String) { web.evaluateJavaScript("localChat.\(function)(); 0") }

    @objc private func newChat() { call("newChat") }
    @objc private func searchChats() { call("search") }
    @objc private func toggleSidebar() { call("toggleSidebar") }
    @objc private func dictate() { call("dictate") }
    @objc private func addSearchKey() { call("addSearchKey") }
    @objc private func resetZoom() { web.pageZoom = 1 }
    @objc private func zoomIn() { web.pageZoom = min(2, web.pageZoom + 0.1) }
    @objc private func zoomOut() { web.pageZoom = max(0.7, web.pageZoom - 0.1) }
    @objc private func showAbout() {
        let style = NSMutableParagraphStyle()
        style.alignment = .center
        let text: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 11), .foregroundColor: NSColor.labelColor, .paragraphStyle: style,
        ]
        let credits = NSMutableAttributedString(string: "Made by ", attributes: text)
        for (name, address) in [("Chris Russell Jr.", "https://www.chrisrusselljr.com"), ("X", "https://x.com/chrisrusselljr")] {
            if name == "X" { credits.append(NSAttributedString(string: " · ", attributes: text)) }
            credits.append(NSAttributedString(string: name, attributes: text.merging([.link: URL(string: address)!]) { $1 }))
        }
        NSApp.orderFrontStandardAboutPanel(options: [.credits: credits])
    }
    @objc private func checkForUpdates() {
        Task { @MainActor in
            let latest = await latestVersion()
            let offer = latest.map(isNewer) ?? true
            let alert = NSAlert()
            if let latest {
                alert.messageText = offer ? "Local Chat \(latest) is available" : "Local Chat is up to date"
                alert.informativeText = offer
                    ? "You have \(version). Download the new one, quit Local Chat, and replace it in Applications. Your chats and models stay."
                    : "You have \(version), the latest version."
            } else {
                alert.messageText = "Could not check for updates"
                alert.informativeText = "GitHub did not answer. Try again later, or look at the download page."
            }
            if offer { alert.addButton(withTitle: "Open Download Page") }
            alert.addButton(withTitle: offer ? "Later" : "OK")
            if alert.runModal() == .alertFirstButtonReturn, offer { openProject("/releases/latest") }
        }
    }
    @objc private func toggleDailyCheck(_ item: NSMenuItem) {
        checksDaily.toggle()
        item.state = checksDaily ? .on : .off
        call("lookForUpdate")
    }
    @objc private func showHelp() { openProject("#first-steps") }
    @objc private func reportProblem() { openProject("/issues/new/choose") }
    private func openProject(_ page: String) {
        NSWorkspace.shared.open(URL(string: "https://github.com/chrisrusselljr/local-chat" + page)!)
    }
    @objc private func showLicences() {
        NSWorkspace.shared.open(Bundle.main.resourceURL!.appendingPathComponent("Licences"))
    }
    @objc private func showData() {
        let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        NSWorkspace.shared.open(support.appendingPathComponent("Local Chat"))
    }
}

// MARK: - Updates

extension AppDelegate {
    private var version: String {
        Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as! String
    }

    private var checksDaily: Bool {
        get { UserDefaults.standard.object(forKey: "checksDaily") as? Bool ?? true }
        set { UserDefaults.standard.set(newValue, forKey: "checksDaily") }
    }

    private func isNewer(_ other: String) -> Bool {
        other.compare(version, options: .numeric) == .orderedDescending
    }

    /// Asks GitHub, or returns nil when it does not answer. The usual headers would tell
    /// it the version of the app and of macOS, and the language, so these replace them.
    @MainActor private func latestVersion() async -> String? {
        let address = "https://api.github.com/repos/chrisrusselljr/local-chat/releases/latest"
        var request = URLRequest(url: URL(string: address)!, timeoutInterval: 15)
        request.setValue("Local Chat", forHTTPHeaderField: "User-Agent")
        request.setValue("en", forHTTPHeaderField: "Accept-Language")
        guard let (data, _) = try? await URLSession(configuration: .ephemeral).data(for: request),
            let release = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
            let tag = release["tag_name"] as? String
        else { return nil }
        let latest = tag.trimmingCharacters(in: ["v"])
        UserDefaults.standard.set(latest, forKey: "latestVersion")
        UserDefaults.standard.set(Date(), forKey: "lastChecked")
        return latest
    }

    /// For the page, which asks every hour. GitHub is asked once a day, or never when off.
    @MainActor private func newerVersion() async -> String? {
        guard checksDaily else { return nil }
        let last = UserDefaults.standard.object(forKey: "lastChecked") as? Date ?? .distantPast
        if abs(last.timeIntervalSinceNow) > 86_400 { _ = await latestVersion() }
        guard let latest = UserDefaults.standard.string(forKey: "latestVersion") else { return nil }
        return isNewer(latest) ? latest : nil
    }
}

// MARK: - Requests from the page

extension AppDelegate: WKScriptMessageHandlerWithReply {
    func userContentController(
        _ controller: WKUserContentController, didReceive message: WKScriptMessage,
        replyHandler reply: @escaping (Any?, String?) -> Void
    ) {
        let body = message.body as? [String: String] ?? [:]
        switch body["action"] {
        case "drag":
            if let event = NSApp.currentEvent { window.performDrag(with: event) }
        case "zoom":
            window.performZoom(nil)
        case "attention":
            NSApp.requestUserAttention(.informationalRequest)  // Does nothing while active.
        case "chooseFolder":
            return chooseFolder { reply($0, nil) }
        case "version":
            return reply(version, nil)
        case "newerVersion":
            Task { @MainActor in reply(await newerVersion(), nil) }
            return
        case "checkForUpdates":
            checkForUpdates()
        case "copy":
            copy(html: body["html"] ?? "", text: body["text"] ?? "")
        case "startDictation":
            dictation.start(
                session: body["session"] ?? "",
                terms: (body["terms"] ?? "").components(separatedBy: "\n"))
        case "stopDictation":
            dictation.stop(session: body["session"] ?? "")
        case "saveFile":
            save(body["text"] ?? "", as: body["name"] ?? "Chat.md")
        default:
            return reply(nil, "Unknown action")
        }
        reply(nil, nil)
    }

    /// Without a font, Mail and TextEdit would paste it in Times.
    private func copy(html: String, text: String) {
        let font = "font-family: Helvetica, Arial, sans-serif"
        let pasteboard = NSPasteboard.general
        pasteboard.clearContents()
        pasteboard.setString("<meta charset=\"utf-8\"><div style=\"\(font)\">\(html)</div>", forType: .html)
        pasteboard.setString(text, forType: .string)
    }

    private func chooseFolder(_ done: @escaping (String?) -> Void) {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.canCreateDirectories = true
        panel.prompt = "Use Folder"
        panel.message = "The model will be able to read this folder, and ask before changing it."
        panel.beginSheetModal(for: window) { done($0 == .OK ? panel.url?.path : nil) }
    }

    private func save(_ text: String, as name: String) {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = name
        panel.beginSheetModal(for: window) { [weak self] response in
            guard response == .OK, let url = panel.url else { return }
            do { try text.write(to: url, atomically: true, encoding: .utf8) } catch {
                self?.window.presentError(error)
            }
        }
    }
}

// MARK: - Links and file pickers

extension AppDelegate: WKNavigationDelegate, WKUIDelegate {
    /// The window only ever shows our own page; links open in the browser.
    func webView(
        _ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        guard let url = action.request.url else { return decisionHandler(.cancel) }
        if url.host == "127.0.0.1", action.targetFrame?.isMainFrame == true {
            return decisionHandler(.allow)
        }
        if action.navigationType == .linkActivated, ["http", "https", "mailto"].contains(url.scheme) {
            NSWorkspace.shared.open(url)
        }
        decisionHandler(.cancel)
    }

    /// If macOS reclaims the page's memory, quietly draw it again.
    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { webView.reload() }

    func webView(
        _ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
        initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void
    ) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.allowedContentTypes = [.png, .jpeg, .gif, .webP]
        panel.beginSheetModal(for: window) { completionHandler($0 == .OK ? panel.urls : nil) }
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.run()
