// Opens a page in the same web engine as the app, runs a script in it, and
// prints what the script returns. With an image path, also takes a picture. A line
// that says “// reload” in the script reloads the page before the rest runs.
//
//     webview URL SCRIPT_FILE [WIDTH HEIGHT IMAGE.png [dark|light]]

import AppKit
import WebKit

final class Runner: NSObject, WKNavigationDelegate {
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
