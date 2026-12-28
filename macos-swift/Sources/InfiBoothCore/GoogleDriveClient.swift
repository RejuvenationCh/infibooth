import AppKit
import CryptoKit
import Darwin
import Foundation

public struct GoogleDriveUploadResult: Equatable, Sendable {
    public let fileID: String
    public let shareURL: String

    public init(fileID: String, shareURL: String) {
        self.fileID = fileID
        self.shareURL = shareURL
    }
}

public struct DriveFolderItem: Identifiable, Equatable, Sendable {
    public let id: String
    public let name: String

    public init(id: String, name: String) {
        self.id = id
        self.name = name
    }
}

public struct DriveFolderListResult: Equatable, Sendable {
    public let items: [DriveFolderItem]
    public let isTruncated: Bool

    public init(items: [DriveFolderItem], isTruncated: Bool = false) {
        self.items = items
        self.isTruncated = isTruncated
    }
}

public enum DriveEventFolderResult: Equatable, Sendable {
    case created(DriveFolderItem)
    case existingNeedsConfirmation(DriveFolderItem)
}

public protocol DriveTransport: Sendable {
    func listFoldersPage(parentID: String, accountID: String?) async throws -> DriveFolderListResult
    func ensureSubfolder(named name: String, inParentID parentID: String, accountID: String?) async throws -> DriveFolderItem
    func createFolder(named name: String, inParentID parentID: String, accountID: String?) async throws -> DriveFolderItem
    func uploadFileData(data: Data, filename: String, folderID: String?, accountID: String?) async throws -> GoogleDriveUploadResult
    func grantPublicReadPermission(fileID: String, accountID: String?) async throws
}

public struct DriveOAuthClientConfig: Codable, Equatable, Sendable {
    public var clientID: String
    public var clientSecret: String

    public init(clientID: String = "", clientSecret: String = "") {
        self.clientID = clientID
        self.clientSecret = clientSecret
    }

    public var isValid: Bool {
        !clientID.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    /// Parses either our flat JSON or Google Cloud Console's downloaded `client_secret_*.json` (`{"installed": {...}}`).
    public static func parse(data: Data) throws -> DriveOAuthClientConfig {
        guard let obj = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw NSError(domain: "InfiBooth.Drive", code: 400, userInfo: [NSLocalizedDescriptionKey: "Invalid OAuth JSON file."])
        }
        let dict = (obj["installed"] as? [String: Any])
            ?? (obj["web"] as? [String: Any])
            ?? obj
        let cid = (dict["client_id"] as? String) ?? (dict["clientID"] as? String) ?? ""
        let csec = (dict["client_secret"] as? String) ?? (dict["clientSecret"] as? String) ?? ""
        guard !cid.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            throw NSError(domain: "InfiBooth.Drive", code: 400, userInfo: [NSLocalizedDescriptionKey: "Missing client_id in OAuth JSON."])
        }
        return DriveOAuthClientConfig(clientID: cid.trimmingCharacters(in: .whitespacesAndNewlines),
                                      clientSecret: csec.trimmingCharacters(in: .whitespacesAndNewlines))
    }
}

public struct DriveAccount: Codable, Equatable, Identifiable, Sendable {
    public var id: String
    public var email: String
    public var displayName: String
    public var accessToken: String
    public var refreshToken: String
    public var expiresAt: Date

    public init(
        id: String = UUID().uuidString.lowercased(),
        email: String,
        displayName: String,
        accessToken: String,
        refreshToken: String,
        expiresAt: Date
    ) {
        self.id = id
        self.email = email
        self.displayName = displayName
        self.accessToken = accessToken
        self.refreshToken = refreshToken
        self.expiresAt = expiresAt
    }

    public var needsRefresh: Bool {
        Date().addingTimeInterval(120) >= expiresAt
    }
}

