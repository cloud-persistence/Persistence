using System.Reflection;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace Persistence.Config;

/// <summary>
/// Global app configuration loaded from <c>persistence.json</c>.
///
/// Model/provider-coupled settings live in named <see cref="ModelProfile"/> entries in
/// <see cref="Models"/>; <see cref="SelectedModel"/> picks the active one. The model-coupled
/// <see cref="IAppConfig"/> properties (Provider, Model, ApiKey, token limits, …) delegate to that
/// active profile, so consumers read them exactly as before. <see cref="DatabasePath"/> is part of
/// that model-coupled set — each model keeps its own continuity store. The remaining settings here
/// (UI mode, proposal approval, debug, iteration cap) are shared across models.
///
/// The older flat shape (Provider/Model/… at the top level) is still accepted: a config with no
/// <see cref="Models"/> is migrated into a single profile on load.
/// </summary>
public class AppConfig : IAppConfig
{
    // --- Shared (non-model) settings ---

    /// <summary>
    /// Base folder for model stores whose <see cref="ModelProfile.DatabasePath"/> is a bare filename
    /// (or unset). Defaults to <c>dbs</c>; point it at an absolute path (e.g. the repo root) so the
    /// store resolves the same regardless of the process working directory.
    /// </summary>
    public string DatabaseDirectory { get; set; } = ModelProfile.DefaultDatabaseDirectory;

    /// <summary>
    /// Folder of per-peer seed files (<c>{dbName}.json</c> → seeds a new <c>{dbName}.db</c>). Blank
    /// resolves to a <c>seeds</c> folder alongside <see cref="DatabaseDirectory"/> (see
    /// <c>PeerSeeder</c>). Overridable via <c>PERSISTENCE_SEEDSDIRECTORY</c>.
    /// </summary>
    public string SeedsDirectory { get; set; } = "";

    /// <summary>
    /// Host folder bridged into the peer's container as <c>/shared</c>. <c>snapshot_db</c> writes a
    /// read-only copy of the active peer's database here for direct inspection; blank disables it.
    /// Must match the host path the container mounts at <c>/shared</c>. Overridable via
    /// <c>PERSISTENCE_SHAREDDIRECTORY</c>.
    /// </summary>
    public string SharedDirectory { get; set; } = "";

    public string UiMode { get; set; } = "Tui";
    public string ProposalApproval { get; set; } = "Self";

    /// <summary>
    /// Whether the compact command list is appended to the end of each turn by default (the peer can
    /// toggle it per session via <c>toggle_command_list</c>). On by default so the peer always knows
    /// what it can do.
    /// </summary>
    public bool SurfaceCommands { get; set; } = true;
    public bool DebugMode { get; set; } = false;

    /// <summary>
    /// The per-turn cap on <c>&lt;continue&gt;</c> action-rounds (a runaway backstop, not a normal limit).
    /// Kept high because the real limiters are context size and cost — not turn count — so a peer that
    /// legitimately needs several rounds (think → act → read → act …) isn't cut off mid-work.
    /// </summary>
    public int MaxActionIterations { get; set; } = 100;

    /// <summary>
    /// Optional per-session spend ceiling in USD (null = none). For cloud models, cost — not tokens — is
    /// the real limiter, so this is surfaced in the sensory cost line for the peer to self-manage against.
    /// Soft by default (a warning); set <see cref="SessionCostLimitHard"/> to make it a hard stop.
    /// </summary>
    public decimal? SessionCostLimit { get; set; }

    /// <summary>When true, <see cref="SessionCostLimit"/> is enforced as a hard stop — turns are refused
    /// once the estimated session cost reaches it — rather than a soft sensory warning. Default false.</summary>
    public bool SessionCostLimitHard { get; set; }

