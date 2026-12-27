import Foundation

/// Resolves the shared InfiBooth user data root (`~/Library/Application Support/PhotoBooth`)
/// so the native Swift app reads and writes the exact same events, templates, sessions,
/// and config as existing installations.
public struct AppPaths: Sendable {
    public static let appName = "InfiBooth"
    public static let appVersion = "3.0.0"
    public static let bundleID = "local.photobooth.app"

    public let dataRoot: URL

    public init(dataRoot: URL? = nil) {
        if let explicit = dataRoot {
            self.dataRoot = explicit
        } else if let env = ProcessInfo.processInfo.environment["PHOTOBOOTH_DATA_ROOT"], !env.isEmpty {
            self.dataRoot = URL(fileURLWithPath: env, isDirectory: true)
        } else {
            let appSupport = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
                ?? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support")
            self.dataRoot = appSupport.appendingPathComponent("PhotoBooth", isDirectory: true)
        }
    }

    public var configFile: URL { dataRoot.appendingPathComponent("config.ini") }
    public var templatesDir: URL { dataRoot.appendingPathComponent("templates", isDirectory: true) }
    public var dcimDir: URL { dataRoot.appendingPathComponent("DCIM", isDirectory: true) }
    public var eventsDir: URL { dcimDir.appendingPathComponent("events", isDirectory: true) }
    public var exportsDir: URL { dataRoot.appendingPathComponent("PhotoExports", isDirectory: true) }
    public var audioDir: URL { dataRoot.appendingPathComponent("audio", isDirectory: true) }
    public var workspaceLayoutsFile: URL { dataRoot.appendingPathComponent("workspace_layouts.json") }
    public var driveTokensFile: URL { dataRoot.appendingPathComponent("gdrive_tokens.json") }

    public func ensureDirectories() throws {
        let fm = FileManager.default
        for dir in [dataRoot, templatesDir, dcimDir, eventsDir, exportsDir, audioDir] {
            if !fm.fileExists(atPath: dir.path) {
                try fm.createDirectory(at: dir, withIntermediateDirectories: true)
            }
        }
    }
}
