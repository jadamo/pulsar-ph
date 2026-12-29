//
//  PaperListView.swift
//  pulsar-ph
//

import SwiftUI

/// The main feed: a scrolling list of papers, with loading, empty, and error states.
struct PaperListView: View {
    let feed: PaperFeedModel
    /// Called for pull-to-refresh and the "Try Again" button.
    let onRefresh: () async -> Void

    var body: some View {
        List(feed.papers) { paper in
            // Tapping pushes the value; `.navigationDestination` below decides what screen to show.
            NavigationLink(value: paper) {
                PaperRowView(paper: paper)
            }
        }
        .listStyle(.plain)
        .navigationDestination(for: Paper.self) { paper in
            PaperDetailView(paper: paper, feed: feed)
        }
        .refreshable { await onRefresh() }
        // Shown on top of the (empty) list when there's nothing to display yet.
        .overlay {
            if feed.papers.isEmpty {
                emptyState
            }
        }
        // A refresh failed but older papers are still showing: tell the user with an alert.
        .alert("Couldn't Refresh", isPresented: showRefreshError) {
            Button("OK", role: .cancel) {}
        } message: {
            Text(feed.errorMessage ?? "")
        }
    }

    @ViewBuilder
    private var emptyState: some View {
        if feed.isLoading {
            ProgressView("Fetching today's papers…")
        } else if let message = feed.errorMessage {
            ContentUnavailableView {
                Label("Can't Load Papers", systemImage: "wifi.exclamationmark")
            } description: {
                Text(message)
            } actions: {
                Button("Try Again") {
                    Task { await onRefresh() }
                }
                .buttonStyle(.borderedProminent)
            }
        } else {
            ContentUnavailableView("No Papers",
                                   systemImage: "doc.text.magnifyingglass",
                                   description: Text("Pull down to refresh."))
        }
    }

    /// True only when there's an error *and* papers on screen (the empty case uses `emptyState`).
    private var showRefreshError: Binding<Bool> {
        Binding(
            get: { feed.errorMessage != nil && !feed.papers.isEmpty },
            set: { if !$0 { feed.errorMessage = nil } }
        )
    }
}

/// One row in the feed: title, authors, a short abstract preview, and the date.
struct PaperRowView: View {
    let paper: Paper

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(paper.title)
                .font(.headline)
                .lineLimit(3)

            Text(paper.authorSummary)
                .font(.subheadline)
                .foregroundStyle(.secondary)
                .lineLimit(1)

            Text(paper.abstract)
                .font(.footnote)
                .foregroundStyle(.secondary)
                .lineLimit(3)

            Text(paper.published)
                .font(.caption)
                .foregroundStyle(.tertiary)
        }
        .padding(.vertical, 4)
    }
}

#Preview("Feed") {
    NavigationStack {
        PaperListView(feed: PaperFeedModel(papers: Paper.samples), onRefresh: {})
            .navigationTitle("Today")
    }
}

#Preview("Error") {
    let feed = PaperFeedModel()
    feed.errorMessage = "Can't reach the backend at http://127.0.0.1:8000. Is ./backend/run.sh running?"
    return NavigationStack {
        PaperListView(feed: feed, onRefresh: {})
            .navigationTitle("Today")
    }
}
