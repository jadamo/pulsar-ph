//
//  SavedPapersView.swift
//  pulsar-ph
//

import SwiftUI

/// The Saved tab: papers you've bookmarked, most recently saved first.
struct SavedPapersView: View {
    let feed: PaperFeedModel

    var body: some View {
        List(feed.savedPapers) { paper in
            NavigationLink(value: paper) {
                PaperRowView(paper: paper, isHidden: feed.isHidden(paper))
            }
        }
        .listStyle(.plain)
        .navigationDestination(for: Paper.self) { paper in
            PaperDetailView(paper: paper, feed: feed)
        }
        .refreshable { await feed.loadSaved() }
        .overlay {
            if feed.savedPapers.isEmpty {
                emptyState
            }
        }
    }

    @ViewBuilder
    private var emptyState: some View {
        if feed.isLoadingSaved {
            ProgressView()
        } else if let message = feed.savedErrorMessage {
            ContentUnavailableView {
                Label("Can't Load Saved Papers", systemImage: "wifi.exclamationmark")
            } description: {
                Text(message)
            } actions: {
                Button("Try Again") {
                    Task { await feed.loadSaved() }
                }
                .buttonStyle(.borderedProminent)
            }
        } else {
            ContentUnavailableView("No Saved Papers",
                                   systemImage: "bookmark",
                                   description: Text("Tap Save on a paper to keep it here."))
        }
    }
}

#Preview("Saved") {
    NavigationStack {
        SavedPapersView(feed: PaperFeedModel(savedPapers: Array(Paper.samples.prefix(2))))
            .navigationTitle("Saved")
    }
}

#Preview("Empty") {
    NavigationStack {
        SavedPapersView(feed: PaperFeedModel())
            .navigationTitle("Saved")
    }
}