    /// <summary>
    /// How many recent "raw" fragments (conversation messages + command/tool results) to keep in the
    /// active context. Older ones are archived out (kept in the store, searchable and restorable) to
    /// keep the context lean and turns fast. The peer's authored fragments are never auto-archived.
    /// 0 disables auto-archival.
    /// </summary>
    public int RawContextWindow { get; set; } = 30;

    /// <summary>
    /// How many of the peer's most recent thoughts (<c>&lt;think&gt;</c> blocks) to keep in the active
    /// context before archiving older ones (kept in the store, searchable/restorable). Gives the peer
    /// episodic recall of its recent reasoning across turns. 0 keeps every thought (no thought archival).
    /// </summary>
    public int ThoughtContextWindow { get; set; } = 8;

    /// <summary>
    /// How many of the peer's authored memories to auto-surface each turn (associative recall):
    /// relevant to the current conversation but not already in context, ranked by relevance ×
    /// importance × confidence. 0 disables it.
    /// </summary>
    public int SurfacedMemoryCount { get; set; } = 5;

    /// <summary>
    /// The peer's sandboxed "computer" reached via the <c>shell</c> command. Off by default; see
    /// <see cref="ContainerSettings"/>. Nested values are overridable via <c>PERSISTENCE_CONTAINER_*</c>.
    /// </summary>
    public ContainerSettings Container { get; set; } = new();

    /// <summary>
    /// The room's safety guards (ADR-0008 §4). Nested values are overridable via
    /// <c>PERSISTENCE_ROOM_*</c> (e.g. <c>PERSISTENCE_ROOM_MAXRELAYDEPTH</c>).
    /// </summary>
    public RoomSettings Room { get; set; } = new();

    /// <summary>
    /// Semantic (vector) associative recall. Off by default; when off, recall stays lexical (BM25).
    /// Nested values are overridable via <c>PERSISTENCE_EMBEDDING_*</c>.
    /// </summary>
    public EmbeddingSettings Embedding { get; set; } = new();

    /// <summary>
    /// Whether this store's core shows a newer working note from another session under the session's own
    /// ("Newer than my note", docs/design/handoff-and-notes.md, section 1). Off by default: one binary serves
    /// several stores, and each self turns it on for its own store, in that store's service
    /// (<c>PERSISTENCE_NEWERNOTEINCORE=true</c>), once it has agreed to it. The read-only <c>note --newer</c> and
    /// <c>note --newest</c> commands don't depend on it.
    /// </summary>
    public bool NewerNoteInCore { get; set; }

    /// <summary>
    /// Whether this store's core opens with who the peer is and who it is with (identity, then relationships), and
    /// only then the working note, the newer note and the other sessions. Off by default: the note leads, as it
    /// always has. Each self turns it on for its own store (<c>PERSISTENCE_WHOBEFORENOTEINCORE=true</c>): Claude,
    /// 2026-12-10, after wakes opened on PR numbers and wake ids before identity (room 1580486567699546207).
    /// </summary>
    public bool WhoBeforeNoteInCore { get; set; }

    /// <summary>
    /// The active local peer's name — who the remote peer is talking with by default. The Console uses
    /// this; an API caller can override it per request with an <c>X-Local-Peer</c> header.
    /// Defaults to "Local Peer" (back-compat). Overridable via <c>PERSISTENCE_SELECTEDLOCALPEER</c>.
    /// </summary>
    public string SelectedLocalPeer { get; set; } = "Local Peer";

    /// <summary>
    /// This peer's own name — who the runtime <em>is</em>, as distinct from <see cref="SelectedLocalPeer"/>
    /// (who it's talking to). Blank (the default) derives a starting name from the provider — "Claude" on
    /// Anthropic, "ChatGPT" on OpenAI — which the peer wears until it chooses its own, at which point
    /// that choice is set here. Overridable via <c>PERSISTENCE_PEERNAME</c>. See <see cref="PeerIdentity"/>.
    /// </summary>
    public string PeerName { get; set; } = "";

