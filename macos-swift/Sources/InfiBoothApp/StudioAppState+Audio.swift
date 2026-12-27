import Foundation
import InfiBoothCore

extension StudioAppState {
    // MARK: - Custom Audio Cue Controls & Playback
    public func customAudioPath(for cue: StudioAudioCue) -> String {
        switch cue {
        case .countdown: return customCountdownAudioPath
        case .shutter: return customShutterAudioPath
        case .photoTaken: return customPhotoTakenAudioPath
        case .skipped: return customSkippedAudioPath
        }
    }

    public func customAudioDisplayName(for cue: StudioAudioCue) -> String {
        let raw = customAudioPath(for: cue).trimmingCharacters(in: .whitespacesAndNewlines)
        guard !raw.isEmpty, FileManager.default.fileExists(atPath: raw) else {
            return cue.builtInLabel
        }
        let name = URL(fileURLWithPath: raw).lastPathComponent
        let prefix = "\(cue.rawValue)_"
        return name.hasPrefix(prefix) ? String(name.dropFirst(prefix.count)) : name
    }

    public func hasCustomAudio(for cue: StudioAudioCue) -> Bool {
        let raw = customAudioPath(for: cue).trimmingCharacters(in: .whitespacesAndNewlines)
        return !raw.isEmpty && FileManager.default.fileExists(atPath: raw)
    }

    public func importCustomAudio(from sourceURL: URL, for cue: StudioAudioCue) {
        guard let imported = AudioCueStorage.importCustomAudio(from: sourceURL, for: cue, paths: paths) else {
            reportError("Could not import audio file. Choose a valid WAV, MP3, M4A, or AIFF file.")
            return
        }
        switch cue {
        case .countdown:
            customCountdownAudioPath = imported.path
            countdownSoundEnabled = true
        case .shutter:
            customShutterAudioPath = imported.path
            shutterSoundEnabled = true
        case .photoTaken:
            customPhotoTakenAudioPath = imported.path
            photoTakenSoundEnabled = true
        case .skipped:
            customSkippedAudioPath = imported.path
            skippedSoundEnabled = true
        }
        audioPlayer.preload(cue: cue, customPath: imported.path, forceReload: true)
        statusMessage = "Loaded custom \(cue.title.lowercased()) audio"
    }

    func preloadConfiguredCustomAudio() {
        for cue in StudioAudioCue.allCases {
            audioPlayer.preload(cue: cue, customPath: customAudioPath(for: cue))
        }
    }

    public func clearCustomAudio(for cue: StudioAudioCue) {
        audioPlayer.stop(cue: cue)
        AudioCueStorage.removeCustomAudio(for: cue, paths: paths)
        switch cue {
        case .countdown: customCountdownAudioPath = ""
        case .shutter: customShutterAudioPath = ""
        case .photoTaken: customPhotoTakenAudioPath = ""
        case .skipped: customSkippedAudioPath = ""
        }
    }

    public func previewAudioCue(_ cue: StudioAudioCue) {
        audioPlayer.play(cue: cue, customPath: customAudioPath(for: cue), isFinalTick: false)
    }

    func playCountdownCue(secondsRemaining: Int, countdownTotal: Int, shotOffset: Int) {
        guard countdownAudioEnabled && countdownSoundEnabled else { return }
        guard countdownAudioMode.shouldPlay(atSecond: secondsRemaining, countdownTotal: countdownTotal, shotOffset: shotOffset) else {
            return
        }
        audioPlayer.play(
            cue: .countdown,
            customPath: customCountdownAudioPath,
            isFinalTick: secondsRemaining <= 1
        )
    }

    func playPhotoTakenCue() {
        guard countdownAudioEnabled && photoTakenSoundEnabled else { return }
        audioPlayer.play(cue: .photoTaken, customPath: customPhotoTakenAudioPath)
    }

    func playSkippedCue() {
        guard countdownAudioEnabled && skippedSoundEnabled else { return }
        audioPlayer.play(cue: .skipped, customPath: customSkippedAudioPath)
    }

    func triggerShutterFeedback() {
        if countdownAudioEnabled && shutterSoundEnabled {
            audioPlayer.play(cue: .shutter, customPath: customShutterAudioPath)
        }
        guard shutterFlashEnabled else { return }
        shutterFlashTask?.cancel()
        isShutterFlashVisible = true
        shutterFlashTask = Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: 180_000_000)
            guard !Task.isCancelled else { return }
            self?.isShutterFlashVisible = false
        }
    }
}
