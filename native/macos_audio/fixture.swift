import AVFoundation
import Darwin
import Foundation

// Internal non-musical test signal. Only the disposable playback fixture uses it.
guard CommandLine.arguments.count == 2, let frequency = Double(CommandLine.arguments[1]),
      frequency > 0, frequency < 20_000 else { exit(2) }
let engine = AVAudioEngine()
guard let format = AVAudioFormat(standardFormatWithSampleRate: 48_000, channels: 2) else { exit(2) }
var phase = 0.0
let increment = 2 * Double.pi * frequency / format.sampleRate
let source = AVAudioSourceNode(format: format) { _, _, frames, data in
    let buffers = UnsafeMutableAudioBufferListPointer(data)
    for frame in 0..<Int(frames) {
        let sample = Float(sin(phase) * 0.15)
        phase += increment
        if phase >= 2 * Double.pi { phase -= 2 * Double.pi }
        for buffer in buffers {
            buffer.mData?.assumingMemoryBound(to: Float.self)[frame] = sample
        }
    }
    return noErr
}
engine.attach(source)
engine.connect(source, to: engine.mainMixerNode, format: format)
do {
    try engine.start()
    print("ready")
    fflush(stdout)
    while true { Thread.sleep(forTimeInterval: 1) }
} catch {
    FileHandle.standardError.write(Data("No playback test device is available.\n".utf8))
    exit(3)
}