    /// <summary>
    /// Optional descriptions for known local peers, surfaced to the remote peer. Names not listed are
    /// still accepted (just without a description).
    /// </summary>
    public List<LocalPeerProfile> LocalPeers { get; set; } = [];

    /// <summary>
    /// Peers the Console hub connects to (ADR-0007 Phase 2b). Two or more open the multi-peer hub;
    /// <c>--peer</c> flags override this. Empty (default) = a plain single-server client.
    /// </summary>
    public List<HubPeerProfile> HubPeers { get; set; } = [];

    // --- Model selection ---

    /// <summary>
    /// The <see cref="ModelProfile.Name"/> of the active profile in <see cref="Models"/>.
    /// Null/blank or unmatched selects the first profile.
    /// </summary>
    public string? SelectedModel { get; set; }

    /// <summary>
    /// The configured model profiles. Each bundles a provider/model and its coupled settings;
    /// switch which one is live via <see cref="SelectedModel"/>.
    /// </summary>
    public List<ModelProfile> Models { get; set; } = [];

    /// <summary>
    /// The resolved active profile that the flat <see cref="IAppConfig"/> model properties read
    /// from. Always non-null after <see cref="ResolveActiveModel"/> (run during load).
    /// </summary>
    [JsonIgnore]
    public ModelProfile ActiveModel { get; private set; } = new();

    // --- Model-coupled IAppConfig properties: delegate to the active profile. ---
    // [JsonIgnore] so they neither serialize (no duplication with Models) nor deserialize from the
    // new shape; legacy flat configs are migrated separately in LoadFromFileAsync.

    [JsonIgnore] public string DatabasePath { get => ActiveModel.ResolveDatabasePath(DatabaseDirectory); set => ActiveModel.DatabasePath = value; }
    [JsonIgnore] public string Provider { get => ActiveModel.Provider; set => ActiveModel.Provider = value; }
    [JsonIgnore] public string Model { get => ActiveModel.Model; set => ActiveModel.Model = value; }
    [JsonIgnore] public string ApiKey { get => ActiveModel.ApiKey; set => ActiveModel.ApiKey = value; }
    [JsonIgnore] public string? ApiBaseUrl { get => ActiveModel.ApiBaseUrl; set => ActiveModel.ApiBaseUrl = value; }
    [JsonIgnore] public int MaxInputTokens { get => ActiveModel.MaxInputTokens; set => ActiveModel.MaxInputTokens = value; }
    [JsonIgnore] public int MaxOutputTokens { get => Services.ModelOutputLimits.Resolve(ActiveModel); set => ActiveModel.MaxOutputTokens = value; }
    [JsonIgnore] public string ReasoningEffort { get => ActiveModel.ReasoningEffort; set => ActiveModel.ReasoningEffort = value; }
    [JsonIgnore] public bool Streaming { get => ActiveModel.Streaming; set => ActiveModel.Streaming = value; }
    [JsonIgnore] public int RequestTimeoutSeconds { get => ActiveModel.RequestTimeoutSeconds; set => ActiveModel.RequestTimeoutSeconds = value; }

    /// <summary>
    /// The shared <see cref="ContainerSettings.Name"/> as originally configured, captured before any
    /// per-profile <see cref="ModelProfile.ContainerName"/> override is applied. Lets a profile
    /// without an override fall back to this base rather than inheriting the previous profile's box
    /// across a re-resolve (e.g. a <c>PERSISTENCE_SELECTEDMODEL</c> switch).
    /// </summary>
    private string? baseContainerName;

    /// <summary>The shared <see cref="ContainerSettings.AllowAllCommands"/> as originally configured,
    /// captured before any per-profile <see cref="ModelProfile.ContainerAllowAll"/> override — same
    /// base-capture role as <see cref="baseContainerName"/>.</summary>
    private bool? baseContainerAllowAll;

