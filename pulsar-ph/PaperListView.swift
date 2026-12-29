//
//  PaperListView.swift
//  pulsar-ph
//

import SwiftUI

/// The main feed: a For You / Newest switch above a scrolling list of papers,
/// with loading, empty, and error states.
struct PaperListView: View {
    let feed: PaperFeedModel
    /// Which feed is showing; owned by ContentView so the choice is remembered.
    @Binding var kind: FeedKind

    private var state: FeedState { feed.state(of: kind) }

    var body: some View {
        List(state.papers) { paper in
            let hidden = feed.isHidden(paper)
            // Tapping pushes the value; `.navigationDestination` below decides what screen to show.
            NavigationLink(value: paper) {
                PaperRowView(paper: paper, isHidden: hidden)
            }
            // Swipe left to hide (or unhide, if already hidden). A full swipe triggers it directly.
            .swipeActions(edge: .trailing, allowsFullSwipe: true) {
                Button {
                    Task { await feed.toggleHide(paper) }
                } label: {
                    Label(hidden ? "Unhide" : "Hide", systemImage: hidden ? "eye" : "eye.slash")
                }
                .tint(hidden ? .blue : .gray)
            }
        }
        .listStyle(.plain)
        .navigationDestination(for: Paper.self) { paper in
            PaperDetailView(paper: paper, feed: feed)
        }
        .refreshable { await feed.refresh(kind) }
        // Pinned above the list: the feed switch and a line explaining the order.
        // `safeAreaBar` (vs. `safeAreaInset`) blurs rows that scroll underneath it,
        // the same way the navigation bar does.
        .safeAreaBar(edge: .top) {
            header
        }
        // Load a feed the first time it's shown (e.g. the first switch to Newest)
        .task(id: kind) {
            await feed.loadIfNeeded(kind)
        }
        // Shown on top of the (empty) list when there's nothing to display yet.
        .overlay {
            if state.papers.isEmpty {
                emptyState
            }
        }
        // A refresh failed but older papers are still showing: tell the user with an alert.
        .alert("Couldn't Refresh", isPresented: showRefreshError) {
            Button("OK", role: .cancel) {}
        } message: {
            Text(state.errorMessage ?? "")
        }
    }

    private var header: some View {
        VStack(spacing: 6) {
            Picker("Feed", selection: $kind) {
                ForEach(FeedKind.allCases) { kind in
                    Text(kind.title).tag(kind)
                }
            }
            .pickerStyle(.segmented)

            Group {
                switch kind {
                case .forYou where feed.isRanked(.forYou):
                    Label("Ranked for you", systemImage: "sparkles")
                case .forYou:
                    Text("Newest first until there's enough feedback. Like, save, or hide papers to train your ranking.")
                case .newest:
                    Text("Newest submissions first")
                }
            }
            .font(.caption)
            .foregroundStyle(.secondary)
            .multilineTextAlignment(.center)
        }
        .padding(.horizontal)
        .padding(.bottom, 8)
    }

    @ViewBuilder
    private var emptyState: some View {
        if state.isLoading {
            ProgressView(kind == .forYou ? "Ranking today's papers…" : "Fetching today's papers…")
        } else if let message = state.errorMessage {
            ContentUnavailableView {
                Label("Can't Load Papers", systemImage: "wifi.exclamationmark")
            } description: {
                Text(message)
            } actions: {
                Button("Try Again") {
                    Task { await feed.refresh(kind) }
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
            get: { state.errorMessage != nil && !state.papers.isEmpty },
            set: { if !$0 { feed.clearError(kind) } }
        )
    }
}

/// One row in the feed: title, authors, a short abstract preview, and the date.
/// Hidden papers are dimmed so they're easy to skip past.
struct PaperRowView: View {
    let paper: Paper
    var isHidden = false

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

            HStack(spacing: 6) {
                Text(paper.published)
                if isHidden {
                    Label("Hidden", systemImage: "eye.slash")
                }
            }
            .font(.caption)
            .foregroundStyle(.tertiary)
        }
        .padding(.vertical, 4)
        // Keep the row divider starting at the left edge; otherwise iOS lines it up
        // with the "Hidden" label's text.
        .alignmentGuide(.listRowSeparatorLeading) { $0[.leading] }
        .opacity(isHidden ? 0.4 : 1)
        .animation(.default, value: isHidden)
    }
}

#Preview("Ranked feed") {
    @Previewable @State var kind = FeedKind.forYou
    NavigationStack {
        PaperListView(feed: PaperFeedModel(papers: Paper.samples.enumerated().map { index, paper in
            var paper = paper
            paper.score = Double(3 - index)  // pretend a model ranked these
            paper.hidden = (index == 2)      // show what a hidden row looks like
            return paper
        }), kind: $kind)
            .navigationTitle("Today")
    }
}

#Preview("Error") {
    @Previewable @State var kind = FeedKind.forYou
    // No backend address, so loading fails immediately and shows the error state
    NavigationStack {
        PaperListView(feed: PaperFeedModel(), kind: $kind)
            .navigationTitle("Today")
    }
}
