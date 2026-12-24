import AVFoundation
import CoreAudio
import Darwin
import Foundation

// A conservative filter for VoiceOver and the separate speech services it can
// use. Unknown process identities are omitted from the protected mix.
func readerAudioName(_ value: String) -> Bool {
    let lower = value.lowercased()
    let name = URL(fileURLWithPath: lower).lastPathComponent
    if ["say", "orca", "espeak", "espeak-ng", "rhvoice", "festival", "flite"].contains(name) {
        return true
    }
    return ["voiceover", "speechsynth", "speech-synth", "speechdispatcher", "speech-dispatcher",
            "speechsynthesis", "texttospeech", "speechserver", "voiceservices", "corespeech", "axvisualsupportagent",
            "universalaccess", "accessibility", "com.apple.speech", "com.apple.siri", "assistantd", "com.apple.assistant",
            "vocalizer", "infovox", "acapela", "espeak", "rhvoice"].contains { lower.contains($0) }
}

private enum TapFailure: Error { case unavailable, invalidFormat, changedProcess, outputFailed }

@available(macOS 14.2, *)
private func address(_ selector: AudioObjectPropertySelector) -> AudioObjectPropertyAddress {
    AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal,
                               mElement: kAudioObjectPropertyElementMain)
}

@available(macOS 14.2, *)
private func property<T>(_ object: AudioObjectID, _ selector: AudioObjectPropertySelector,
                         _ initial: T) -> T? {
    var key = address(selector)
    var value = initial
    var size = UInt32(MemoryLayout<T>.size)
    let result = withUnsafeMutablePointer(to: &value) {
        AudioObjectGetPropertyData(object, &key, 0, nil, &size, $0)
    }
    return result == noErr ? value : nil
}

@available(macOS 14.2, *)
private func processObjects() throws -> [AudioObjectID] {
    var key = address(kAudioHardwarePropertyProcessObjectList)
    var size: UInt32 = 0
    let system = AudioObjectID(kAudioObjectSystemObject)
    guard AudioObjectGetPropertyDataSize(system, &key, 0, nil, &size) == noErr,
          size % UInt32(MemoryLayout<AudioObjectID>.stride) == 0 else { throw TapFailure.unavailable }
    if size == 0 { return [] }
    var objects = [AudioObjectID](repeating: 0, count: Int(size) / MemoryLayout<AudioObjectID>.stride)
    let result = objects.withUnsafeMutableBytes {
        AudioObjectGetPropertyData(system, &key, 0, nil, &size, $0.baseAddress!)
    }
    guard result == noErr, Int(size) <= objects.count * MemoryLayout<AudioObjectID>.stride else {
        throw TapFailure.unavailable
    }
    return Array(objects.prefix(Int(size) / MemoryLayout<AudioObjectID>.stride))
}

private struct ProcessIdentity: Hashable {
    let id: UInt32
    let pid: pid_t
    let startedSeconds: UInt64
    let startedMicros: UInt64
}

private func processInfo(_ pid: pid_t) -> proc_bsdinfo? {
    var info = proc_bsdinfo()
    let size = Int32(MemoryLayout<proc_bsdinfo>.size)
    let read = withUnsafeMutablePointer(to: &info) {
        proc_pidinfo(pid, Int32(PROC_PIDTBSDINFO), 0, $0, size)
    }
    return read == size ? info : nil
}

private func processPath(_ pid: pid_t) -> String? {
    var bytes = [CChar](repeating: 0, count: 4096)
    let length = bytes.withUnsafeMutableBytes { proc_pidpath(pid, $0.baseAddress, UInt32($0.count)) }
    return length > 0 ? String(cString: bytes) : nil
}