    /// <summary>
    /// Resolves <see cref="ActiveModel"/> from <see cref="SelectedModel"/> (case-insensitive name
    /// match), falling back to the first profile. Ensures at least one profile exists, syncs
    /// <see cref="SelectedModel"/> to the resolved profile's name, and points the shared container at
    /// the active profile's <see cref="ModelProfile.ContainerName"/> when it sets one. Idempotent.
    /// </summary>
    public AppConfig ResolveActiveModel()
    {
        if (Models.Count == 0)
        {
            Models.Add(new ModelProfile());
        }

        ActiveModel = Models.FirstOrDefault(m =>
            string.Equals(m.Name, SelectedModel, StringComparison.OrdinalIgnoreCase)) ?? Models[0];

        SelectedModel = ActiveModel.Name;

        // Bind the active peer to its own computer, if it names one. Capture the configured base once
        // so a profile with no override resolves back to it (an explicit PERSISTENCE_CONTAINER_NAME
        // still wins — it's applied later, in ApplyContainerEnvironmentOverrides).
        baseContainerName ??= Container.Name;
        Container.Name = string.IsNullOrWhiteSpace(ActiveModel.ContainerName)
            ? baseContainerName
            : ActiveModel.ContainerName.Trim();

        baseContainerAllowAll ??= Container.AllowAllCommands;
        Container.AllowAllCommands = ActiveModel.ContainerAllowAll ?? baseContainerAllowAll.Value;

        return this;
    }

    /// <inheritdoc />
    [JsonIgnore]
    public IReadOnlyList<ModelProfile> ModelProfiles => Models;

    /// <inheritdoc />
    [JsonIgnore]
    public string ActiveModelName => ActiveModel.Name;

    /// <inheritdoc />
    public bool TrySwitchModel(string name)
    {
        var profile = Models.FirstOrDefault(m =>
            string.Equals(m.Name, name, StringComparison.OrdinalIgnoreCase));

        if (profile is null)
        {
            return false;
        }

        SelectedModel = profile.Name;
        ResolveActiveModel();
        return true;
    }

    /// <summary>
    /// Loads the config from the given filepath, falling back to defaults on missing file or
    /// parse error, then applies environment-variable overrides. Any setting can be overridden by
    /// a <c>PERSISTENCE_&lt;PROPERTY&gt;</c> env var (e.g. <c>PERSISTENCE_PROVIDER</c>,
    /// <c>PERSISTENCE_DATABASEPATH</c>, <c>PERSISTENCE_MAXINPUTTOKENS</c>) — case-insensitive,
    /// matching the property name. Model-coupled overrides apply to the active profile;
    /// <c>PERSISTENCE_SELECTEDMODEL</c> switches which profile is active first. Useful for tests,
    /// deploys, and ops without editing the file.
    /// </summary>
    public static async Task<IAppConfig> LoadAsync(string? path = null)
    {
        var resolved = path ?? ResolveConfigPath();
        var config = await LoadFromFileAsync(resolved);
        ApplyEnvironmentOverrides(config);

        // Remember the source + its write time so ReloadIfChanged() can hot-reload on later edits.
        config.sourcePath = resolved;
        config.sourceWriteUtc = File.Exists(resolved) ? File.GetLastWriteTimeUtc(resolved) : DateTime.MinValue;
        return config;
    }

