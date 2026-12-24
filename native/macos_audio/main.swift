import AppKit
import AVFoundation
import CoreMedia
import Darwin
import ScreenCaptureKit

enum CaptureError: Error {
    case invalidSelection, unavailable, invalidAudio
}

final class AudioOutput: NSObject, SCStreamOutput, SCStreamDelegate {
    private let destination = AVAudioFormat(commonFormat: .pcmFormatInt16,
        sampleRate: 48_000, channels: 2, interleaved: true)!

    func stream(_ stream: SCStream, didOutputSampleBuffer sample: CMSampleBuffer,
                of type: SCStreamOutputType) {
        guard type == .audio, CMSampleBufferIsValid(sample),
              let description = CMSampleBufferGetFormatDescription(sample) else { return }
        let count = CMSampleBufferGetNumSamples(sample)
        guard count > 0, count <= 48_000 else { return }
        let format = AVAudioFormat(cmAudioFormatDescription: description)
        guard format.sampleRate == destination.sampleRate, format.channelCount == destination.channelCount,
              let input = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(count)),
              let output = AVAudioPCMBuffer(pcmFormat: destination, frameCapacity: AVAudioFrameCount(count)),
              let converter = AVAudioConverter(from: format, to: destination) else {
            exit(2)
        }
        input.frameLength = AVAudioFrameCount(count)
        guard CMSampleBufferCopyPCMDataIntoAudioBufferList(sample, at: 0,
                frameCount: Int32(count), into: input.mutableAudioBufferList) == noErr else { exit(2) }
        do {
            try converter.convert(to: output, from: input)
            let buffer = output.audioBufferList.pointee.mBuffers
            guard let pointer = buffer.mData, buffer.mDataByteSize == output.frameLength * 4 else { exit(2) }
            try FileHandle.standardOutput.write(contentsOf: Data(bytes: pointer, count: Int(buffer.mDataByteSize)))
        } catch { exit(2) }
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        exit(2)
    }
}

@main
struct ColliderAudio {
    @MainActor static func main() async {
        do {
            let arguments = Array(CommandLine.arguments.dropFirst())
            if arguments == ["capabilities"] {
                let exclusion: Bool
                if #available(macOS 14.2, *) { exclusion = protectedAudioAvailable() }
                else { exclusion = false }
                try FileHandle.standardOutput.write(contentsOf: JSONSerialization.data(withJSONObject: ["exclusion": exclusion]))
                return
            }
            if arguments == ["self-test"] {
                let excluded = ["com.apple.VoiceOver", "com.apple.VoiceOverQuickstart", "/usr/bin/say",
                                "com.apple.speech.speechsynthesisd", "com.apple.accessibility.AXVisualSupportAgent",
                                "com.apple.CoreSpeech", "com.apple.sirittsd", "com.apple.UniversalAccessControl",
                                "/System/Library/PrivateFrameworks/VoiceOver.framework/VoiceOver", "Vocalizer"]
                let allowed = ["com.apple.Music", "com.apple.Safari", "/Applications/Player.app/Player"]
                guard excluded.allSatisfy(readerAudioName), !allowed.contains(where: readerAudioName) else {
                    throw CaptureError.invalidSelection
                }
                print("VoiceOver and speech service identity checks passed.")
                return
            }
            if arguments == ["capture", "protected"] {
                if #available(macOS 14.2, *) { try await runProtectedAudio() }
                else { throw CaptureError.unavailable }
                return
            }
            if arguments.first == "fixture-capture" || arguments.first == "fixture-inventory" {
                let fixturePids = arguments.dropFirst().compactMap { Int32($0) }
                guard !fixturePids.isEmpty, fixturePids.count == arguments.count - 1,
                      fixturePids.allSatisfy({ $0 > 1 }) else { throw CaptureError.invalidSelection }
                if #available(macOS 14.2, *) {
                    if arguments.first == "fixture-inventory" {
                        try FileHandle.standardOutput.write(contentsOf: JSONSerialization.data(withJSONObject: fixtureInventory(Set(fixturePids))))
                    } else { try await runProtectedAudio(only: Set(fixturePids)) }
                } else { throw CaptureError.unavailable }
                return
            }
            if arguments == ["list"] {
                // Listing running apps does not ask for screen capture permission.
                let applications = NSWorkspace.shared.runningApplications.compactMap { app -> [String: Any]? in
                    guard app.processIdentifier > 0, app.processIdentifier != getppid(),
                          let name = app.localizedName, app.activationPolicy != .prohibited else { return nil }
                    return ["pid": Int(app.processIdentifier), "title": name]
                }
                try FileHandle.standardOutput.write(contentsOf: JSONSerialization.data(withJSONObject: applications))
                return
            }
            guard arguments.count == 2, arguments[0] == "capture" || arguments[0] == "application" else {
                throw CaptureError.invalidSelection
            }
            let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)
            guard let display = content.displays.first else { throw CaptureError.unavailable }
            let filter: SCContentFilter
            var selected: NSRunningApplication?
            if arguments[0] == "application" {
                guard let pid = Int32(arguments[1]), pid > 0, pid != getppid(),
                      let app = content.applications.first(where: { $0.processID == pid }),
                      let running = NSRunningApplication(processIdentifier: pid), !running.isTerminated else {
                    throw CaptureError.invalidSelection
                }
                selected = running
                filter = SCContentFilter(display: display, including: [app], exceptingWindows: [])
            } else {
                guard arguments[1] == "default" else { throw CaptureError.invalidSelection }
                filter = SCContentFilter(display: display, excludingApplications: [], exceptingWindows: [])
            }
            let configuration = SCStreamConfiguration()
            configuration.width = 16
            configuration.height = 16
            configuration.minimumFrameInterval = CMTime(value: 1, timescale: 1)
            configuration.capturesAudio = true
            configuration.sampleRate = 48_000
            configuration.channelCount = 2
            configuration.excludesCurrentProcessAudio = true
            let output = AudioOutput()
            let stream = SCStream(filter: filter, configuration: configuration, delegate: output)
            try stream.addStreamOutput(output, type: .audio, sampleHandlerQueue: DispatchQueue(label: "ColliderTalk PCM"))
            try await stream.startCapture()
            while selected?.isTerminated != true {
                try await Task.sleep(nanoseconds: 250_000_000)
            }
            try await stream.stopCapture()
        } catch {
            FileHandle.standardError.write(Data("Audio capture is unavailable for the selected source.\n".utf8))
            exit(1)
        }
    }
}
