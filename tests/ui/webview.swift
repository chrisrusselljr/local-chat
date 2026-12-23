// Opens a page in the same web engine as the app, runs a script in it, and
// prints what the script returns. With an image path, also takes a picture. A line
// that says “// reload” in the script reloads the page before the rest runs.
// Scripts can scroll like a trackpad does, which a page cannot do by itself:
// `await webkit.messageHandlers.trackpad.postMessage({x, y, by, times})`.
//
//     webview URL SCRIPT_FILE [WIDTH HEIGHT IMAGE.png [dark|light]]

import AppKit
import WebKit

final class Runner: NSObject, WKNavigationDelegate, WKScriptMessageHandlerWithReply {
    let arguments = CommandLine.arguments
    let web: WKWebView
    let window: NSWindow
    var visit = 0

    override init() {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        let sized = CommandLine.arguments.count > 5
        web = WKWebView(
            frame: NSRect(
                x: 0, y: 0, width: sized ? Int(CommandLine.arguments[3])! : 1100,
                height: sized ? Int(CommandLine.arguments[4])! : 760),
            configuration: configuration)
        window = NSWindow(
            contentRect: web.frame, styleMask: .borderless, backing: .buffered, defer: false)
        super.init()
        web.navigationDelegate = self
        web.configuration.userContentController.addScriptMessageHandler(
            self, contentWorld: .page, name: "trackpad")
        if ProcessInfo.processInfo.environment["AS_APP"] != nil {
            let bridge = """
                window.sent = [];
                // Held on to, or WebKit may drop it when it frees memory, and "app" with it.
                window.handlers = window.webkit.messageHandlers;
                handlers.app = { postMessage: async (message) => (sent.push(message), message.action === "version" ? "1.1" : null) };
                """
            web.configuration.userContentController.addUserScript(
                WKUserScript(source: bridge, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        }
        // Pages in a window that cannot be seen are paused, unless told otherwise.
        window.contentView = web
        window.setFrameOrigin(NSPoint(x: -20_000, y: 0))
        let keepDrawing = Selector(("_setWindowOcclusionDetectionEnabled:"))
        if web.responds(to: keepDrawing) {
            typealias Setter = @convention(c) (NSObject, Selector, Bool) -> Void
            unsafeBitCast(web.method(for: keepDrawing), to: Setter.self)(web, keepDrawing, false)
        }
        window.orderBack(nil)
        let looks: [String: NSAppearance.Name] = ["dark": .darkAqua, "light": .aqua]
        if let look = looks[arguments.last!] { web.appearance = NSAppearance(named: look) }
        web.load(URLRequest(url: URL(string: arguments[1])!))
    }

    func webView(_ web: WKWebView, didFinish navigation: WKNavigation!) {
        Task { @MainActor in
            do {
                let script = try String(contentsOfFile: arguments[2], encoding: .utf8)
                let visits = script.components(separatedBy: "\n// reload\n")
                let result = try await web.callAsyncJavaScript(
                    visits[visit], contentWorld: .page)
                if let result { print(result) }
                visit += 1
                if visit < visits.count { return _ = web.reload() }
                if arguments.count > 5 { try await takePicture(arguments[5]) }
                exit(0)
            } catch {
                let details = (error as NSError).userInfo["WKJavaScriptExceptionMessage"]
                print(details ?? error)
                exit(1)
            }
        }
    }

    /// One gesture: `times` moves of `by` points, 8 ms apart, with the pointer at x, y.
    @MainActor func userContentController(
        _ controller: WKUserContentController, didReceive message: WKScriptMessage
    ) async -> (Any?, String?) {
        let move = message.body as! [String: Double]
        window.alphaValue = 0  // Events need it on the screen, but nobody should see it.
        window.ignoresMouseEvents = true
        window.setFrameOrigin(.zero)
        let screen = NSScreen.screens[0].frame.height
        let times = Int(move["times"]!)
        for step in 0...times {
            let event = CGEvent(
                scrollWheelEvent2Source: nil, units: .pixel, wheelCount: 1,
                wheel1: step == times ? 0 : Int32(move["by"]!), wheel2: 0, wheel3: 0)!
            event.location = CGPoint(x: move["x"]!, y: screen - web.frame.height + move["y"]!)
            event.setIntegerValueField(.scrollWheelEventIsContinuous, value: 1)
            let phase: Int64 = step == 0 ? 1 : step == times ? 4 : 2  // Began, changed, ended.
            event.setIntegerValueField(.scrollWheelEventScrollPhase, value: phase)
            web.scrollWheel(with: NSEvent(cgEvent: event)!)
            try? await Task.sleep(nanoseconds: 8_000_000)
        }
        return (nil, nil)
    }

    @MainActor func takePicture(_ path: String) async throws {
        let image = try await web.takeSnapshot(configuration: nil)
        let bitmap = NSBitmapImageRep(data: image.tiffRepresentation!)!
        try bitmap.representation(using: .png, properties: [:])!
            .write(to: URL(fileURLWithPath: path))
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let runner = Runner()
app.run()