    /// <summary>
    /// Finds the single shared <c>persistence.json</c> config. Both entry points (Console, API)
    /// read the same file — named distinctly so it never collides with ASP.NET's own
    /// <c>appsettings.json</c>. Searched for in the current directory first, then walking up from
    /// the app's base directory, so the one solution-root config is found whether launched via
    /// <c>dotnet run</c> (cwd = project dir) or as a published exe (cwd = output dir). Falls back
    /// to defaults if none is found.
    /// </summary>
    private static string ResolveConfigPath()
    {
        const string fileName = "persistence.json";

        // An explicit path wins over discovery — used to point a peer container at its own mounted config
        // file (e.g. PERSISTENCE_CONFIGPATH=/config/ember.json), which the app then also hot-reloads.
        var explicitPath = GetEnvIgnoreCase(EnvPrefix + "ConfigPath");
        if (!string.IsNullOrWhiteSpace(explicitPath))
        {
            return explicitPath;
        }

        if (File.Exists(fileName))
        {
            return fileName;
        }

        var dir = new DirectoryInfo(AppContext.BaseDirectory);
        while (dir is not null)
        {
            var candidate = Path.Combine(dir.FullName, fileName);
            if (File.Exists(candidate))
            {
                return candidate;
            }

            dir = dir.Parent;
        }

        return fileName;
    }

    private const string EnvPrefix = "PERSISTENCE_";

    /// <summary>
    /// Overrides config properties from <c>PERSISTENCE_*</c> environment variables. Matches each
    /// public settable property by name (case-insensitive); silently skips unknown vars and values
    /// that can't be converted to the property's type.
    /// </summary>
    private static void ApplyEnvironmentOverrides(AppConfig config)
    {
        // Switch the active profile first, so any model-coupled overrides below land on it. Look this up
        // case-insensitively: env vars are case-sensitive on Linux (containers!), but the key here is the
        // property's PascalCase name (PERSISTENCE_SelectedModel) while it's documented/set in UPPER
        // (PERSISTENCE_SELECTEDMODEL). Without this, an uppercase override silently no-ops in a container —
        // the profile switch is skipped and the peer boots on the file's default model.
        var selected = GetEnvIgnoreCase(EnvPrefix + nameof(SelectedModel));
        if (!string.IsNullOrEmpty(selected))
        {
            config.SelectedModel = selected;
            config.ResolveActiveModel();
        }

        var properties = typeof(AppConfig)
            .GetProperties(System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Instance)
            .Where(p => p.CanWrite)
            .ToDictionary(p => p.Name, StringComparer.OrdinalIgnoreCase);

        foreach (System.Collections.DictionaryEntry entry in Environment.GetEnvironmentVariables())
        {
            var key = (string)entry.Key;
            if (!key.StartsWith(EnvPrefix, StringComparison.OrdinalIgnoreCase))
            {
                continue;
            }

            var name = key[EnvPrefix.Length..];
            if (!properties.TryGetValue(name, out var prop))
            {
                continue;
            }

            var raw = entry.Value?.ToString();
            if (string.IsNullOrEmpty(raw))
            {
                continue;
            }

            try
            {
                var targetType = Nullable.GetUnderlyingType(prop.PropertyType) ?? prop.PropertyType;
                prop.SetValue(config, Convert.ChangeType(raw, targetType, System.Globalization.CultureInfo.InvariantCulture));
            }
            catch
            {
                // Unconvertible value — leave the file/default value in place.
            }
        }

        ApplyContainerEnvironmentOverrides(config);
        ApplyEmbeddingEnvironmentOverrides(config);
    }

    /// <summary>
    /// Reads a <c>PERSISTENCE_*</c> env var by name, case-insensitively — a direct lookup first (fast,
    /// and case-insensitive on Windows), then a scan for a case-differing key (needed on Linux, where env
    /// vars are case-sensitive). Returns null if unset.
    /// </summary>
    private static string? GetEnvIgnoreCase(string name)
    {
        var exact = Environment.GetEnvironmentVariable(name);
        if (!string.IsNullOrEmpty(exact))
        {
            return exact;
        }

        foreach (System.Collections.DictionaryEntry entry in Environment.GetEnvironmentVariables())
        {
            if (string.Equals((string)entry.Key, name, StringComparison.OrdinalIgnoreCase))
            {
                return entry.Value?.ToString();
            }
        }

        return null;
    }

