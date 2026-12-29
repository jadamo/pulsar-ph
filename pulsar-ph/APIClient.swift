//
//  APIClient.swift
//  pulsar-ph
//
//  Created by Joey Adamo on 12/29/26.
//

import Foundation

/// Talks to the pulsar-ph FastAPI backend.
///
/// All networking lives here, so views and models never build URLs or parse JSON
/// themselves. When the backend gains new endpoints (feed, stats), add a method
/// here for each one.
struct APIClient {
    /// Where the backend lives. The default works for the iOS Simulator, which shares
    /// the Mac's network. A physical iPhone needs the Mac's Wi-Fi address instead
    /// (printed by `./backend/run.sh`), which can be entered in the app's Settings.
    static let defaultBaseURL = "http://127.0.0.1:8000"

    let baseURL: URL

    /// Returns nil if the string isn't a usable http(s) address, e.g. a typo in Settings.
    init?(baseURLString: String) {
        let trimmed = baseURLString.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let url = URL(string: trimmed),
              let scheme = url.scheme, ["http", "https"].contains(scheme),
              url.host() != nil
        else { return nil }
        self.baseURL = url
    }

    // MARK: - Endpoints

    /// Recent papers with liked/saved/hidden flags, either ranked for you
    /// (GET /feed) or newest first (GET /arxiv/paper_list).
    func fetchPapers(_ kind: FeedKind, numPapers: Int = 100) async throws -> [Paper] {
        let path = switch kind {
        case .forYou: "feed"
        case .newest: "arxiv/paper_list"
        }
        var components = URLComponents(url: baseURL.appending(path: path),
                                       resolvingAgainstBaseURL: false)
        components?.queryItems = [URLQueryItem(name: "num_papers", value: String(numPapers))]
        guard let url = components?.url else { throw APIError.invalidAddress }

        return try decode([Paper].self, from: try await get(url))
    }

    /// GET /saved: saved papers, most recently saved first.
    func fetchSaved() async throws -> [Paper] {
        try decode([Paper].self, from: try await get(baseURL.appending(path: "saved")))
    }

    /// POST /interactions: records a click/like/save/etc. and returns the paper's new status.
    func sendInteraction(_ type: InteractionType, paperID: String) async throws -> PaperStatus {
        var request = URLRequest(url: baseURL.appending(path: "interactions"))
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(InteractionRequest(paperID: paperID, type: type))
        request.timeoutInterval = 10

        return try decode(PaperStatus.self, from: try await perform(request))
    }

    /// DELETE /data: erases all papers, likes, saves, and history on the backend
    /// (the backend writes a backup copy first).
    func purgeData() async throws -> PurgeResult {
        var request = URLRequest(url: baseURL.appending(path: "data"))
        request.httpMethod = "DELETE"
        request.timeoutInterval = 30
        return try decode(PurgeResult.self, from: try await perform(request))
    }

    /// GET /health: true if the backend answers. Used by the "Test Connection" button.
    func checkHealth() async -> Bool {
        do {
            _ = try await get(baseURL.appending(path: "health"), timeout: 5)
            return true
        } catch {
            return false
        }
    }

    // MARK: - Helpers

    /// Performs a GET request and returns the body.
    private func get(_ url: URL, timeout: TimeInterval = 30) async throws -> Data {
        var request = URLRequest(url: url)
        // The backend waits on arXiv, which can take a few seconds, but don't hang forever.
        request.timeoutInterval = timeout
        return try await perform(request)
    }

    /// Sends any request and returns the body, turning failures into an `APIError`.
    private func perform(_ request: URLRequest) async throws -> Data {
        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await URLSession.shared.data(for: request)
        } catch let error as URLError where error.code != .cancelled {
            throw APIError.unreachable(baseURL, error)
        }

        if let http = response as? HTTPURLResponse, !(200..<300).contains(http.statusCode) {
            throw APIError.badStatus(http.statusCode)
        }
        return data
    }

    /// Converts JSON into a Swift type. A failure here usually means the backend and
    /// app models have drifted apart (e.g. a field was renamed on one side only).
    private func decode<T: Decodable>(_ type: T.Type, from data: Data) throws -> T {
        do {
            return try JSONDecoder().decode(type, from: data)
        } catch {
            throw APIError.unexpectedResponse(error)
        }
    }
}

// MARK: - Request / response types

/// The kinds of user actions the backend records. Must match `InteractionType` in `backend/db.py`.
enum InteractionType: String, Codable {
    case click, like, unlike, save, unsave, hide, unhide
}

/// Body of POST /interactions.
private struct InteractionRequest: Encodable {
    let paperID: String
    let type: InteractionType

    enum CodingKeys: String, CodingKey {
        case paperID = "paper_id"   // Python uses snake_case
        case type
    }
}

/// A paper's liked/saved/hidden status, as confirmed by the backend.
struct PaperStatus: Decodable, Equatable {
    var liked: Bool
    var saved: Bool
    var hidden: Bool
}

/// Response of DELETE /data.
struct PurgeResult: Decodable {
    let papersDeleted: Int
    let interactionsDeleted: Int
    let backupPath: String

    enum CodingKeys: String, CodingKey {
        case papersDeleted = "papers_deleted"
        case interactionsDeleted = "interactions_deleted"
        case backupPath = "backup_path"
    }
}

// MARK: - Errors

/// Errors with messages written to be shown directly in the UI.
enum APIError: LocalizedError {
    case invalidAddress
    case unreachable(URL, URLError)
    case badStatus(Int)
    case unexpectedResponse(Error)

    var errorDescription: String? {
        switch self {
        case .invalidAddress:
            return "The backend address isn't valid. Check it in Settings."
        case .unreachable(let url, _):
            return "Can't reach the backend at \(url.absoluteString). Is ./backend/run.sh running?"
        case .badStatus(let code):
            return "The backend returned an error (HTTP \(code)). Check the server's terminal output."
        case .unexpectedResponse:
            return "The backend sent data the app didn't understand. The app and backend may be out of sync."
        }
    }
}
