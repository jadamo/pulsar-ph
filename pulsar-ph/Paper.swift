//
//  Paper.swift
//  pulsar-ph
//
//  Created by Joey Adamo on 12/29/26.
//

import Foundation

/// One arXiv paper, as returned by the backend's `/arxiv/paper_list` endpoint.
///
/// The property names match the JSON keys exactly, so `Codable` can convert the
/// JSON into this struct automatically. Keep this in sync with the `Paper`
/// Pydantic model in `backend/app/main.py`.
///
/// - `Identifiable`: lets SwiftUI lists tell papers apart (uses `id`).
/// - `Hashable`: lets a paper be used as a navigation value (tap row -> detail screen).
struct Paper: Codable, Identifiable, Hashable {
    /// Version-less arXiv id, e.g. "2412.01234"
    let id: String
    /// Link to the arXiv abstract page
    let url: URL
    let title: String
    let abstract: String
    let authors: [String]
    /// Submission date as "YYYY-MM-DD"
    let published: String
    /// Whether you'd liked / saved / hidden this paper when it was fetched. After you tap
    /// a button, the up-to-date values live in `PaperFeedModel` (`isLiked` / `isSaved` / `isHidden`).
    var liked = false
    var saved = false
    var hidden = false
    /// The ranking model's score (higher = more likely to interest you). Only present in the
    /// For You feed once a model has been trained; nil otherwise.
    var score: Double? = nil

    /// Link to the PDF, built from the id (e.g. https://arxiv.org/pdf/2412.01234)
    var pdfURL: URL? {
        URL(string: "https://arxiv.org/pdf/\(id)")
    }

    /// Short author list for compact rows: "A. Smith", "A. Smith & B. Jones", or "A. Smith et al."
    var authorSummary: String {
        switch authors.count {
        case 0: return "Unknown authors"
        case 1: return authors[0]
        case 2: return "\(authors[0]) & \(authors[1])"
        default: return "\(authors[0]) et al."
        }
    }
}

// MARK: - Sample data

extension Paper {
    /// Fake papers used by Xcode Previews, so views can be designed without the backend running.
    static let samples: [Paper] = [
        Paper(
            id: "2612.27221",
            url: URL(string: "https://arxiv.org/abs/2612.27221")!,
            title: "JWST PRIMER Data Release: deep and wide NIRCam+MIRI imaging",
            abstract: "We present the data release of the PRIMER survey, combining deep NIRCam and MIRI imaging over the COSMOS and UDS fields. The mosaics reach unprecedented depth across a wide area and enable studies of galaxy evolution out to the highest redshifts.",
            authors: ["Daniel K. Magee", "Pablo G. Perez-Gonzalez", "Garth D. Illingworth"],
            published: "2026-12-16"
        ),
        Paper(
            id: "2612.27156",
            url: URL(string: "https://arxiv.org/abs/2612.27156")!,
            title: "Probing Baryonic Feedback with Fast Radio Bursts: Forward Modeling",
            abstract: "By tracing the ionized gas density, fast radio burst dispersion measures provide a direct probe of baryonic feedback. We forward model the dispersion measure distribution across a suite of hydrodynamical simulations.",
            authors: ["Ralf M. Konietzka", "Daniel J. Eisenstein"],
            published: "2026-12-16"
        ),
        Paper(
            id: "2612.27219",
            url: URL(string: "https://arxiv.org/abs/2612.27219")!,
            title: "A dark matter halo in NGC 6397?",
            abstract: "Whether globular clusters formed within their own dark matter halos remains an open question.",
            authors: ["Tariq Yasin"],
            published: "2026-12-15"
        ),
    ]
}