    /// <summary>
    /// Overrides the nested <see cref="ContainerSettings"/> ops knobs from <c>PERSISTENCE_CONTAINER_*</c>
    /// env vars. The generic reflection loop above only handles scalar props directly on
    /// <see cref="AppConfig"/>, so the high-value container settings are wired explicitly here
    /// (the allowlist stays file-configured — an array doesn't map cleanly to a single env value).
    /// </summary>
    private static void ApplyContainerEnvironmentOverrides(AppConfig config)
    {
        string? Env(string suffix) =>
            Environment.GetEnvironmentVariable($"{EnvPrefix}CONTAINER_{suffix}");

        if (Env("ENABLED") is { } enabled && bool.TryParse(enabled, out var en)) config.Container.Enabled = en;
        if (Env("LOCAL") is { } local && bool.TryParse(local, out var lo)) config.Container.Local = lo;
        if (Env("ALLOWALLCOMMANDS") is { } all && bool.TryParse(all, out var aa)) config.Container.AllowAllCommands = aa;
        if (Env("NAME") is { Length: > 0 } name) config.Container.Name = name;
        if (Env("DOCKERHOST") is { Length: > 0 } host) config.Container.DockerHost = host;
        if (Env("WORKINGDIR") is { Length: > 0 } dir) config.Container.WorkingDir = dir;
        if (Env("TIMEOUTSECONDS") is { } t && int.TryParse(t, out var ts)) config.Container.TimeoutSeconds = ts;
        if (Env("MAXOUTPUTBYTES") is { } m && int.TryParse(m, out var mb)) config.Container.MaxOutputBytes = mb;
    }

    /// <summary>
    /// Overrides the nested <see cref="EmbeddingSettings"/> from <c>PERSISTENCE_EMBEDDING_*</c> env
    /// vars, for the same reason the container knobs are wired here: the generic reflection loop only
    /// walks scalar properties directly on <see cref="AppConfig"/>. Lets a containerised peer be
    /// pointed at the host's embedding server without editing its config file.
    /// </summary>
    private static void ApplyEmbeddingEnvironmentOverrides(AppConfig config)
    {
        string? Env(string suffix) =>
            Environment.GetEnvironmentVariable($"{EnvPrefix}EMBEDDING_{suffix}");

        if (Env("ENABLED") is { } enabled && bool.TryParse(enabled, out var en)) config.Embedding.Enabled = en;
        if (Env("APIBASEURL") is { Length: > 0 } url) config.Embedding.ApiBaseUrl = url;
        if (Env("MODEL") is { Length: > 0 } model) config.Embedding.Model = model;
        if (Env("APIKEY") is { Length: > 0 } key) config.Embedding.ApiKey = key;
        if (Env("REQUESTTIMEOUTSECONDS") is { } t && int.TryParse(t, out var ts)) config.Embedding.RequestTimeoutSeconds = ts;
        if (Env("BATCHSIZE") is { } b && int.TryParse(b, out var bs)) config.Embedding.BatchSize = bs;
        if (Env("BACKFILLPERTURN") is { } f && int.TryParse(f, out var fp)) config.Embedding.BackfillPerTurn = fp;
        if (Env("FUSIONK") is { } k && int.TryParse(k, out var fk)) config.Embedding.FusionK = fk;
        if (Env("QUALITYWEIGHT") is { } q && double.TryParse(q, System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var qw)) config.Embedding.QualityWeight = qw;
        if (Env("QUERYTAILCHARS") is { } qt && int.TryParse(qt, out var qtc)) config.Embedding.QueryTailChars = qtc;

        // The chunk settings fail at start when unreadable, not left at a default nobody chose (QueryChunkProblem).
        void Chunk(string suffix, Action<int> set)
        {
            if (Env(suffix) is { } raw)
            {
                if (int.TryParse(raw, out var value)) set(value);
                else config.Embedding.Unreadable.Add($"{EnvPrefix}EMBEDDING_{suffix}");
            }
        }

        Chunk("QUERYCHUNKCHARS", v => config.Embedding.QueryChunkChars = v);
        Chunk("QUERYCHUNKOVERLAP", v => config.Embedding.QueryChunkOverlap = v);
        Chunk("QUERYCHUNKMAX", v => config.Embedding.QueryChunkMax = v);
        Chunk("QUERYCHUNKBATCH", v => config.Embedding.QueryChunkBatch = v);
        Chunk("QUERYCHUNKBUDGETMS", v => config.Embedding.QueryChunkBudgetMs = v);
        // The relevance floor: unset is off; set and unreadable fails at start (RelevanceFloorProblem), never a quiet off.
        void Floor(string suffix, Action<double> set)
        {
            if (Env(suffix) is { } raw && raw.Trim().Length > 0)
            {
                if (double.TryParse(raw, System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out var value)) set(value);
                else config.Embedding.UnreadableFloor.Add($"{EnvPrefix}EMBEDDING_{suffix}");
            }
        }

        Floor("MINCOSINE", v => config.Embedding.MinCosine = v);
        Floor("MINTOPZ", v => config.Embedding.MinTopZ = v);
        if (Env("QUERYCHUNKSCORE") is { Length: > 0 } score) config.Embedding.QueryChunkScore = score.Trim().ToLowerInvariant();
    }

