//
//  PaperFeedModel.swift
//  pulsar-ph
//
//  Created by Joey Adamo on 12/29/26.
//

import Foundation
import Observation

/// The two ways the Today tab can order papers.
enum FeedKind: String, CaseIterable, Identifiable {
    /// Ordered by the ranking model (backend `/feed`)
    case forYou
    /// Newest submissions first, no personalization (backend `/arxiv/paper_list`)
    case newest

    var id: Self { self }

    var title: String {
        switch self {
        case .forYou: "For You"
        case .newest: "Newest"
        }
    }
}

/// What one feed is currently showing.
struct FeedState {
    var papers: [Paper] = []
    var isLoading = false
    /// Shown when the feed fails to load; nil when everything is fine.
    var errorMessage: String?
}

/// Holds the app's paper state: the feeds, saved papers, liked/saved/hidden status, and errors.
///
/// `@Observable` makes SwiftUI redraw any view that reads one of these properties
/// whenever it changes. Views only display this state and call methods like `refresh`
/// or `toggleSave`; they don't know anything about networking.
@Observable
final class PaperFeedModel {
    /// Which backend to talk to. Set by ContentView whenever the address in Settings changes.
    var client: APIClient?

    /// One entry per feed that has been loaded (see `state(of:)`).
    private var feeds: [FeedKind: FeedState] = [:]
    private(set) var savedPapers: [Paper]
    private(set) var isLoadingSaved = false

    /// Shown when the Saved list fails to load.
    var savedErrorMessage: String?
    /// Shown when a like/save couldn't be sent to the backend.
    var actionErrorMessage: String?

    /// Up-to-date liked/saved status for every paper we know about, keyed by paper id.
    /// This is the single source of truth, so the feed, Saved tab, and detail screen
    /// always agree even though each holds its own copy of a `Paper`.
    private var status: [String: PaperStatus] = [:]
    /// Papers with a like/save request still in flight (their buttons are disabled meanwhile).
    private var pendingPaperIDs: Set<String> = []

    /// `papers` pre-fills the For You feed (handy for Xcode Previews).
    init(papers: [Paper] = [], savedPapers: [Paper] = []) {
        self.savedPapers = savedPapers
        if !papers.isEmpty {
            feeds[.forYou] = FeedState(papers: papers)
        }
        remember(papers)
        remember(savedPapers)
    }

    // MARK: - Reading feeds

    func state(of kind: FeedKind) -> FeedState { feeds[kind] ?? FeedState() }

    /// True when the For You feed was actually ordered by a trained model
    /// (before the first training run, the backend sends it newest-first with no scores).
    func isRanked(_ kind: FeedKind) -> Bool {
        kind == .forYou && state(of: kind).papers.contains { $0.score != nil }
    }

    /// Dismisses a feed's error message (e.g. after the user taps OK on the alert).
    func clearError(_ kind: FeedKind) {
        feeds[kind, default: FeedState()].errorMessage = nil
    }

    // MARK: - Reading status

    func isLiked(_ paper: Paper) -> Bool { status[paper.id]?.liked ?? paper.liked }
    func isSaved(_ paper: Paper) -> Bool { status[paper.id]?.saved ?? paper.saved }
    func isHidden(_ paper: Paper) -> Bool { status[paper.id]?.hidden ?? paper.hidden }
    func isUpdating(_ paper: Paper) -> Bool { pendingPaperIDs.contains(paper.id) }

    // MARK: - Loading

    /// Fetches the latest papers for one feed. On failure, keeps any papers already on
    /// screen and sets that feed's `errorMessage` instead.
    func refresh(_ kind: FeedKind) async {
        guard let client else {
            feeds[kind, default: FeedState()].errorMessage = APIError.invalidAddress.errorDescription
            return
        }
        guard !state(of: kind).isLoading else { return }  // ignore overlapping refreshes

        feeds[kind, default: FeedState()].isLoading = true
        defer { feeds[kind]?.isLoading = false }

        do {
            let fetched = try await client.fetchPapers(kind)
            remember(fetched)
            feeds[kind]?.papers = fetched
            feeds[kind]?.errorMessage = nil
        } catch where Self.isCancellation(error) {
            // The view went away mid-request (e.g. the address changed); not an error.
        } catch {
            feeds[kind]?.errorMessage = error.localizedDescription
        }
    }

