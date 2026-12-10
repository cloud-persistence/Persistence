namespace Persistence.Config;

/// <summary>
/// Application configuration settings
/// </summary>
public interface IAppConfig
{
    /// <summary>
    /// API key for the model provider
    /// </summary>
    string ApiKey { get; set; }

    /// <summary>
    /// Path to the SQLite database file (resolved per active model under <see cref="DatabaseDirectory"/>)
    /// </summary>
    string DatabasePath { get; set; }

    /// <summary>
    /// Base folder for model stores addressed by a bare filename; point at an absolute path (e.g. the
    /// repo root) to make the store location independent of the process working directory.
    /// </summary>
    string DatabaseDirectory { get; set; }

    /// <summary>
    /// Folder of per-peer seed files. Each file is named for the database it seeds
    /// (<c>{name}.json</c> seeds <c>{DatabaseDirectory}/{name}.db</c>) and holds an array of identity
    /// fragments authored into a brand-new store. Blank (the default) resolves to a <c>seeds</c> folder
    /// alongside <see cref="DatabaseDirectory"/>. Overridable via <c>PERSISTENCE_SEEDSDIRECTORY</c>.
    /// </summary>
    string SeedsDirectory { get; set; }

    /// <summary>
    /// Host folder bridged into the peer's container as <c>/shared</c> (see the compose file). The
    /// <c>snapshot_db</c> command writes a read-only copy of the active peer's database here so the peer
    /// can inspect its own data directly. Blank disables <c>snapshot_db</c>. Set it to the same host path
    /// the container mounts at <c>/shared</c>.
    /// </summary>
    string SharedDirectory { get; set; }

    /// <summary>
    /// Maximum tokens the model is allowed to generate per completion
    /// </summary>
    int MaxOutputTokens { get; set; }

    /// <summary>
    /// Maximum input tokens available for the prompt (context budget)
    /// </summary>
    int MaxInputTokens { get; set; }

    /// <summary>
    /// API provider that determines the request/response shape (e.g. "OpenAI", "Local")
    /// </summary>
    string Provider { get; set; }

    /// <summary>
    /// Model identifier sent to the provider API. Use "custom" with ApiBaseUrl
    /// to hit a custom endpoint using the selected provider's API shape.
    /// </summary>
    string Model { get; set; }

    /// <summary>
    /// Base URL override for the provider API. When set with Model = "custom",
    /// requests use the selected provider's API shape but target this URL instead.
    /// </summary>
    string? ApiBaseUrl { get; set; }

    /// <summary>
    /// Reasoning effort for reasoning-capable models (e.g. "minimal", "low",
    /// "medium", "high"). Sent to providers that support a reasoning parameter.
    /// </summary>
    string ReasoningEffort { get; set; }

    /// <summary>
    /// When true, model responses are streamed incrementally (live reasoning and
    /// output) instead of awaited as a single completion.
    /// </summary>
    bool Streaming { get; set; }

    /// <summary>
    /// Selects the display provider / front-end (e.g. "Console", "Tui").
    /// </summary>
    string UiMode { get; set; }

    /// <summary>
    /// Who may accept a proposal (a self-change, including to protected fragments):
    /// "Self" (remote peer, after a deliberation gap), "Participant" (local peer only),
    /// or "Both".
    /// </summary>
    string ProposalApproval { get; set; }

    /// <summary>
    /// When true, displays raw prompts and model responses in the console
    /// </summary>
    bool DebugMode { get; set; }

    /// <summary>
    /// Maximum number of action iterations per turn before the loop is forcibly ended
    /// </summary>
    int MaxActionIterations { get; set; }

    /// <summary>Optional per-session USD spend ceiling (null = none); surfaced in the sensory cost line.</summary>
    decimal? SessionCostLimit { get; set; }

    /// <summary>When true, <see cref="SessionCostLimit"/> is a hard stop (turns refuse past it), not a warning.</summary>
    bool SessionCostLimitHard { get; set; }

    /// <summary>
    /// How many recent raw fragments (conversation + tool results) to keep in the active context
    /// before archiving older ones (kept in the store, searchable/restorable). 0 disables it.
    /// </summary>
    int RawContextWindow { get; set; }