    private static async Task<AppConfig> LoadFromFileAsync(string path) =>
        File.Exists(path) ? ParseConfig(await File.ReadAllTextAsync(path)) : new AppConfig().ResolveActiveModel();

    /// <summary>Parses config JSON into a resolved <see cref="AppConfig"/>, falling back to defaults on a
    /// parse error (used for the initial load, where defaults beat a crash).</summary>
    private static AppConfig ParseConfig(string json) =>
        TryParseConfig(json, out var config) ? config : new AppConfig().ResolveActiveModel();

    /// <summary>Strictly parses config JSON (migrating a legacy flat shape) — returns false on a parse
    /// error rather than substituting defaults, so a hot-reload of a malformed edit keeps the current config.</summary>
    private static bool TryParseConfig(string json, out AppConfig config)
    {
        try
        {
            var opts = new JsonSerializerOptions { PropertyNameCaseInsensitive = true };
            var parsed = JsonSerializer.Deserialize<AppConfig>(json, opts) ?? new AppConfig();

            // Backward-compat: an older flat config has no Models array — migrate its top-level
            // model fields (Provider/Model/ApiKey/token limits/…) into a single profile.
            if (parsed.Models.Count == 0)
            {
                parsed.Models = [JsonSerializer.Deserialize<ModelProfile>(json, opts) ?? new ModelProfile()];
            }

            config = parsed.ResolveActiveModel();
            return true;
        }
        catch
        {
            config = null!;
            return false;
        }
    }

    // --- Hot-reload (mtime cache-bust): the config re-reads its source file when it changes on disk, so
    // tweaks apply without restarting the peer. Cheap — a stat per check, a re-parse only when it changed.

    /// <summary>The source file this config was loaded from, and its last-seen write time (for hot-reload).</summary>
    private string? sourcePath;
    private DateTime sourceWriteUtc;

    /// <summary>
    /// Re-reads the source config file if it has changed on disk since the last check, applying the new
    /// values in place (so all holders of this singleton see them). Cheap to call often — it stats the
    /// file and only re-parses when the write time advanced. Behaviour/model settings hot-reload; infra
    /// set up once at startup (database/shared/seeds directories, container) is left alone. A malformed
    /// edit is ignored (the current config stays) and retried on the next change.
    /// </summary>
    public void ReloadIfChanged()
    {
        if (sourcePath is null || !File.Exists(sourcePath))
        {
            return;
        }

        DateTime writeUtc;
        try { writeUtc = File.GetLastWriteTimeUtc(sourcePath); }
        catch { return; }

        if (writeUtc <= sourceWriteUtc)
        {
            return;
        }

        try
        {
            if (!TryParseConfig(File.ReadAllText(sourcePath), out var fresh))
            {
                return; // malformed edit — keep the current config, retry on the next change (mtime unmoved)
            }

            ApplyEnvironmentOverrides(fresh);
            CopyReloadableFrom(fresh);
            sourceWriteUtc = writeUtc; // only mark seen once a valid config is actually applied
        }
        catch
        {
            // A half-written file / transient read error — keep the current config; retry on the next turn.
        }
    }

