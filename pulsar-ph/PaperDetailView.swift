//
//  PaperDetailView.swift
//  pulsar-ph
//

import SwiftUI

/// Full view of one paper: title, all authors, Like/Save buttons, the complete abstract, and links out.
struct PaperDetailView: View {
    let paper: Paper
    let feed: PaperFeedModel

    /// Lives as long as this screen is on the navigation stack, so coming back from the
    /// in-app browser doesn't log a second click.
    @State private var hasRecordedClick = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Text(paper.title)
                    .font(.title2.bold())

                Text(paper.authors.joined(separator: ", "))
                    .font(.subheadline)
                    .foregroundStyle(.secondary)

                HStack {
                    Label(paper.published, systemImage: "calendar")
                    Spacer()
                    Text("arXiv:\(paper.id)")
                        .monospaced()
                }
                .font(.caption)
                .foregroundStyle(.secondary)

                actionButtons

                Divider()

                Text(paper.abstract)
                    .font(.body)
                    .textSelection(.enabled)  // long-press to copy parts of the abstract

                // `Link` opens the URL; ContentView makes these open in an in-app browser.
                HStack(spacing: 12) {
                    Link(destination: paper.url) {
                        Label("arXiv Page", systemImage: "safari")
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.bordered)

                    if let pdfURL = paper.pdfURL {
                        Link(destination: pdfURL) {
                            Label("PDF", systemImage: "doc.richtext")
                                .frame(maxWidth: .infinity)
                        }
                        .buttonStyle(.borderedProminent)
                    }
                }
                .padding(.top, 8)
            }
            .padding()
        }
        .navigationTitle("Abstract")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ShareLink(item: paper.url)
        }
        // Opening a paper is a (weak) signal of interest for the ranking model.
        .task {
            guard !hasRecordedClick else { return }
            hasRecordedClick = true
            await feed.recordClick(paper)
        }
        .alert("Couldn't Update Paper", isPresented: showActionError) {
            Button("OK", role: .cancel) {}
        } message: {
            Text(feed.actionErrorMessage ?? "")
        }
    }

    /// Like and Save buttons. The icon fills in when active; both are disabled briefly
    /// while the change is being sent to the backend.
    private var actionButtons: some View {
        let liked = feed.isLiked(paper)
        let saved = feed.isSaved(paper)

        return HStack(spacing: 12) {
            Button {
                Task { await feed.toggleLike(paper) }
            } label: {
                Label(liked ? "Liked" : "Like", systemImage: liked ? "heart.fill" : "heart")
                    .contentTransition(.symbolEffect(.replace))
                    .frame(maxWidth: .infinity)
            }
            .tint(.red)

            Button {
                Task { await feed.toggleSave(paper) }
            } label: {
                Label(saved ? "Saved" : "Save", systemImage: saved ? "bookmark.fill" : "bookmark")
                    .contentTransition(.symbolEffect(.replace))
                    .frame(maxWidth: .infinity)
            }
        }
        .buttonStyle(.bordered)
        .disabled(feed.isUpdating(paper))
    }

    private var showActionError: Binding<Bool> {
        Binding(
            get: { feed.actionErrorMessage != nil },
            set: { if !$0 { feed.actionErrorMessage = nil } }
        )
    }
}

#Preview {
    NavigationStack {
        PaperDetailView(paper: Paper.samples[0], feed: PaperFeedModel(papers: Paper.samples))
    }
}
