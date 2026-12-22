// Draws the app icon: swift icon.swift output.iconset

import AppKit

func draw(size: CGFloat) -> Data {
    let bitmap = NSBitmapImageRep(
        bitmapDataPlanes: nil, pixelsWide: Int(size), pixelsHigh: Int(size), bitsPerSample: 8,
        samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
        bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
    let scale = NSAffineTransform()
    scale.scale(by: size / 1024)
    scale.concat()

    func color(_ hex: Int) -> NSColor {
        NSColor(
            red: CGFloat(hex >> 16) / 255, green: CGFloat(hex >> 8 & 255) / 255,
            blue: CGFloat(hex & 255) / 255, alpha: 1)
    }

    // Apple's grid: an 824-point tile centred on a 1024-point canvas.
    let tile = NSBezierPath(
        roundedRect: NSRect(x: 100, y: 100, width: 824, height: 824), xRadius: 186, yRadius: 186)
    NSGraphicsContext.saveGraphicsState()
    let shadow = NSShadow()
    shadow.shadowColor = NSColor.black.withAlphaComponent(0.3)
    shadow.shadowOffset = NSSize(width: 0, height: -10 * size / 1024)
    shadow.shadowBlurRadius = 24 * size / 1024
    shadow.set()
    color(0x1B4C36).setFill()
    tile.fill()
    NSGraphicsContext.restoreGraphicsState()
    NSGradient(starting: color(0x2F7D5A), ending: color(0x143B29))!.draw(in: tile, angle: -90)

    // A speech bubble whose tail points home, with a text cursor waiting inside.
    let bubble = NSBezierPath(
        roundedRect: NSRect(x: 262, y: 372, width: 500, height: 372), xRadius: 118, yRadius: 118)
    let tail = NSBezierPath()
    tail.move(to: NSPoint(x: 330, y: 440))
    tail.curve(
        to: NSPoint(x: 296, y: 272), controlPoint1: NSPoint(x: 336, y: 372),
        controlPoint2: NSPoint(x: 326, y: 312))
    tail.curve(
        to: NSPoint(x: 500, y: 380), controlPoint1: NSPoint(x: 384, y: 284),
        controlPoint2: NSPoint(x: 452, y: 324))
    tail.close()
    color(0xD9F3E5).setFill()
    bubble.fill()
    tail.fill()

    color(0x1B4C36).setFill()
    NSBezierPath(roundedRect: NSRect(x: 372, y: 466, width: 40, height: 184), xRadius: 20, yRadius: 20).fill()
    color(0x7DBB9C).setFill()
    NSBezierPath(roundedRect: NSRect(x: 456, y: 584, width: 196, height: 36), xRadius: 18, yRadius: 18).fill()
    NSBezierPath(roundedRect: NSRect(x: 456, y: 496, width: 124, height: 36), xRadius: 18, yRadius: 18).fill()

    return bitmap.representation(using: .png, properties: [:])!
}

let folder = URL(fileURLWithPath: CommandLine.arguments[1])
try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
for points in [16, 32, 128, 256, 512] {
    for (suffix, factor) in [("", 1), ("@2x", 2)] {
        try draw(size: CGFloat(points * factor))
            .write(to: folder.appendingPathComponent("icon_\(points)x\(points)\(suffix).png"))
    }
}
