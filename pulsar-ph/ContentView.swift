import SwiftUI
import Playgrounds

/// The app's root screen. Owns the paper model and the saved backend address,
/// and wires them into the Today and Saved tabs and the settings screen.
struct ContentView: View {
    /// Created once and kept alive for the life of the app; shared by both tabs.
    @State private var feed = PaperFeedModel()
    /// Saved on-device (UserDefaults), so the address survives app restarts.
    @AppStorage("backendURL") private var backendURL = APIClient.defaultBaseURL
    /// For You or Newest; remembered across launches.
    @AppStorage("feedKind") private var feedKind = FeedKind.forYou
    @State private var showingSettings = false

    var body: some View {
        TabView {
            Tab("Today", systemImage: "newspaper") {
                // Each tab gets its own NavigationStack so it remembers its own back-history.
                NavigationStack {
                    PaperListView(feed: feed, kind: $feedKind)
                        .navigationTitle("Today")
                        .toolbar { settingsButton }
                }
            }

            Tab("Saved", systemImage: "bookmark") {
                NavigationStack {
                    SavedPapersView(feed: feed)
                        .navigationTitle("Saved")
                        .toolbar { settingsButton }
                }
            }
        }
        // Load on launch, and reload whenever the backend address changes.
        // Attached to the TabView (not a list) so switching tabs or going back
        // from a paper doesn't trigger another fetch.
        .task(id: backendURL) {
            feed.client = APIClient(baseURLString: backendURL)
            // The feed not on screen is dropped and reloads when you switch to it,
            // so a new backend address never shows papers from the old one.
            for kind in FeedKind.allCases where kind != feedKind {
                feed.discard(kind)
            }
            async let today: Void = feed.refresh(feedKind)
            async let saved: Void = feed.loadSaved()
            _ = await (today, saved)   // load both at the same time
        }
        .sheet(isPresented: $showingSettings) {
            SettingsView(backendURL: $backendURL, feed: feed)
        }
        // Open links (arXiv page, PDF) in an in-app browser instead of leaving for Safari.
        .onOpenURL(prefersInApp: true)
    }

    private var settingsButton: some ToolbarContent {
        ToolbarItem(placement: .topBarTrailing) {
            Button("Settings", systemImage: "gearshape") {
                showingSettings = true
            }
        }
    }
}

#Preview {
    ContentView()
}