private func eligibleProcess(_ pid: pid_t, bundle: String, object: UInt32) -> ProcessIdentity? {
    if readerAudioName(bundle) || pid <= 1 { return nil }
    var current = pid
    var visited = Set<pid_t>()
    var identity: ProcessIdentity?
    while current > 1 && visited.count < 32 && visited.insert(current).inserted {
        if current == getpid() || current == getppid() { return nil }
        guard let info = processInfo(current) else { return nil }
        if info.pbi_uid != getuid() { return identity }
        guard let path = processPath(current), !readerAudioName(path) else { return nil }
        if identity == nil {
            identity = ProcessIdentity(id: object, pid: pid, startedSeconds: info.pbi_start_tvsec,
                                       startedMicros: info.pbi_start_tvusec)
        }
        current = pid_t(info.pbi_ppid)
    }
    return current <= 1 ? identity : nil
}

@available(macOS 14.2, *)
private func eligibleObjects(only fixturePids: Set<pid_t>? = nil) throws -> Set<ProcessIdentity> {
    var result = Set<ProcessIdentity>()
    for object in try processObjects() {
        guard let pid = property(object, kAudioProcessPropertyPID, pid_t(0)) else { continue }
        if let fixturePids, !fixturePids.contains(pid) { continue }
        let bundle: CFString? = property(object, kAudioProcessPropertyBundleID, "" as CFString)
        if let process = eligibleProcess(pid, bundle: bundle.map { $0 as String } ?? "", object: object) {
            result.insert(process)
        }
    }
    return result
}

// The HAL callback never writes to the pipe directly. Bounded queued blocks
// keep a slow reader from blocking the sound system's callback thread.
private final class PCMWriter {
    private let queue = DispatchQueue(label: "ColliderTalk PCM writer")
    private let slots = DispatchSemaphore(value: 4)
    private let lock = NSLock()
    private var stopped = false

    var failed: Bool {
        lock.lock(); defer { lock.unlock() }
        return stopped
    }

    func stop() {
        lock.lock()
        stopped = true
        lock.unlock()
    }

    func submit(_ data: Data) {
        guard !data.isEmpty, !failed, slots.wait(timeout: .now()) == .success else { return }
        queue.async {
            defer { self.slots.signal() }
            do { try FileHandle.standardOutput.write(contentsOf: data) }
            catch { self.stop() }
        }
    }
}

@available(macOS 14.2, *)
private final class ProtectedTap {
    private var tap = AudioObjectID(kAudioObjectUnknown)
    private var aggregate = AudioObjectID(kAudioObjectUnknown)
    private var io: AudioDeviceIOProcID?
    private var running = false
    private let callbackQueue = DispatchQueue(label: "ColliderTalk private HAL tap")

    func start(_ objects: Set<ProcessIdentity>, writer: PCMWriter) throws {
        guard !objects.isEmpty else { throw TapFailure.changedProcess }
        let description = CATapDescription(stereoMixdownOfProcesses: objects.map(\.id))
        description.name = "ColliderTalk protected playback"
        description.isPrivate = true
        description.isExclusive = false
        description.muteBehavior = .unmuted
        guard AudioHardwareCreateProcessTap(description, &tap) == noErr,
              let uid = property(tap, kAudioTapPropertyUID, "" as CFString),
              !((uid as String).isEmpty),
              var streamFormat = property(tap, kAudioTapPropertyFormat, AudioStreamBasicDescription()),
              let format = AVAudioFormat(streamDescription: &streamFormat),
              format.channelCount == 2, format.sampleRate > 0,
              let output = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 48_000,
                                        channels: 2, interleaved: true),
              let converter = AVAudioConverter(from: format, to: output) else { throw TapFailure.invalidFormat }