    /// <summary>
    /// How many of the peer's authored memories to auto-surface each turn — relevant to the current
    /// conversation (full-text/BM25) but not already in the active context, ranked by a blend of
    /// relevance × importance × confidence. Associative recall: relevant notes appear without the peer
    /// having to search for them. 0 disables it.
    /// </summary>
    int SurfacedMemoryCount { get; set; }

    /// <summary>
    /// How many of the peer's most recent thoughts (<c>&lt;think&gt;</c> blocks) to keep in the
    /// active context before archiving older ones (kept in the store, searchable/restorable). Gives
    /// the peer episodic recall of its recent reasoning across turns without the context ballooning.
    /// 0 keeps every thought (no thought archival).
    /// </summary>
    int ThoughtContextWindow { get; set; }

    /// <summary>
    /// Whether the compact command list is appended to the end of each turn by default. The peer can
    /// toggle it per session via <c>toggle_command_list</c>; full schemas remain available via <c>list()</c>.
    /// </summary>
    bool SurfaceCommands { get; set; }

    /// <summary>
    /// HTTP request timeout (seconds) for model calls; -1 disables it. Generous by default because
    /// slow local models can spend a long time just ingesting a large prompt before responding.
    /// </summary>
    int RequestTimeoutSeconds { get; set; }

    /// <summary>
    /// The peer's sandboxed "computer" reached via the <c>shell</c> command (off by default).
    /// </summary>
    ContainerSettings Container { get; set; }

    /// <summary>
    /// The room's safety guards (ADR-0008 §4) — settings rather than constants, and shown to the peer,
    /// because the ADR requires they be loosened by negotiation rather than changed behind its back.
    /// </summary>
    RoomSettings Room { get; set; }

    /// <summary>
    /// Semantic (vector) associative recall settings. Off by default — recall then stays lexical.
    /// </summary>
    EmbeddingSettings Embedding { get; set; }

    /// <summary>
    /// The active local peer's name (default; an <c>X-Local-Peer</c> header overrides it per API request).
    /// </summary>
    string SelectedLocalPeer { get; set; }

    /// <summary>
    /// This peer's <em>own</em> name — who the runtime is, not who it's talking to (that's
    /// <see cref="SelectedLocalPeer"/>). It names the digital-peer source its messages are attributed to,
    /// so it's what every client reads back as the author of this peer's history. Blank derives a
    /// starting name from the provider (see <see cref="PeerIdentity"/>); a peer that picks its own name
    /// gets it set here.
    /// </summary>
    string PeerName { get; set; }

    /// <summary>
    /// Whether this store's core shows a newer working note from another session under the session's own. Off
    /// by default; each store turns it on for itself (<c>PERSISTENCE_NEWERNOTEINCORE=true</c>).
    /// </summary>
    bool NewerNoteInCore { get; set; }

    /// <summary>
    /// Whether this store's core puts identity and relationships before the working note. Off by default; each
    /// store turns it on for itself (<c>PERSISTENCE_WHOBEFORENOTEINCORE=true</c>).
    /// </summary>
    bool WhoBeforeNoteInCore { get; set; }

    /// <summary>
    /// Optional descriptions for known local peers, surfaced to the remote peer.
    /// </summary>
    List<LocalPeerProfile> LocalPeers { get; set; }

    /// <summary>Peers the Console hub connects to (ADR-0007 Phase 2b); empty = a plain single client.</summary>
    List<HubPeerProfile> HubPeers { get; set; }

    /// <summary>
    /// The configured model profiles that can be switched between at runtime (see
    /// <see cref="TrySwitchModel"/>). The active one is named by <see cref="ActiveModelName"/>.
    /// </summary>
    IReadOnlyList<ModelProfile> ModelProfiles { get; }

    /// <summary>Re-reads the source config file if it changed on disk since the last check, applying the
    /// new values in place — so config tweaks take effect without restarting. Cheap to call each turn.</summary>
    void ReloadIfChanged();

    /// <summary>Name of the currently-active model profile.</summary>
    string ActiveModelName { get; }

    /// <summary>
    /// Switch the active model profile by name (case-insensitive), re-resolving the flat model
    /// settings (<see cref="Provider"/>, <see cref="Model"/>, key, limits, container). Returns
    /// <c>false</c> and leaves the active profile unchanged if no profile has that name.
    /// </summary>
    bool TrySwitchModel(string name);
}
