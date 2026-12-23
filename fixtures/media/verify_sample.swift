import AVFoundation
import CoreVideo
import Darwin
import Foundation

let path = CommandLine.arguments.dropFirst().first ?? "fixtures/media/synthetic-tennis-rally.mp4"
let asset = AVURLAsset(url: URL(fileURLWithPath: path))
let finished = DispatchSemaphore(value: 0)
Task {
    do {
        let tracks = try await asset.loadTracks(withMediaType: .video)
        guard tracks.count == 1,
              try await asset.load(.duration).seconds >= 1.9,
              try await tracks[0].load(.naturalSize) == CGSize(width: 320, height: 240) else {
            throw NSError(domain: "AutoTestMedia", code: 1)
        }
        let reader = try AVAssetReader(asset: asset)
        let output = AVAssetReaderTrackOutput(track: tracks[0], outputSettings: [
            kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA,
        ])
        guard reader.canAdd(output) else { throw NSError(domain: "AutoTestMedia", code: 2) }
        reader.add(output)
        guard reader.startReading() else { throw reader.error ?? NSError(domain: "AutoTestMedia", code: 3) }
        var frames = 0
        while output.copyNextSampleBuffer() != nil { frames += 1 }
        guard reader.status == .completed, frames == 24 else {
            throw reader.error ?? NSError(domain: "AutoTestMedia", code: 4)
        }
        print("Decoded \(frames) H.264 frames at 320x240 (2 seconds).")
        finished.signal()
    } catch {
        let details = error as NSError
        fputs("Media decode validation failed (domain=\(details.domain), code=\(details.code), description=\(details.localizedDescription)).\n", stderr)
        finished.signal()
        exit(1)
    }
}
finished.wait()
