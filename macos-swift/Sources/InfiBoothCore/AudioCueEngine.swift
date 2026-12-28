import AppKit
import AVFoundation
import Foundation

public enum CountdownAudioMode: String, CaseIterable, Identifiable, Sendable {
    case perSecond = "per_second"
    case oncePerShot = "once_per_shot"
    case oncePerSequence = "once_per_sequence"

    public var id: String { rawValue }

    public var label: String {
        switch self {
        case .perSecond: return "Every 1 Second"
        case .oncePerShot: return "Once Per Shot"
        case .oncePerSequence: return "Once Per Sequence"
        }
    }

    public var summary: String {
        switch self {
        case .perSecond:
            return "Plays on every countdown tick (3, 2, 1) for every photo."
        case .oncePerShot:
            return "Plays once at the start of each photo's countdown (best for 3-2-1 voiceovers)."
        case .oncePerSequence:
            return "Plays once when the sequence starts on Photo 1."
        }
    }

    public func shouldPlay(atSecond second: Int, countdownTotal: Int, shotOffset: Int) -> Bool {
        switch self {
        case .perSecond:
            return true
        case .oncePerShot:
            return second == countdownTotal
        case .oncePerSequence:
            return shotOffset == 0 && second == countdownTotal
        }
    }
}

public enum StudioAudioCue: String, CaseIterable, Identifiable, Sendable {
    case countdown = "countdown"
    case shutter = "shutter"
    case photoTaken = "photo_taken"
    case skipped = "skipped"

    public var id: String { rawValue }

    public var title: String {
        switch self {
        case .countdown: return "Countdown"
        case .shutter: return "Shutter / Flash"
        case .photoTaken: return "Photo Taken"
        case .skipped: return "Skipped / Cancelled"
        }
    }

    public var builtInLabel: String {
        switch self {
        case .countdown: return "Built-in (Tink / Pop)"
        case .shutter: return "Built-in (Camera Shutter)"
        case .photoTaken: return "Built-in (Hero Chime)"
        case .skipped: return "Built-in (Subtle Cancel)"
        }
    }
}

/// Persists imported custom sound files under `AppPaths.audioDir` so moving original files never breaks live gigs.
public enum AudioCueStorage: Sendable {
    public static func importCustomAudio(
        from sourceURL: URL,
        for cue: StudioAudioCue,
        paths: AppPaths,
        beforeMoveHook: (() throws -> Void)? = nil
    ) -> URL? {
        let fm = FileManager.default
        guard fm.fileExists(atPath: sourceURL.path) else { return nil }
        do {
            try fm.createDirectory(at: paths.audioDir, withIntermediateDirectories: true)
            let ext = sourceURL.pathExtension.isEmpty ? "wav" : sourceURL.pathExtension.lowercased()
            let stem = sourceURL.deletingPathExtension().lastPathComponent
                .replacingOccurrences(of: "/", with: "-")
                .replacingOccurrences(of: "..", with: "-")
                .trimmingCharacters(in: .whitespacesAndNewlines)
            let safeStem = stem.isEmpty ? "custom" : String(stem.prefix(48))
            // M10: Stage and validate with AVAudioPlayer, then swap atomically with rollback backups so prior cues are never lost.
            let staged = paths.audioDir.appendingPathComponent(".staging-\(cue.rawValue)-\(UUID().uuidString).\(ext)")
            defer { if fm.fileExists(atPath: staged.path) { try? fm.removeItem(at: staged) } }
            try fm.copyItem(at: sourceURL, to: staged)
            let probe = try AVAudioPlayer(contentsOf: staged)
            guard probe.duration > 0 else { return nil }

            let prefix = "\(cue.rawValue)_"
            let existing = ((try? fm.contentsOfDirectory(at: paths.audioDir, includingPropertiesForKeys: nil)) ?? [])
                .filter { $0.lastPathComponent.hasPrefix(prefix) }
            var backups: [(original: URL, backup: URL)] = []
            for file in existing {
                let bak = paths.audioDir.appendingPathComponent(".backup-\(UUID().uuidString)-\(file.lastPathComponent)")
                try fm.moveItem(at: file, to: bak)
                backups.append((original: file, backup: bak))
            }

            let dest = paths.audioDir.appendingPathComponent("\(cue.rawValue)_\(safeStem).\(ext)")
            do {
                try beforeMoveHook?()
                try fm.moveItem(at: staged, to: dest)
                for pair in backups {
                    try? fm.removeItem(at: pair.backup)
                }
                return dest
            } catch {
                // Restore previous cue files intact if the replacement move failed.
                for pair in backups {
                    if fm.fileExists(atPath: pair.backup.path) && !fm.fileExists(atPath: pair.original.path) {
                        try? fm.moveItem(at: pair.backup, to: pair.original)
                    }
                }
                return nil
            }
        } catch {
            return nil
        }
    }