        let composition: [String: Any] = [
            kAudioAggregateDeviceNameKey: "ColliderTalk private audio capture",
            kAudioAggregateDeviceUIDKey: UUID().uuidString,
            kAudioAggregateDeviceIsPrivateKey: true,
            kAudioAggregateDeviceTapAutoStartKey: true,
            kAudioAggregateDeviceTapListKey: [[kAudioSubTapUIDKey: uid as String,
                                               kAudioSubTapDriftCompensationKey: true]]
        ]
        guard AudioHardwareCreateAggregateDevice(composition as CFDictionary, &aggregate) == noErr else {
            throw TapFailure.unavailable
        }
        let bytesPerFrame = streamFormat.mBytesPerFrame
        guard bytesPerFrame > 0 else { throw TapFailure.invalidFormat }
        let result = AudioDeviceCreateIOProcIDWithBlock(&io, aggregate, callbackQueue) { _, input, _, _, _ in
            let raw = input.pointee.mBuffers.mDataByteSize
            guard raw > 0, raw % bytesPerFrame == 0,
                  let pcm = AVAudioPCMBuffer(pcmFormat: format, bufferListNoCopy: input, deallocator: nil) else { return }
            let frames = raw / bytesPerFrame
            guard frames <= pcm.frameCapacity, frames <= 48_000 else { return }
            pcm.frameLength = frames
            let capacity = AVAudioFrameCount(ceil(Double(frames) * 48_000 / format.sampleRate) + 128)
            guard let converted = AVAudioPCMBuffer(pcmFormat: output, frameCapacity: capacity) else { return }
            var consumed = false
            var error: NSError?
            let status = converter.convert(to: converted, error: &error) { _, state in
                if consumed { state.pointee = .noDataNow; return nil }
                consumed = true
                state.pointee = .haveData
                return pcm
            }
            guard status != .error, error == nil else { writer.stop(); return }
            let buffer = converted.audioBufferList.pointee.mBuffers
            if let pointer = buffer.mData, buffer.mDataByteSize == converted.frameLength * 4 {
                writer.submit(Data(bytes: pointer, count: Int(buffer.mDataByteSize)))
            }
        }
        guard result == noErr, let io, AudioDeviceStart(aggregate, io) == noErr else { throw TapFailure.unavailable }
        running = true
    }

    func close() {
        if let io {
            if running { AudioDeviceStop(aggregate, io) }
            AudioDeviceDestroyIOProcID(aggregate, io)
            self.io = nil
        }
        running = false
        if aggregate != kAudioObjectUnknown {
            AudioHardwareDestroyAggregateDevice(aggregate)
            aggregate = kAudioObjectUnknown
        }
        if tap != kAudioObjectUnknown {
            AudioHardwareDestroyProcessTap(tap)
            tap = kAudioObjectUnknown
        }
    }

    deinit { close() }
}

@available(macOS 14.2, *)
func protectedAudioAvailable() -> Bool {
    (try? processObjects()) != nil
}

@available(macOS 14.2, *)
func fixtureInventory(_ pids: Set<pid_t>) throws -> [String: [pid_t]] {
    let seen = try processObjects().compactMap { property($0, kAudioProcessPropertyPID, pid_t(0)) }
        .filter { pids.contains($0) }
    let allowed = try eligibleObjects(only: pids).map(\.pid)
    return ["seen": Array(Set(seen)).sorted(), "allowed": Array(Set(allowed)).sorted()]
}

@available(macOS 14.2, *)
func runProtectedAudio(only fixturePids: Set<pid_t>? = nil) async throws {
    let writer = PCMWriter()
    signal(SIGTERM, SIG_IGN)
    let termination = DispatchSource.makeSignalSource(signal: SIGTERM, queue: DispatchQueue.global())
    termination.setEventHandler { writer.stop() }
    termination.resume()
    defer { termination.cancel() }
    var tap: ProtectedTap?
    var current = Set<ProcessIdentity>()
    defer { tap?.close() }
    // A new playback process cannot enter an existing inclusion tap. Rebuild
    // from the checked inventory so restarting speech services stay excluded.
    while !writer.failed {
        let next = try eligibleObjects(only: fixturePids)
        if next != current {
            tap?.close()
            tap = nil
            current = next
            if !next.isEmpty {
                let replacement = ProtectedTap()
                guard try eligibleObjects(only: fixturePids) == next else { current = []; continue }
                try replacement.start(next, writer: writer)
                tap = replacement
            }
        }
        if tap == nil { writer.submit(Data(repeating: 0, count: 3840)) }
        try await Task.sleep(nanoseconds: 400_000_000)
    }
    throw TapFailure.outputFailed
}