    /// Loads a feed only if it has never been loaded (used when switching to it).
    func loadIfNeeded(_ kind: FeedKind) async {
        let current = state(of: kind)
        if current.papers.isEmpty && !current.isLoading && current.errorMessage == nil {
            await refresh(kind)
        }
    }

    /// Forgets a feed's papers so it reloads the next time it's shown
    /// (e.g. after switching to a different backend).
    func discard(_ kind: FeedKind) {
        feeds[kind] = nil
    }

    /// Fetches the saved papers for the Saved tab.
    func loadSaved() async {
        guard let client else {
            savedErrorMessage = APIError.invalidAddress.errorDescription
            return
        }
        guard !isLoadingSaved else { return }

        isLoadingSaved = true
        defer { isLoadingSaved = false }

        do {
            let fetched = try await client.fetchSaved()
            remember(fetched)
            savedPapers = fetched
            savedErrorMessage = nil
        } catch where Self.isCancellation(error) {
            // Not an error; see `refresh`.
        } catch {
            savedErrorMessage = error.localizedDescription
        }
    }

    // MARK: - Interactions

    func toggleLike(_ paper: Paper) async {
        await update(paper, sending: isLiked(paper) ? .unlike : .like) { $0.liked.toggle() }
    }

    func toggleSave(_ paper: Paper) async {
        await update(paper, sending: isSaved(paper) ? .unsave : .save) { $0.saved.toggle() }
    }

    /// Hiding says "not interested": the negative signal for the ranking model.
    func toggleHide(_ paper: Paper) async {
        await update(paper, sending: isHidden(paper) ? .unhide : .hide) { $0.hidden.toggle() }
    }

    /// Logs that the paper was opened. A training signal only, so failures are ignored
    /// rather than interrupting the user with an error.
    func recordClick(_ paper: Paper) async {
        _ = try? await client?.sendInteraction(.click, paperID: paper.id)
    }

    /// Updates the screen immediately ("optimistic update"), then tells the backend.
    /// If the backend can't be reached, puts things back the way they were and shows an error.
    private func update(_ paper: Paper,
                        sending type: InteractionType,
                        change: (inout PaperStatus) -> Void) async {
        guard let client else {
            actionErrorMessage = APIError.invalidAddress.errorDescription
            return
        }
        guard !pendingPaperIDs.contains(paper.id) else { return }  // ignore rapid double taps

        let previous = PaperStatus(liked: isLiked(paper), saved: isSaved(paper), hidden: isHidden(paper))
        var next = previous
        change(&next)
        apply(next, to: paper)

        pendingPaperIDs.insert(paper.id)
        defer { pendingPaperIDs.remove(paper.id) }

        do {
            let confirmed = try await client.sendInteraction(type, paperID: paper.id)
            apply(confirmed, to: paper)
        } catch {
            apply(previous, to: paper)
            if !Self.isCancellation(error) {
                actionErrorMessage = error.localizedDescription
            }
        }
    }

    // MARK: - Reset

    /// Erases all paper data (and the trained ranking model) on the backend, clears everything
    /// held locally, then reloads the feeds that were showing (nothing liked, saved, or hidden).
    /// Throws if the backend couldn't do it, so the caller can show the error.
    func purgeAllData() async throws -> PurgeResult {
        guard let client else { throw APIError.invalidAddress }
        let result = try await client.purgeData()

        let loadedFeeds = FeedKind.allCases.filter { !state(of: $0).papers.isEmpty }
        status = [:]
        savedPapers = []
        feeds = [:]
        for kind in loadedFeeds {
            await refresh(kind)
        }
        return result
    }

    // MARK: - Helpers

    /// Records a paper's status and keeps the Saved list in sync with it.
    private func apply(_ newStatus: PaperStatus, to paper: Paper) {
        status[paper.id] = newStatus
        let inSavedList = savedPapers.contains { $0.id == paper.id }
        if newStatus.saved && !inSavedList {
            savedPapers.insert(paper, at: 0)   // newest saves appear first, like the backend
        } else if !newStatus.saved && inSavedList {
            savedPapers.removeAll { $0.id == paper.id }
        }
    }

    /// Stores the liked/saved/hidden flags that came with freshly fetched papers.
    private func remember(_ papers: [Paper]) {
        for paper in papers {
            status[paper.id] = PaperStatus(liked: paper.liked, saved: paper.saved, hidden: paper.hidden)
        }
    }

    private static func isCancellation(_ error: Error) -> Bool {
        error is CancellationError || (error as? URLError)?.code == .cancelled
    }
}
