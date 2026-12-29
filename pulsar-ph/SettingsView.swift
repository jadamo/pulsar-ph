//
//  SettingsView.swift
//  pulsar-ph
//

import SwiftUI

/// Lets you change which backend the app talks to, check that it's reachable,
/// and erase all paper data to start from scratch.
struct SettingsView: View {
    /// Bound to the saved address in ContentView, so edits persist across launches.
    @Binding var backendURL: String
    let feed: PaperFeedModel
    @Environment(\.dismiss) private var dismiss

    private enum ConnectionStatus {
        case untested, testing, ok, failed
    }
    @State private var status: ConnectionStatus = .untested

    @State private var showingPurgeConfirmation = false
    @State private var isPurging = false
    /// Result of the last purge (success summary or error), shown under the button.
    @State private var purgeMessage: String?

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("http://127.0.0.1:8000", text: $backendURL)
                        .keyboardType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .onChange(of: backendURL) { status = .untested }

                    Button {
                        Task { await testConnection() }
                    } label: {
                        HStack {
                            Text("Test Connection")
                            Spacer()
                            statusIndicator
                        }
                    }
                    .disabled(status == .testing)
                } header: {
                    Text("Backend Address")
                } footer: {
                    Text("Simulator: \(APIClient.defaultBaseURL)\nPhysical iPhone: the address printed by ./backend/run.sh (same Wi-Fi as your Mac).")
                }

                Section {
                    Button("Reset to Default") {
                        backendURL = APIClient.defaultBaseURL
                    }
                }

                Section {
                    Button(role: .destructive) {
                        showingPurgeConfirmation = true
                    } label: {
                        HStack {
                            Text("Delete All Paper Data")
                            Spacer()
                            if isPurging { ProgressView() }
                        }
                    }
                    .disabled(isPurging)
                } header: {
                    Text("Data")
                } footer: {
                    Text(purgeMessage ?? "Erases all papers, likes, saves, and reading history on the server so you can start from scratch.")
                }
            }
            // Destructive actions always get a second "are you sure?" step.
            .confirmationDialog("Delete all paper data?",
                                isPresented: $showingPurgeConfirmation,
                                titleVisibility: .visible) {
                Button("Delete Everything", role: .destructive) {
                    Task { await purge() }
                }
            } message: {
                Text("This erases every paper, like, save, and the reading history used to learn your preferences. A backup copy is saved on the server first.")
            }
            .navigationTitle("Settings")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { dismiss() }
                }
            }
        }
    }

    @ViewBuilder
    private var statusIndicator: some View {
        switch status {
        case .untested:
            EmptyView()
        case .testing:
            ProgressView()
        case .ok:
            Label("Connected", systemImage: "checkmark.circle.fill")
                .foregroundStyle(.green)
        case .failed:
            Label("Unreachable", systemImage: "xmark.circle.fill")
                .foregroundStyle(.red)
        }
    }

    private func testConnection() async {
        guard let client = APIClient(baseURLString: backendURL) else {
            status = .failed
            return
        }
        status = .testing
        status = await client.checkHealth() ? .ok : .failed
    }

    private func purge() async {
        isPurging = true
        defer { isPurging = false }
        do {
            let result = try await feed.purgeAllData()
            let backupName = URL(fileURLWithPath: result.backupPath).lastPathComponent
            purgeMessage = "Deleted \(result.papersDeleted) papers and \(result.interactionsDeleted) interactions. Backup saved on the server as backend/data/backups/\(backupName)."
        } catch {
            purgeMessage = "Nothing was deleted. \(error.localizedDescription)"
        }
    }
}

#Preview {
    SettingsView(backendURL: .constant(APIClient.defaultBaseURL), feed: PaperFeedModel())
}
