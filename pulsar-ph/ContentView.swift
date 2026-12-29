import SwiftUI
import Playgrounds

/// The app's root screen. Owns the feed model and the saved backend address,
/// and wires them into the feed and settings screens.
struct ContentView: View {
    /// Created once and kept alive for the life of the screen.
    @State private var feed = PaperFeedModel()
    /// Saved on-device (UserDefaults), so the address survives app restarts.
    @AppStorage("backendURL") private var backendURL = APIClient.defaultBaseURL
    @State private var showingSettings = false

    var body: some View {
        NavigationStack {
            PaperListView(feed: feed, onRefresh: refresh)
                .navigationTitle("Today")
                .toolbar {
                    ToolbarItem(placement: .topBarTrailing) {
                        Button("Settings", systemImage: "gearshape") {
                            showingSettings = true
                        }
                    }
                }
        }
        // Load on launch, and reload whenever the backend address changes.
        // Attached to the NavigationStack (not the list) so going back from a
        // paper doesn't trigger another fetch.
        .task(id: backendURL) {
            await refresh()
        }
        .sheet(isPresented: $showingSettings) {
            SettingsView(backendURL: $backendURL)
        }
        // Open links (arXiv page, PDF) in an in-app browser instead of leaving for Safari.
        .onOpenURL(prefersInApp: true)
    }

    private func refresh() async {
        await feed.refresh(from: APIClient(baseURLString: backendURL))
    }
}

#Preview {
    ContentView()
}
