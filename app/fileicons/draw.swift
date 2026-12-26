// Draws the icons of .exe, .msi and .lnk files, in the style of Windows.
// Run in this folder: swift draw.swift
import AppKit

func rgb(_ hex: Int, _ alpha: CGFloat = 1) -> NSColor {
    NSColor(srgbRed: CGFloat(hex >> 16 & 255) / 255, green: CGFloat(hex >> 8 & 255) / 255,
            blue: CGFloat(hex & 255) / 255, alpha: alpha)
}
func rounded(_ rect: NSRect, _ radius: CGFloat) -> NSBezierPath {
    NSBezierPath(roundedRect: rect, xRadius: radius, yRadius: radius)
}
func polygon(_ points: [(CGFloat, CGFloat)]) -> NSBezierPath {
    let path = NSBezierPath()
    path.move(to: NSPoint(x: points[0].0, y: points[0].1))
    points.dropFirst().forEach { path.line(to: NSPoint(x: $0.0, y: $0.1)) }
    path.close()
    return path
}
func shadowed(_ draw: () -> Void) {
    NSGraphicsContext.saveGraphicsState()
    let shadow = NSShadow()
    shadow.shadowColor = rgb(0, 0.35)
    shadow.shadowBlurRadius = 14
    shadow.shadowOffset = NSSize(width: 0, height: -6)
    shadow.set()
    draw()
    NSGraphicsContext.restoreGraphicsState()
}

// Everything is drawn on a 512 x 512 canvas.
/// A program: a window with a blue title bar.
func program() {
    let frame = NSRect(x: 36, y: 76, width: 440, height: 360)
    shadowed { rgb(0xFFFFFF).setFill(); rounded(frame, 22).fill() }
    NSGraphicsContext.saveGraphicsState()
    rounded(frame, 22).addClip()
    NSGradient(starting: rgb(0xFFFFFF), ending: rgb(0xE6ECF2))!.draw(in: frame, angle: -90)
    NSGradient(starting: rgb(0x2B9BF0), ending: rgb(0x0A6CCB))!
        .draw(in: NSRect(x: 36, y: 346, width: 440, height: 90), angle: -90)
    NSGraphicsContext.restoreGraphicsState()
    rgb(0xFFFFFF).setFill()
    for x in [336, 380, 424] as [CGFloat] { rounded(NSRect(x: x, y: 379, width: 24, height: 24), 5).fill() }
    rgb(0x7D8FA3).setStroke()
    let edge = rounded(frame.insetBy(dx: 3, dy: 3), 19)
    edge.lineWidth = 6
    edge.stroke()
}

/// An installer: a box with a disc in front.
func installer() {
    shadowed {
        rgb(0xD9A45B).setFill()
        polygon([(40, 370), (256, 452), (472, 370), (472, 150), (256, 60), (40, 150)]).fill()
    }
    rgb(0xF3CD8C).setFill(); polygon([(40, 370), (256, 452), (472, 370), (256, 284)]).fill()
    rgb(0xE3B067).setFill(); polygon([(40, 370), (256, 284), (256, 60), (40, 150)]).fill()
    rgb(0xC98F45).setFill(); polygon([(472, 370), (256, 284), (256, 60), (472, 150)]).fill()
    rgb(0xFFF1D6, 0.9).setFill(); polygon([(118, 340), (334, 422), (394, 400), (178, 315)]).fill()
    rgb(0xF5DDB3, 0.9).setFill(); polygon([(118, 340), (178, 315), (178, 235), (118, 259)]).fill()

    let disc = NSRect(x: 236, y: 24, width: 250, height: 250)
    shadowed { rgb(0xDDE6EE).setFill(); NSBezierPath(ovalIn: disc).fill() }
    NSGraphicsContext.saveGraphicsState()
    NSBezierPath(ovalIn: disc).addClip()
    NSGradient(colors: [rgb(0xF9FBFD), rgb(0xAFC4D8), rgb(0xF4F8FB), rgb(0x9FD0F5), rgb(0xE8EFF5)])!
        .draw(in: disc, angle: -45)
    NSGraphicsContext.restoreGraphicsState()
    rgb(0x7D8FA3).setStroke()
    let edge = NSBezierPath(ovalIn: disc.insetBy(dx: 3, dy: 3))
    edge.lineWidth = 6
    edge.stroke()
    rgb(0x1583DD).setFill(); NSBezierPath(ovalIn: disc.insetBy(dx: 80, dy: 80)).fill()
    rgb(0xFFFFFF).setFill(); NSBezierPath(ovalIn: disc.insetBy(dx: 106, dy: 106)).fill()
}

/// A shortcut: a program with an arrow in the corner.
func shortcut() {
    program()
    let badge = NSRect(x: 22, y: 34, width: 196, height: 196)
    shadowed { rgb(0xFFFFFF).setFill(); rounded(badge, 20).fill() }
    rgb(0x8A9BAD).setStroke()
    let edge = rounded(badge.insetBy(dx: 3, dy: 3), 17)
    edge.lineWidth = 6
    edge.stroke()
    let shaft = NSBezierPath()
    shaft.move(to: NSPoint(x: 66, y: 74))
    shaft.curve(to: NSPoint(x: 146, y: 150), controlPoint1: NSPoint(x: 66, y: 126), controlPoint2: NSPoint(x: 100, y: 150))
    shaft.lineWidth = 30
    rgb(0x0F6FD0).setStroke()
    shaft.stroke()
    rgb(0x0F6FD0).setFill()
    polygon([(130, 206), (194, 150), (130, 94)]).fill()
}

for (name, draw) in [("exe", program), ("msi", installer), ("lnk", shortcut)] {
    let folder = FileManager.default.temporaryDirectory.appendingPathComponent("\(UUID().uuidString).iconset")
    try! FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    for points in [16, 32, 128, 256, 512] {
        for scale in [1, 2] {
            let size = points * scale
            let bitmap = NSBitmapImageRep(
                bitmapDataPlanes: nil, pixelsWide: size, pixelsHigh: size, bitsPerSample: 8, samplesPerPixel: 4,
                hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
            let context = NSGraphicsContext(bitmapImageRep: bitmap)!
            NSGraphicsContext.current = context
            context.cgContext.scaleBy(x: CGFloat(size) / 512, y: CGFloat(size) / 512)
            draw()
            let file = "icon_\(points)x\(points)\(scale == 2 ? "@2x" : "").png"
            try! bitmap.representation(using: .png, properties: [:])!.write(to: folder.appendingPathComponent(file))
        }
    }
    let tool = Process()
    tool.executableURL = URL(fileURLWithPath: "/usr/bin/iconutil")
    tool.arguments = ["-c", "icns", folder.path, "-o", "\(name).icns"]
    try! tool.run()
    tool.waitUntilExit()
    try? FileManager.default.removeItem(at: folder)
}