    public static func removeCustomAudio(for cue: StudioAudioCue, paths: AppPaths) {
        let fm = FileManager.default
        guard let files = try? fm.contentsOfDirectory(at: paths.audioDir, includingPropertiesForKeys: nil) else { return }
        let prefix = "\(cue.rawValue)_"
        for file in files where file.lastPathComponent.hasPrefix(prefix) {
            try? fm.removeItem(at: file)
        }
    }
}

/// Low-latency audio cue player: uses `AVAudioPlayer` for custom mp3/wav/m4a/aiff files and macOS `NSSound` for built-ins.
@MainActor
public final class StudioAudioPlayer {
    private var players: [StudioAudioCue: AVAudioPlayer] = [:]
    private var loadedPaths: [StudioAudioCue: String] = [:]

    private lazy var tickSound: NSSound? = NSSound(named: NSSound.Name("Tink"))
    private lazy var finalTickSound: NSSound? = NSSound(named: NSSound.Name("Pop"))
    private lazy var shutterSound: NSSound? = {
        NSSound(
            contentsOfFile: "/System/Library/Components/CoreAudio.component/Contents/SharedSupport/SystemSounds/system/Shutter.aif",
            byReference: true
        ) ?? NSSound(named: NSSound.Name("Glass"))
    }()
    private lazy var photoTakenSound: NSSound? = NSSound(named: NSSound.Name("Hero")) ?? NSSound(named: NSSound.Name("Glass"))
    private lazy var skippedSound: NSSound? = NSSound(named: NSSound.Name("Funk")) ?? NSSound(named: NSSound.Name("Basso"))

    public init() {}

    /// Decodes and prepares a custom audio file ahead of time so the first live cue plays without disk latency.
    @discardableResult
    public func preload(cue: StudioAudioCue, customPath: String, forceReload: Bool = false) -> Bool {
        let trimmed = customPath.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, FileManager.default.fileExists(atPath: trimmed) else {
            players[cue]?.stop()
            players.removeValue(forKey: cue)
            loadedPaths.removeValue(forKey: cue)
            return false
        }
        if !forceReload, loadedPaths[cue] == trimmed, players[cue] != nil {
            return true
        }
        players[cue]?.stop()
        guard let p = try? AVAudioPlayer(contentsOf: URL(fileURLWithPath: trimmed)) else {
            players.removeValue(forKey: cue)
            loadedPaths.removeValue(forKey: cue)
            return false
        }
        p.prepareToPlay()
        players[cue] = p
        loadedPaths[cue] = trimmed
        return true
    }

    public func play(cue: StudioAudioCue, customPath: String, isFinalTick: Bool = false) {
        let trimmed = customPath.trimmingCharacters(in: .whitespacesAndNewlines)
        // Fast path: reuse already-loaded player without per-tick disk stat.
        if !trimmed.isEmpty, loadedPaths[cue] == trimmed, let player = players[cue] {
            player.stop()
            player.currentTime = 0
            if player.play() { return }
        } else if !trimmed.isEmpty, preload(cue: cue, customPath: trimmed), let player = players[cue] {
            player.stop()
            player.currentTime = 0
            if player.play() { return }
        }

        // Fallback to native macOS system sound for each cue.
        let sound: NSSound? = {
            switch cue {
            case .countdown:
                return isFinalTick ? (finalTickSound ?? tickSound) : tickSound
            case .shutter:
                return shutterSound
            case .photoTaken:
                return photoTakenSound
            case .skipped:
                return skippedSound
            }
        }()
        sound?.stop()
        sound?.play()
    }

    public func stop(cue: StudioAudioCue) {
        players[cue]?.stop()
        if cue == .countdown {
            tickSound?.stop()
            finalTickSound?.stop()
        }
    }

    public func stopAll() {
        for p in players.values { p.stop() }
        tickSound?.stop()
        finalTickSound?.stop()
        shutterSound?.stop()
        photoTakenSound?.stop()
        skippedSound?.stop()
    }
}
