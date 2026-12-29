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
/// themselves. When the backend gains new endpoints (saves, likes, feed, stats),
/// add a method here for each one.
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

    /// GET /arxiv/paper_list: recent papers, newest first.
    func fetchPapers(numPapers: Int = 100) async throws -> [Paper] {
        var components = URLComponents(url: baseURL.appending(path: "arxiv/paper_list"),
                                       resolvingAgainstBaseURL: false)
        components?.queryItems = [URLQueryItem(name: "num_papers", value: String(numPapers))]
        guard let url = components?.url else { throw APIError.invalidAddress }

        let data = try await get(url)
        do {
            return try JSONDecoder().decode([Paper].self, from: data)
        } catch {
            // The JSON didn't match `Paper`; usually means the backend and app models drifted apart.
            throw APIError.unexpectedResponse(error)
        }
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

    /// Performs a GET request and returns the body, turning failures into an `APIError`.
    private func get(_ url: URL, timeout: TimeInterval = 30) async throws -> Data {
        var request = URLRequest(url: url)
        // The backend waits on arXiv, which can take a few seconds, but don't hang forever.
        request.timeoutInterval = timeout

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
}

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
