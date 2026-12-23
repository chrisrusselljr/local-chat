"""The command that installs and updates the app, with a small app in its place."""

import hashlib
import os
import platform
import plistlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).parent.parent
APP = """
import AppKit
final class Delegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) { print("open"); fflush(stdout) }
    func applicationShouldTerminate(_ app: NSApplication) -> NSApplication.TerminateReply {
        CommandLine.arguments.contains("busy") ? .terminateCancel : .terminateNow
    }
}
let delegate = Delegate()
NSApplication.shared.delegate = delegate
NSApplication.shared.setActivationPolicy(.accessory)
NSApplication.shared.run()
"""


@unittest.skipUnless(
    platform.machine() == "arm64" and shutil.which("swiftc"), "needs a Mac with Swift"
)
class InstallTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.app = self.folder / "Applications/Local Chat.app"
        (self.folder / "app.swift").write_text(APP)
        self.release("1.0")

    def release(self, version: str) -> None:
        app = self.folder / "release/Local Chat.app"
        program = app / "Contents/MacOS/Local Chat"
        if not program.exists():
            program.parent.mkdir(parents=True)
            source = self.folder / "app.swift"
            subprocess.run(["swiftc", source, "-o", program], check=True)
        info = {
            "CFBundleExecutable": "Local Chat",
            "CFBundleIdentifier": "test.local-chat.install",
            "CFBundleShortVersionString": version,
        }
        (app / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
        zipped = app.parent / "Local-Chat.zip"
        sign = ["codesign", "--force", "--sign", "-", app]
        subprocess.run(sign, check=True, capture_output=True)
        subprocess.run(["ditto", "-c", "-k", "--keepParent", app, zipped], check=True)
        digest = hashlib.sha256(zipped.read_bytes()).hexdigest()
        Path(f"{zipped}.sha256").write_text(f"{digest}  Local-Chat.zip\n")

    def install(self) -> subprocess.CompletedProcess:
        """As people run it: piped to the shell."""
        self.app.parent.mkdir(exist_ok=True)
        settings = {
            "LOCAL_CHAT_RELEASE": f"file://{self.folder}/release",
            "LOCAL_CHAT_FOLDER": str(self.app.parent),
            "LOCAL_CHAT_WAIT": "5",
        }
        return subprocess.run(
            ["zsh"],
            input=(ROOT / "install.sh").read_text(),
            env=os.environ | settings,
            capture_output=True,
            text=True,
        )

    def open(self, *arguments: str) -> subprocess.Popen:
        program = self.app / "Contents/MacOS/Local Chat"
        app = subprocess.Popen([program, *arguments], stdout=subprocess.PIPE)
        self.addCleanup(app.stdout.close)
        self.addCleanup(app.wait)
        self.addCleanup(app.kill)
        app.stdout.readline()
        return app

    def version(self) -> str:
        info = plistlib.loads((self.app / "Contents/Info.plist").read_bytes())
        return info["CFBundleShortVersionString"]

    def test_an_update_closes_the_app_only_when_it_can_go_ahead(self):
        self.assertIn("Installed in", self.install().stdout)
        self.release("1.1")

        busy = self.open("busy")
        self.assertIn("still open, so nothing changed", self.install().stderr)
        self.assertEqual((busy.poll(), self.version()), (None, "1.0"))
        busy.kill()
        busy.wait()

        app = self.open()
        checksum = self.folder / "release/Local-Chat.zip.sha256"
        right = checksum.read_text()
        checksum.write_text("0" * 64 + "  Local-Chat.zip\n")
        self.assertIn("damaged", self.install().stderr)
        self.assertEqual((app.poll(), self.version()), (None, "1.0"))

        checksum.write_text(right)
        self.assertIn("Updated to 1.1", self.install().stdout)
        self.assertEqual((app.wait(5), self.version()), (0, "1.1"))
