// Draws MSW's own icon: a window with a play mark on a blue-violet tile.
import AppKit

let size = 1024
let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: size, pixelsHigh: size,
    bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
    colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)

func rgb(_ r: CGFloat, _ g: CGFloat, _ b: CGFloat) -> NSColor { NSColor(red: r, green: g, blue: b, alpha: 1) }
func rounded(_ rect: NSRect, _ radius: CGFloat) -> NSBezierPath {
    NSBezierPath(roundedRect: rect, xRadius: radius, yRadius: radius)
}

NSGradient(starting: rgb(0.36, 0.20, 0.72), ending: rgb(0.10, 0.55, 0.92))!
    .draw(in: rounded(NSRect(x: 100, y: 100, width: 824, height: 824), 185), angle: 75)

let window = rounded(NSRect(x: 222, y: 252, width: 580, height: 500), 56)
NSColor.white.setFill(); window.fill()
NSGraphicsContext.saveGraphicsState(); window.addClip()
rgb(0.86, 0.88, 0.94).setFill(); NSRect(x: 222, y: 632, width: 580, height: 120).fill()
NSGraphicsContext.restoreGraphicsState()
for (i, color) in [rgb(0.98, 0.37, 0.34), rgb(0.99, 0.74, 0.18), rgb(0.16, 0.79, 0.26)].enumerated() {
    color.setFill()
    NSBezierPath(ovalIn: NSRect(x: 268 + CGFloat(i) * 76, y: 668, width: 48, height: 48)).fill()
}
let play = NSBezierPath()
play.move(to: NSPoint(x: 440, y: 562)); play.line(to: NSPoint(x: 440, y: 322))
play.line(to: NSPoint(x: 640, y: 442)); play.close()
play.lineJoinStyle = .round; play.lineWidth = 40
rgb(0.24, 0.34, 0.82).set(); play.fill(); play.stroke()

try! rep.representation(using: .png, properties: [:])!
    .write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