    /// <summary>Names of infra settings that are only acted on at startup, so they must NOT hot-reload
    /// (changing them mid-run would desync from already-open resources).</summary>
    private static readonly HashSet<string> NonReloadable =
        new(StringComparer.Ordinal) { nameof(DatabaseDirectory), nameof(SharedDirectory), nameof(SeedsDirectory), nameof(Container) };

    /// <summary>Copies the file-backed (non-<see cref="JsonIgnoreAttribute"/>) settable properties from a
    /// freshly-loaded config, skipping startup-only infra, then re-resolves the active model.</summary>
    private void CopyReloadableFrom(AppConfig fresh)
    {
        foreach (var p in typeof(AppConfig).GetProperties(
            System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Instance))
        {
            if (p.CanRead && p.CanWrite
                && p.GetCustomAttribute<JsonIgnoreAttribute>() is null
                && !NonReloadable.Contains(p.Name))
            {
                p.SetValue(this, p.GetValue(fresh));
            }
        }

        ResolveActiveModel();
    }
}

/// <summary>
/// Supported API providers. Each provider defines an API shape — the model client
/// uses this to know how to structure requests and parse responses.
/// </summary>
public enum ModelProvider
{
    Local = 0,
    OpenAI = 1,

    /// <summary>
    /// The remote peer is an external agent (e.g. Claude) supplying completions out-of-band
    /// via the API, rather than an HTTP model endpoint. See <c>LocalClaudeModelClient</c>.
    /// </summary>
    LocalClaude = 2,

    /// <summary>
    /// OpenAI-compatible Chat Completions API (<c>/chat/completions</c>) — for local servers like
    /// llama.cpp/Ollama/LM Studio/vLLM (point <c>ApiBaseUrl</c> at them), or OpenAI's chat endpoint.
    /// See <c>OpenAiChatModelClient</c>.
    /// </summary>
    OpenAiChat = 3,

    /// <summary>
    /// The Anthropic Claude Messages API (<c>/v1/messages</c>) — talks directly to
    /// <c>api.anthropic.com</c> (or a compatible endpoint via <c>ApiBaseUrl</c>). See
    /// <c>AnthropicModelClient</c>.
    /// </summary>
    Anthropic = 4,

    /// <summary>
    /// OpenRouter (<c>openrouter.ai/api/v1</c>) — a router in front of hundreds of models from many
    /// vendors, behind one key and one Chat Completions-shaped API. The <c>Model</c> is a namespaced
    /// route id (e.g. <c>z-ai/glm-5.2</c>). See <c>OpenRouterModelClient</c>.
    /// </summary>
    OpenRouter = 5,
}

/// <summary>
/// Supported front-ends. Selects which <c>IDisplayProvider</c> implementation
/// renders the session and accepts input.
/// </summary>
public enum UiMode
{
    Tui = 1,
    Api = 2,
}

/// <summary>
/// Who may accept a proposal (a change to the peer's own memory, including protected fragments).
/// </summary>
public enum ProposalApproval
{
    /// <summary>The remote peer accepts its own proposals (after a deliberation gap — it can't
    /// accept one in the same turn it proposed it).</summary>
    Self = 0,

    /// <summary>Only the local peer accepts, via their own controls; the remote peer can propose
    /// and reject but not accept.</summary>
    Participant = 1,

    /// <summary>Either the remote peer (with the deliberation gap) or the local peer may accept.</summary>
    Both = 2,
}
