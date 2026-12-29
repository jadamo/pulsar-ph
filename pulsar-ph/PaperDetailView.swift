//
//  PaperDetailView.swift
//  pulsar-ph
//

import SwiftUI

/// Full view of one paper: title, all authors, the complete abstract, and links out.
struct PaperDetailView: View {
    let paper: Paper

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
    }
}

#Preview {
    NavigationStack {
        PaperDetailView(paper: Paper.samples[0])
    }
}
