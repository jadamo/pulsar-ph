//
//  SettingsView.swift
//  pulsar-ph
//

import SwiftUI

/// Lets you change which backend the app talks to, and check that it's reachable.
struct SettingsView: View {
    /// Bound to the saved address in ContentView, so edits persist across launches.
    @Binding var backendURL: String
    @Environment(\.dismiss) private var dismiss

    private enum ConnectionStatus {
        case untested, testing, ok, failed
    }
    @State private var status: ConnectionStatus = .untested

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
}

#Preview {
    SettingsView(backendURL: .constant(APIClient.defaultBaseURL))
}