/// Native per-app multi-account Google Drive v3 client with loopback OAuth 2.0 PKCE sign-in,
/// automatic token refresh, folder browsing, subfolder creation, and multipart uploads.
public struct GoogleDriveClient: DriveTransport, Sendable {
    public let paths: AppPaths
    public let tokensURL: URL
    public let accountsURL: URL
    public let oauthClientURL: URL

    public init(paths: AppPaths = AppPaths()) {
        self.paths = paths
        self.tokensURL = paths.driveTokensFile
        self.accountsURL = paths.dataRoot.appendingPathComponent("gdrive_accounts.json")
        self.oauthClientURL = paths.dataRoot.appendingPathComponent("gdrive_oauth_client.json")
    }

    public var isConfigured: Bool {
        !loadAccounts().isEmpty || FileManager.default.fileExists(atPath: tokensURL.path)
    }

    public static func extractFolderID(from input: String) -> String {
        let trimmed = input.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return "" }
        if let range = trimmed.range(of: "/folders/") {
            let after = trimmed[range.upperBound...]
            let idPart = after.split(whereSeparator: { $0 == "?" || $0 == "/" || $0 == "#" }).first
            return idPart.map(String.init) ?? ""
        }
        return trimmed
    }

    // MARK: - Persistence (Per-App Isolated + Optional Bundled Build-Time Client)
    public func loadOAuthClient() -> DriveOAuthClientConfig {
        if let data = try? Data(contentsOf: oauthClientURL),
           let cfg = try? DriveOAuthClientConfig.parse(data: data),
           cfg.isValid {
            return cfg
        }
        if let info = Bundle.main.infoDictionary,
           let cid = info["InfiBoothGoogleClientID"] as? String,
           !cid.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            let csec = (info["InfiBoothGoogleClientSecret"] as? String) ?? ""
            return DriveOAuthClientConfig(
                clientID: cid.trimmingCharacters(in: .whitespacesAndNewlines),
                clientSecret: csec.trimmingCharacters(in: .whitespacesAndNewlines)
            )
        }
        return DriveOAuthClientConfig()
    }

    private func writeSecretData(_ data: Data, to url: URL) throws {
        try FileManager.default.createDirectory(at: paths.dataRoot, withIntermediateDirectories: true)
        try data.write(to: url, options: .atomic)
        try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: url.path)
    }

    public func saveOAuthClient(_ config: DriveOAuthClientConfig) throws {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        let data = try encoder.encode(config)
        try writeSecretData(data, to: oauthClientURL)
    }

    private static let accountsLock = NSLock()

    public func loadAccounts() -> [DriveAccount] {
        Self.accountsLock.lock()
        defer { Self.accountsLock.unlock() }
        return loadAccountsUnlocked()
    }

    private func loadAccountsUnlocked() -> [DriveAccount] {
        guard let data = try? Data(contentsOf: accountsURL) else { return [] }
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return (try? decoder.decode([DriveAccount].self, from: data)) ?? []
    }

    public func saveAccounts(_ accounts: [DriveAccount]) throws {
        Self.accountsLock.lock()
        defer { Self.accountsLock.unlock() }
        try saveAccountsUnlocked(accounts)
    }

    private func saveAccountsUnlocked(_ accounts: [DriveAccount]) throws {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        encoder.dateEncodingStrategy = .iso8601
        let data = try encoder.encode(accounts)
        try writeSecretData(data, to: accountsURL)
    }

    public func upsertAccount(_ account: DriveAccount) throws -> [DriveAccount] {
        Self.accountsLock.lock()
        defer { Self.accountsLock.unlock() }
        var all = loadAccountsUnlocked()
        if let idx = all.firstIndex(where: { $0.email.caseInsensitiveCompare(account.email) == .orderedSame }) {
            all[idx] = account
        } else {
            all.append(account)
        }
        try saveAccountsUnlocked(all)
        return all
    }

    /// Updates a refreshed token only if that account is still present (prevents resurrecting a signed-out account).
    @discardableResult
    private func updateExistingAccount(_ account: DriveAccount) -> Bool {
        Self.accountsLock.lock()
        defer { Self.accountsLock.unlock() }
        var all = loadAccountsUnlocked()
        guard let idx = all.firstIndex(where: { $0.id == account.id }) else { return false }
        all[idx] = account
        try? saveAccountsUnlocked(all)
        return true
    }

    public func removeAccount(id: String) throws -> [DriveAccount] {
        Self.accountsLock.lock()
        defer { Self.accountsLock.unlock() }
        var all = loadAccountsUnlocked()
        all.removeAll { $0.id == id }
        try saveAccountsUnlocked(all)
        return all
    }

    // MARK: - Native Loopback OAuth 2.0 (PKCE) Sign-In
    public func signInNewAccount() async throws -> DriveAccount {
        let client = loadOAuthClient()
        guard client.isValid else {
            throw NSError(
                domain: "InfiBooth.Drive",
                code: 400,
                userInfo: [NSLocalizedDescriptionKey: "Add your Google Cloud OAuth Client ID first in Sharing -> Configure OAuth Client."]
            )
        }

        // Bind ephemeral localhost port on 127.0.0.1
        let (serverFD, port) = try Self.openLoopbackListener()
        defer { Darwin.close(serverFD) }

        let redirectURI = "http://127.0.0.1:\(port)/callback"
        let verifier = Self.randomURLSafeString(byteCount: 32)
        let challenge = Self.sha256Base64URL(verifier)
        let stateToken = Self.randomURLSafeString(byteCount: 16)

        var comps = URLComponents(string: "https://accounts.google.com/o/oauth2/v2/auth")!
        comps.queryItems = [
            URLQueryItem(name: "client_id", value: client.clientID),
            URLQueryItem(name: "redirect_uri", value: redirectURI),
            URLQueryItem(name: "response_type", value: "code"),
            URLQueryItem(name: "scope", value: "https://www.googleapis.com/auth/drive.file https://www.googleapis.com/auth/userinfo.email https://www.googleapis.com/auth/userinfo.profile"),
            URLQueryItem(name: "access_type", value: "offline"),
            URLQueryItem(name: "prompt", value: "consent select_account"),
            URLQueryItem(name: "code_challenge", value: challenge),
            URLQueryItem(name: "code_challenge_method", value: "S256"),
            URLQueryItem(name: "state", value: stateToken),
        ]
        guard let authURL = comps.url else {
            throw NSError(domain: "InfiBooth.Drive", code: 400, userInfo: [NSLocalizedDescriptionKey: "Could not build Google auth URL."])
        }

        _ = await MainActor.run {
            NSWorkspace.shared.open(authURL)
        }

        // Wait for browser callback (up to 180s)
        let code = try await Task.detached(priority: .userInitiated) {
            try Self.waitForOAuthCode(serverFD: serverFD, expectedState: stateToken, timeoutSeconds: 180)
        }.value

        // Exchange authorization code for tokens
        var tokenReq = URLRequest(url: URL(string: "https://oauth2.googleapis.com/token")!)
        tokenReq.httpMethod = "POST"
        tokenReq.setValue("application/x-www-form-urlencoded", forHTTPHeaderField: "Content-Type")
        var bodyItems = [
            URLQueryItem(name: "client_id", value: client.clientID),
            URLQueryItem(name: "code", value: code),
            URLQueryItem(name: "code_verifier", value: verifier),
            URLQueryItem(name: "grant_type", value: "authorization_code"),
            URLQueryItem(name: "redirect_uri", value: redirectURI),
        ]
        if !client.clientSecret.isEmpty {
            bodyItems.append(URLQueryItem(name: "client_secret", value: client.clientSecret))
        }
        var formComps = URLComponents()
        formComps.queryItems = bodyItems
        tokenReq.httpBody = (formComps.percentEncodedQuery ?? "").data(using: .utf8)

        let (tokData, tokResp) = try await URLSession.shared.data(for: tokenReq)
        guard let http = tokResp as? HTTPURLResponse, (200...299).contains(http.statusCode),
              let tokJSON = try JSONSerialization.jsonObject(with: tokData) as? [String: Any],
              let accessToken = tokJSON["access_token"] as? String else {
            let msg = String(data: tokData, encoding: .utf8) ?? "Token exchange failed."
            throw NSError(domain: "InfiBooth.Drive", code: 401, userInfo: [NSLocalizedDescriptionKey: "Google sign-in failed: \(msg.prefix(200))"])
        }
        let refreshToken = (tokJSON["refresh_token"] as? String) ?? ""
        let expiresIn = (tokJSON["expires_in"] as? Double) ?? 3600

        // Fetch Google Drive user profile (email + displayName)
        let (email, displayName) = try await fetchUserProfile(accessToken: accessToken)
        let account = DriveAccount(
            email: email,
            displayName: displayName,
            accessToken: accessToken,
            refreshToken: refreshToken,
            expiresAt: Date().addingTimeInterval(expiresIn)
        )
        _ = try upsertAccount(account)
        return account
    }

    private func fetchUserProfile(accessToken: String) async throws -> (email: String, displayName: String) {
        var req = URLRequest(url: URL(string: "https://www.googleapis.com/oauth2/v2/userinfo")!)
        req.setValue("Bearer \(accessToken)", forHTTPHeaderField: "Authorization")
        let (data, _) = try await URLSession.shared.data(for: req)
        if let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
           let email = json["email"] as? String, !email.isEmpty {
            let name = (json["name"] as? String) ?? email
            return (email, name)
        }
        return ("google-account-\(Int(Date().timeIntervalSince1970))", "Google Drive Account")
    }

    // MARK: - Token Resolution & Automatic Refresh
    public func validAccessToken(for accountID: String?) async throws -> String {
        let accounts = loadAccounts()
        let explicitID = accountID?.trimmingCharacters(in: .whitespacesAndNewlines)
        let target: DriveAccount?
        if let explicitID, !explicitID.isEmpty {
            // H8: Never silently fall back to another account or legacy token when an explicit account was requested.
            guard let matched = accounts.first(where: { $0.id == explicitID }) else {
                throw NSError(
                    domain: "InfiBooth.Drive",
                    code: 401,
                    userInfo: [NSLocalizedDescriptionKey: "Selected Google Drive account is signed out. Sign in again in Sharing."]
                )
            }
            target = matched
        } else {
            target = accounts.first
        }

        if let target {
            if !target.needsRefresh {
                return target.accessToken
            }
            if !target.refreshToken.isEmpty {
                let refreshed = try await refreshAccessToken(for: target)
                return refreshed.accessToken
            }
            if Date() >= target.expiresAt {
                throw NSError(
                    domain: "InfiBooth.Drive",
                    code: 401,
                    userInfo: [NSLocalizedDescriptionKey: "Session expired for \(target.email). Please sign in again in Sharing."]
                )
            }
            return target.accessToken
        }

        // Legacy fallback: single `gdrive_tokens.json` (only when no explicit multi-account ID was passed)
        if let tokenData = try? Data(contentsOf: tokensURL),
           let json = try? JSONSerialization.jsonObject(with: tokenData) as? [String: Any],
           let accessToken = json["access_token"] as? String, !accessToken.isEmpty {
            return accessToken
        }
        throw NSError(domain: "InfiBooth.Drive", code: 401,
                      userInfo: [NSLocalizedDescriptionKey: "No Google Drive account signed in."])
    }

    private func refreshAccessToken(for account: DriveAccount) async throws -> DriveAccount {
        let client = loadOAuthClient()
        guard client.isValid else {
            throw NSError(domain: "InfiBooth.Drive", code: 401,
                          userInfo: [NSLocalizedDescriptionKey: "OAuth client configuration missing; sign in again for \(account.email)."])
        }
        var req = URLRequest(url: URL(string: "https://oauth2.googleapis.com/token")!)
        req.httpMethod = "POST"
        req.setValue("application/x-www-form-urlencoded", forHTTPHeaderField: "Content-Type")
        var items = [
            URLQueryItem(name: "client_id", value: client.clientID),
            URLQueryItem(name: "refresh_token", value: account.refreshToken),
            URLQueryItem(name: "grant_type", value: "refresh_token"),
        ]
        if !client.clientSecret.isEmpty {
            items.append(URLQueryItem(name: "client_secret", value: client.clientSecret))
        }
        var comps = URLComponents()
        comps.queryItems = items
        req.httpBody = (comps.percentEncodedQuery ?? "").data(using: .utf8)

        let (data, resp) = try await URLSession.shared.data(for: req)
        guard let http = resp as? HTTPURLResponse, (200...299).contains(http.statusCode),
              let json = try JSONSerialization.jsonObject(with: data) as? [String: Any],
              let newToken = json["access_token"] as? String else {
            throw NSError(domain: "InfiBooth.Drive", code: 401,
                          userInfo: [NSLocalizedDescriptionKey: "Session expired for \(account.email). Please sign in again."])
        }
        let expiresIn = (json["expires_in"] as? Double) ?? 3600
        var updated = account
        updated.accessToken = newToken
        updated.expiresAt = Date().addingTimeInterval(expiresIn)
        // H8: If the operator signed this account out while refresh was in flight, refuse both persistence and use.
        guard updateExistingAccount(updated) else {
            throw NSError(
                domain: "InfiBooth.Drive",
                code: 401,
                userInfo: [NSLocalizedDescriptionKey: "Google Drive account \(account.email) was signed out during token refresh."]
            )
        }
        return updated
    }

    // MARK: - Drive Folder Browser & Subfolder Creation
    public func listFoldersPage(parentID: String = "root", accountID: String? = nil) async throws -> DriveFolderListResult {
        let token = try await validAccessToken(for: accountID)
        let safeParent = parentID.isEmpty ? "root" : parentID
        let q = "'\(safeParent)' in parents and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
        var allItems: [DriveFolderItem] = []
        var nextPageToken: String? = nil
        var isTruncated = false

        for page in 0..<20 {
            var comps = URLComponents(string: "https://www.googleapis.com/drive/v3/files")!
            var queryItems = [
                URLQueryItem(name: "q", value: q),
                URLQueryItem(name: "fields", value: "nextPageToken,files(id,name)"),
                URLQueryItem(name: "orderBy", value: "name"),
                URLQueryItem(name: "pageSize", value: "100"),
                URLQueryItem(name: "supportsAllDrives", value: "true"),
                URLQueryItem(name: "includeItemsFromAllDrives", value: "true"),
            ]
            if let pageToken = nextPageToken, !pageToken.isEmpty {
                queryItems.append(URLQueryItem(name: "pageToken", value: pageToken))
            }
            comps.queryItems = queryItems
            var req = URLRequest(url: comps.url!)
            req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
            let (data, resp) = try await URLSession.shared.data(for: req)
            let code = (resp as? HTTPURLResponse)?.statusCode ?? 500
            guard (200...299).contains(code),
                  let json = try JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let files = json["files"] as? [[String: Any]] else {
                throw NSError(domain: "InfiBooth.Drive", code: code, userInfo: [NSLocalizedDescriptionKey: "Could not list Drive folders (HTTP \(code))."])
            }
            allItems.append(contentsOf: files.compactMap { item in
                guard let id = item["id"] as? String, let name = item["name"] as? String else { return nil }
                return DriveFolderItem(id: id, name: name)
            })
            let next = json["nextPageToken"] as? String
            if let next, !next.isEmpty {
                nextPageToken = next
                if page == 19 {
                    isTruncated = true
                }
            } else {
                break
            }
        }
        return DriveFolderListResult(items: allItems, isTruncated: isTruncated)
    }

    public func listFolders(parentID: String = "root", accountID: String? = nil) async throws -> [DriveFolderItem] {
        try await listFoldersPage(parentID: parentID, accountID: accountID).items
    }

    public func grantPublicReadPermission(fileID: String, accountID: String? = nil) async throws {
        let accessToken = try await validAccessToken(for: accountID)
        try await grantPublicReadPermission(fileID: fileID, accessToken: accessToken)
    }

    private func grantPublicReadPermission(fileID: String, accessToken: String) async throws {
        var permReq = URLRequest(url: URL(string: "https://www.googleapis.com/drive/v3/files/\(fileID)/permissions?supportsAllDrives=true")!)
        permReq.httpMethod = "POST"
        permReq.setValue("Bearer \(accessToken)", forHTTPHeaderField: "Authorization")
        permReq.setValue("application/json", forHTTPHeaderField: "Content-Type")
        permReq.httpBody = try JSONSerialization.data(withJSONObject: ["role": "reader", "type": "anyone"])
        let (_, resp) = try await URLSession.shared.data(for: permReq)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 500
        guard (200...299).contains(code) else {
            throw NSError(
                domain: "InfiBooth.Drive",
                code: code,
                userInfo: [NSLocalizedDescriptionKey: "Uploaded to Google Drive, but public guest link permission failed (HTTP \(code)). Check Drive sharing policy."]
            )
        }
    }

    public func createFolder(named name: String, inParentID parentID: String, accountID: String? = nil) async throws -> DriveFolderItem {
        let token = try await validAccessToken(for: accountID)
        var req = URLRequest(url: URL(string: "https://www.googleapis.com/drive/v3/files?supportsAllDrives=true&fields=id,name")!)
        req.httpMethod = "POST"
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        var body: [String: Any] = [
            "name": name,
            "mimeType": "application/vnd.google-apps.folder",
        ]
        if !parentID.isEmpty && parentID != "root" {
            body["parents"] = [parentID]
        }
        req.httpBody = try JSONSerialization.data(withJSONObject: body)
        let (data, resp) = try await URLSession.shared.data(for: req)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 500
        guard (200...299).contains(code),
              let json = try JSONSerialization.jsonObject(with: data) as? [String: Any],
              let id = json["id"] as? String else {
            throw NSError(domain: "InfiBooth.Drive", code: code, userInfo: [NSLocalizedDescriptionKey: "Could not create folder \"\(name)\" (HTTP \(code))."])
        }
        return DriveFolderItem(id: id, name: (json["name"] as? String) ?? name)
    }

    public func ensureSubfolder(named name: String, inParentID parentID: String, accountID: String? = nil) async throws -> DriveFolderItem {
        let existing = try await listFolders(parentID: parentID.isEmpty ? "root" : parentID, accountID: accountID)
        if let found = existing.first(where: { $0.name.caseInsensitiveCompare(name) == .orderedSame }) {
            return found
        }
        return try await createFolder(named: name, inParentID: parentID, accountID: accountID)
    }

    /// Creates (or reuses) `InfiBooth / <Event Name>` inside the user's Drive and shares it publicly for Guest QR scanning.
    public func createEventFolder(eventName: String, makePublic: Bool = true, accountID: String? = nil) async throws -> DriveFolderItem {
        let root = try await ensureSubfolder(named: "InfiBooth", inParentID: "root", accountID: accountID)
        let folder = try await ensureSubfolder(named: eventName.isEmpty ? "Event" : eventName, inParentID: root.id, accountID: accountID)
        if makePublic {
            let token = try await validAccessToken(for: accountID)
            try await grantPublicReadPermission(fileID: folder.id, accessToken: token)
        }
        return folder
    }

    // MARK: - Multipart Upload
    /// Uploads file bytes only without granting public read permissions (allows caller to persist fileID before granting access).
    public func uploadFileData(
        data: Data,
        filename: String,
        folderID: String? = nil,
        accountID: String? = nil
    ) async throws -> GoogleDriveUploadResult {
        let accessToken = try await validAccessToken(for: accountID)
        let lower = filename.lowercased()
        let mime: String
        if lower.hasSuffix(".png") {
            mime = "image/png"
        } else if lower.hasSuffix(".gif") {
            mime = "image/gif"
        } else if lower.hasSuffix(".mp4") {
            mime = "video/mp4"
        } else {
            mime = "image/jpeg"
        }

        let boundary = "infibooth-\(UUID().uuidString)"
        var metadata: [String: Any] = ["name": filename, "mimeType": mime]
        if let fid = folderID, !fid.isEmpty { metadata["parents"] = [fid] }
        let metaBytes = try JSONSerialization.data(withJSONObject: metadata)

        var body = Data()
        body.append("--\(boundary)\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".data(using: .utf8)!)
        body.append(metaBytes)
        body.append("\r\n--\(boundary)\r\nContent-Type: \(mime)\r\n\r\n".data(using: .utf8)!)
        body.append(data)
        body.append("\r\n--\(boundary)--\r\n".data(using: .utf8)!)

        var req = URLRequest(url: URL(string: "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&supportsAllDrives=true&fields=id,webViewLink")!)
        req.httpMethod = "POST"
        req.setValue("Bearer \(accessToken)", forHTTPHeaderField: "Authorization")
        req.setValue("multipart/related; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
        req.httpBody = body

        let (respData, resp) = try await URLSession.shared.data(for: req)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 500
        guard (200...299).contains(code),
              let respJSON = try JSONSerialization.jsonObject(with: respData) as? [String: Any],
              let fileID = respJSON["id"] as? String else {
            throw NSError(domain: "InfiBooth.Drive", code: code,
                          userInfo: [NSLocalizedDescriptionKey: "Google Drive upload failed (HTTP \(code))."])
        }
        let shareURL = (respJSON["webViewLink"] as? String) ?? "https://drive.google.com/file/d/\(fileID)/view"
        return GoogleDriveUploadResult(fileID: fileID, shareURL: shareURL)
    }

    public func uploadJPEG(
        data: Data,
        filename: String,
        folderID: String? = nil,
        makePublic: Bool = true,
        accountID: String? = nil
    ) async throws -> GoogleDriveUploadResult {
        let uploaded = try await uploadFileData(data: data, filename: filename, folderID: folderID, accountID: accountID)
        if makePublic {
            try await grantPublicReadPermission(fileID: uploaded.fileID, accountID: accountID)
        }
        return uploaded
    }

    // MARK: - POSIX Loopback HTTP Helper for Desktop OAuth
    private static func openLoopbackListener() throws -> (Int32, UInt16) {
        let fd = Darwin.socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else {
            throw NSError(domain: "InfiBooth.Drive", code: 500, userInfo: [NSLocalizedDescriptionKey: "Could not open local OAuth socket."])
        }
        var yes: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &yes, socklen_t(MemoryLayout<Int32>.size))

        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = 0
        addr.sin_addr = in_addr(s_addr: inet_addr("127.0.0.1"))

        let bindRes = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                Darwin.bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        guard bindRes == 0, Darwin.listen(fd, 4) == 0 else {
            Darwin.close(fd)
            throw NSError(domain: "InfiBooth.Drive", code: 500, userInfo: [NSLocalizedDescriptionKey: "Could not bind local OAuth callback port."])
        }

        var boundAddr = sockaddr_in()
        var len = socklen_t(MemoryLayout<sockaddr_in>.size)
        withUnsafeMutablePointer(to: &boundAddr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                _ = Darwin.getsockname(fd, $0, &len)
            }
        }
        let port = UInt16(bigEndian: boundAddr.sin_port)
        return (fd, port)
    }

    private static func waitForOAuthCode(serverFD: Int32, expectedState: String, timeoutSeconds: Int) throws -> String {
        var pfd = pollfd(fd: serverFD, events: Int16(POLLIN), revents: 0)
        let ready = Darwin.poll(&pfd, 1, Int32(timeoutSeconds * 1000))
        guard ready > 0 else {
            throw NSError(domain: "InfiBooth.Drive", code: 408, userInfo: [NSLocalizedDescriptionKey: "Google sign-in timed out."])
        }
        let clientFD = Darwin.accept(serverFD, nil, nil)
        guard clientFD >= 0 else {
            throw NSError(domain: "InfiBooth.Drive", code: 500, userInfo: [NSLocalizedDescriptionKey: "Could not accept OAuth callback."])
        }
        defer { Darwin.close(clientFD) }

        // M14: Enforce an overall 5-second wall-clock deadline across all reads so slow-drip sockets cannot stall forever.
        let readDeadline = Date().addingTimeInterval(5.0)
        var accumulated = Data()
        var chunk = [UInt8](repeating: 0, count: 4096)
        let headerEnd = Data("\r\n\r\n".utf8)
        while accumulated.count < 16_384 {
            let remainingMs = Int32(max(0, readDeadline.timeIntervalSinceNow * 1000))
            if remainingMs <= 0 { break }
            var cpfd = pollfd(fd: clientFD, events: Int16(POLLIN), revents: 0)
            let pollRes = Darwin.poll(&cpfd, 1, remainingMs)
            if pollRes <= 0 { break }
            let n = Darwin.read(clientFD, &chunk, min(chunk.count, 16_384 - accumulated.count))
            if n <= 0 { break }
            accumulated.append(chunk, count: n)
            if accumulated.range(of: headerEnd) != nil { break }
        }

        func sendHTML(status: String, title: String, detail: String) {
            let html = """
            HTTP/1.1 \(status)\r
            Content-Type: text/html; charset=utf-8\r
            Connection: close\r
            \r
            <html><body style="font-family:-apple-system,sans-serif;text-align:center;padding:48px;">
            <h2>\(title)</h2>
            <p>\(detail)</p>
            </body></html>
            """
            _ = html.withCString { Darwin.write(clientFD, $0, strlen($0)) }
        }

        let requestText = String(data: accumulated, encoding: .utf8) ?? ""
        let firstLine = requestText.components(separatedBy: "\r\n").first ?? ""
        let parts = firstLine.split(separator: " ")
        let method = parts.first.map(String.init) ?? ""
        let pathPart = parts.dropFirst().first.map(String.init) ?? ""

        guard method == "GET",
              let comps = URLComponents(string: "http://127.0.0.1\(pathPart)"),
              comps.path == "/callback",
              let items = comps.queryItems else {
            sendHTML(status: "400 Bad Request", title: "Sign-in Failed", detail: "Invalid OAuth callback request.")
            throw NSError(domain: "InfiBooth.Drive", code: 400, userInfo: [NSLocalizedDescriptionKey: "Invalid OAuth callback."])
        }
        if let err = items.first(where: { $0.name == "error" })?.value {
            sendHTML(status: "400 Bad Request", title: "Sign-in Cancelled", detail: "You can close this tab and try again in InfiBooth.")
            throw NSError(domain: "InfiBooth.Drive", code: 401, userInfo: [NSLocalizedDescriptionKey: "Google sign-in cancelled (\(err))."])
        }
        let state = items.first(where: { $0.name == "state" })?.value
        guard state == expectedState,
              let code = items.first(where: { $0.name == "code" })?.value, !code.isEmpty else {
            sendHTML(status: "400 Bad Request", title: "Sign-in Verification Failed", detail: "Security state mismatch. Please restart sign-in from InfiBooth.")
            throw NSError(domain: "InfiBooth.Drive", code: 400, userInfo: [NSLocalizedDescriptionKey: "OAuth state mismatch or missing code."])
        }
        sendHTML(status: "200 OK", title: "Signed in to InfiBooth", detail: "You can close this tab and return to InfiBooth.")
        return code
    }

    private static func randomURLSafeString(byteCount: Int) -> String {
        var bytes = [UInt8](repeating: 0, count: byteCount)
        _ = SecRandomCopyBytes(kSecRandomDefault, byteCount, &bytes)
        return Data(bytes).base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }

    private static func sha256Base64URL(_ input: String) -> String {
        let digest = SHA256.hash(data: Data(input.utf8))
        return Data(digest).base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }
}
