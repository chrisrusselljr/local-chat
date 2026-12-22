// All that an Intel Mac runs: it says why the app cannot work there, and what can.

import AppKit

let app = NSApplication.shared
app.setActivationPolicy(.regular)
app.activate(ignoringOtherApps: true)
let alert = NSAlert()
alert.messageText = "Local Chat needs a Mac with an Apple chip"
alert.informativeText = """
    This Mac has an Intel processor, which is too slow for the models Local Chat uses. \
    Nothing was downloaded, and you can delete the app.

    Ollama runs smaller models on Intel Macs.
    """
alert.addButton(withTitle: "Quit")
alert.addButton(withTitle: "Look at Ollama")
if alert.runModal() == .alertSecondButtonReturn {
    NSWorkspace.shared.open(URL(string: "https://ollama.com/download")!)
}
