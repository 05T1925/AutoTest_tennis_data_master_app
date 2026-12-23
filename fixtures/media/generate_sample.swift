import AppKit
import AVFoundation
import CoreGraphics
import CoreVideo
import Foundation

let outputDirectory = URL(fileURLWithPath: CommandLine.arguments.dropFirst().first ?? "fixtures/media", isDirectory: true)
try FileManager.default.createDirectory(at: outputDirectory, withIntermediateDirectories: true)
let width = 320
let height = 240

func drawFrame(index: Int, into context: CGContext) {
    context.setFillColor(CGColor(red: 0.08, green: 0.33, blue: 0.27, alpha: 1))
    context.fill(CGRect(x: 0, y: 0, width: width, height: height))
    context.setStrokeColor(CGColor(red: 0.96, green: 0.95, blue: 0.85, alpha: 1))
    context.setLineWidth(4)
    context.stroke(CGRect(x: 24, y: 24, width: width - 48, height: height - 48))
    context.setLineWidth(2)
    context.move(to: CGPoint(x: width / 2, y: 24))
    context.addLine(to: CGPoint(x: width / 2, y: height - 24))
    context.move(to: CGPoint(x: 24, y: height / 2))
    context.addLine(to: CGPoint(x: width - 24, y: height / 2))
    context.strokePath()
    let x = 62 + (index * 13) % (width - 124)
    let y = 78 + (index * 7) % (height - 156)
    context.setFillColor(CGColor(red: 0.82, green: 0.94, blue: 0.19, alpha: 1))
    context.fillEllipse(in: CGRect(x: x - 9, y: y - 9, width: 18, height: 18))
}

func makeImage(index: Int, buffer: CVPixelBuffer) throws {
    CVPixelBufferLockBaseAddress(buffer, [])
    defer { CVPixelBufferUnlockBaseAddress(buffer, []) }
    guard let base = CVPixelBufferGetBaseAddress(buffer),
          let context = CGContext(data: base, width: width, height: height,
                                  bitsPerComponent: 8, bytesPerRow: CVPixelBufferGetBytesPerRow(buffer),
                                  space: CGColorSpaceCreateDeviceRGB(),
                                  bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue
                                    | CGBitmapInfo.byteOrder32Little.rawValue) else {
        throw NSError(domain: "AutoTestMedia", code: 1)
    }
    drawFrame(index: index, into: context)
}

let imageURL = outputDirectory.appendingPathComponent("synthetic-tennis-court.png")
let movieURL = outputDirectory.appendingPathComponent("synthetic-tennis-rally.mp4")
guard !FileManager.default.fileExists(atPath: imageURL.path),
      !FileManager.default.fileExists(atPath: movieURL.path) else {
    fatalError("Refusing to replace an existing fixed test asset.")
}

let pngRep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: width, pixelsHigh: height,
                              bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true,
                              isPlanar: false, colorSpaceName: .deviceRGB,
                              bytesPerRow: 0, bitsPerPixel: 0)!
let pngContext = CGContext(data: pngRep.bitmapData, width: width, height: height,
                           bitsPerComponent: 8, bytesPerRow: pngRep.bytesPerRow,
                           space: CGColorSpaceCreateDeviceRGB(),
                           bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue
                             | CGBitmapInfo.byteOrder32Little.rawValue)!
drawFrame(index: 4, into: pngContext)
try pngRep.representation(using: .png, properties: [:])!.write(to: imageURL, options: .atomic)

let writer = try AVAssetWriter(outputURL: movieURL, fileType: .mp4)
let input = AVAssetWriterInput(mediaType: .video, outputSettings: [
    AVVideoCodecKey: AVVideoCodecType.h264,
    AVVideoWidthKey: width,
    AVVideoHeightKey: height,
    AVVideoCompressionPropertiesKey: [AVVideoAverageBitRateKey: 320_000],
])
input.expectsMediaDataInRealTime = false
let adaptor = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: input, sourcePixelBufferAttributes: [
    kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA,
    kCVPixelBufferWidthKey as String: width,
    kCVPixelBufferHeightKey as String: height,
    kCVPixelBufferCGImageCompatibilityKey as String: true,
    kCVPixelBufferCGBitmapContextCompatibilityKey as String: true,
])
guard writer.canAdd(input) else { fatalError("H.264 video input is unavailable.") }
writer.add(input)
guard writer.startWriting() else { throw writer.error ?? NSError(domain: "AutoTestMedia", code: 2) }
writer.startSession(atSourceTime: .zero)
let frameRate: Int32 = 12
for frame in 0..<24 {
    let readinessDeadline = Date().addingTimeInterval(10)
    while !input.isReadyForMoreMediaData && Date() < readinessDeadline {
        if writer.status == .failed || writer.status == .cancelled {
            throw writer.error ?? NSError(domain: "AutoTestMedia", code: 6)
        }
        Thread.sleep(forTimeInterval: 0.005)
    }
    guard input.isReadyForMoreMediaData else { throw NSError(domain: "AutoTestMedia", code: 7) }
    guard let pool = adaptor.pixelBufferPool else { fatalError("Video pixel buffer pool is unavailable.") }
    var optionalBuffer: CVPixelBuffer?
    CVPixelBufferPoolCreatePixelBuffer(kCFAllocatorDefault, pool, &optionalBuffer)
    guard let buffer = optionalBuffer else { throw NSError(domain: "AutoTestMedia", code: 3) }
    try makeImage(index: frame, buffer: buffer)
    guard adaptor.append(buffer, withPresentationTime: CMTime(value: Int64(frame), timescale: frameRate)) else {
        throw writer.error ?? NSError(domain: "AutoTestMedia", code: 4)
    }
}
input.markAsFinished()
let completed = DispatchSemaphore(value: 0)
writer.finishWriting { completed.signal() }
guard completed.wait(timeout: .now() + 30) == .success else {
    writer.cancelWriting()
    throw NSError(domain: "AutoTestMedia", code: 8)
}
guard writer.status == .completed else { throw writer.error ?? NSError(domain: "AutoTestMedia", code: 5) }
print("Created PNG and 2-second H.264/MP4 test assets in \(outputDirectory.path)")
