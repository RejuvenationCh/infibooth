import Foundation

public struct GoogleDriveUploadResult: Equatable, Sendable {
    public let fileID: String
    public let shareURL: String
}

/// Native URLSession Google Drive v3 REST uploader compatible with `gdrive_tokens.json`.
public struct GoogleDriveClient: Sendable {
    public let tokensURL: URL

    public init(paths: AppPaths = AppPaths()) {
        self.tokensURL = paths.driveTokensFile
    }

    public var isConfigured: Bool {
        FileManager.default.fileExists(atPath: tokensURL.path)
    }

    public func uploadJPEG(
        data: Data,
        filename: String,
        folderID: String? = nil,
        makePublic: Bool = true
    ) async throws -> GoogleDriveUploadResult {
        let tokenData = try Data(contentsOf: tokensURL)
        guard let json = try JSONSerialization.jsonObject(with: tokenData) as? [String: Any],
              let accessToken = json["access_token"] as? String, !accessToken.isEmpty else {
            throw NSError(domain: "InfiBooth.Drive", code: 401,
                          userInfo: [NSLocalizedDescriptionKey: "Google Drive token missing. Run tools/gdrive_auth.py to sign in."])
        }

        let boundary = "infibooth-\(UUID().uuidString)"
        var metadata: [String: Any] = ["name": filename, "mimeType": "image/jpeg"]
        if let fid = folderID, !fid.isEmpty { metadata["parents"] = [fid] }
        let metaBytes = try JSONSerialization.data(withJSONObject: metadata)

        var body = Data()
        body.append("--\(boundary)\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".data(using: .utf8)!)
        body.append(metaBytes)
        body.append("\r\n--\(boundary)\r\nContent-Type: image/jpeg\r\n\r\n".data(using: .utf8)!)
        body.append(data)
        body.append("\r\n--\(boundary)--\r\n".data(using: .utf8)!)

        var req = URLRequest(url: URL(string: "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&supportsAllDrives=true&fields=id,webViewLink")!)
        req.httpMethod = "POST"
        req.setValue("Bearer \(accessToken)", forHTTPHeaderField: "Authorization")
        req.setValue("multipart/related; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
        req.httpBody = body

        let (respData, resp) = try await URLSession.shared.data(for: req)
        guard let http = resp as? HTTPURLResponse, (200...299).contains(http.statusCode),
              let respJSON = try JSONSerialization.jsonObject(with: respData) as? [String: Any],
              let fileID = respJSON["id"] as? String else {
            throw NSError(domain: "InfiBooth.Drive", code: 500,
                          userInfo: [NSLocalizedDescriptionKey: "Google Drive upload failed."])
        }

        if makePublic {
            var permReq = URLRequest(url: URL(string: "https://www.googleapis.com/drive/v3/files/\(fileID)/permissions?supportsAllDrives=true")!)
            permReq.httpMethod = "POST"
            permReq.setValue("Bearer \(accessToken)", forHTTPHeaderField: "Authorization")
            permReq.setValue("application/json", forHTTPHeaderField: "Content-Type")
            permReq.httpBody = try JSONSerialization.data(withJSONObject: ["role": "reader", "type": "anyone"])
            _ = try? await URLSession.shared.data(for: permReq)
        }

        let shareURL = (respJSON["webViewLink"] as? String) ?? "https://drive.google.com/file/d/\(fileID)/view"
        return GoogleDriveUploadResult(fileID: fileID, shareURL: shareURL)
    }
}
