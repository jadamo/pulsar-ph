//
//  PaperFeedModel.swift
//  pulsar-ph
//
//  Created by Joey Adamo on 12/29/26.
//

import Foundation
import Observation

/// Holds the state of the paper feed: the papers, whether they're loading, and any error.
///
/// `@Observable` makes SwiftUI redraw any view that reads one of these properties
/// whenever it changes. Views only display this state and call `refresh`; they don't
/// know anything about networking.
@Observable
final class PaperFeedModel {
    private(set) var papers: [Paper]
    private(set) var isLoading = false
    /// Message to show the user when the last refresh failed; nil when everything is fine.
    var errorMessage: String?

    init(papers: [Paper] = []) {
        self.papers = papers
    }

    /// Fetches the latest papers. On failure, keeps any papers already on screen
    /// and sets `errorMessage` instead.
    func refresh(from client: APIClient?) async {
        guard let client else {
            errorMessage = APIError.invalidAddress.errorDescription
            return
        }
        guard !isLoading else { return }  // ignore overlapping refreshes

        isLoading = true
        defer { isLoading = false }

        do {
            papers = try await client.fetchPapers()
            errorMessage = nil
        } catch is CancellationError {
            // The view went away mid-request (e.g. the address changed); not an error.
        } catch let error as URLError where error.code == .cancelled {
            // Same as above, reported by URLSession.
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}
