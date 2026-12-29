using System.Collections.ObjectModel;
using System.ComponentModel;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using VozAta.Client;
using VozAta.Desktop.Services;

namespace VozAta.Desktop.ViewModels;

/// <summary>
/// The main window: engine connection and events, notifications, crash recovery, tray, interface
/// language and window size. The pages (recorder, history, settings) own everything else.
/// </summary>
public sealed partial class MainViewModel : ObservableObject, IDisposable
{
    public const double DefaultWidth = 960;
    public const double DefaultHeight = 680;

    /// <summary>Meter animation rate (~30 fps); see <see cref="RecorderPageViewModel.MeterInterval"/>.</summary>
    public static readonly TimeSpan MeterInterval = RecorderPageViewModel.MeterInterval;

    /// <summary>How often the health is read again while the worker is off (it may come up later).</summary>
    public static readonly TimeSpan WorkerCheckInterval = TimeSpan.FromSeconds(30);

    private readonly IEngineClient _client;
    private readonly IEngineEvents _events;
    private readonly IEngineProcess _process;
    private readonly IRecorderEvents? _recorderEvents; // phase 61; null = no recorder process
    private readonly IRecorderProcess? _recorderProcess;
    private readonly IUiDispatcher _dispatcher;
    private readonly ILocalizationService _localization;
    private readonly IDialogService _dialogs;
    private readonly IUiPreferences _preferences;
    private readonly Func<TimeSpan, CancellationToken, Task> _workerCheckDelay;
    private readonly CancellationTokenSource _stop = new();
    private bool _ready;
    private bool _reloadOnConnect; // the engine was down: reload its data when it connects (phase 62)
    private bool _respawned; // the engine this app started was started again once already
    private RecordingState _shownState = RecordingState.Idle; // the last state the history saw

    public MainViewModel(
        IEngineClient client,
        IEngineEvents events,
        IEngineProcess process,
        IUiDispatcher dispatcher,
        ILocalizationService localization,
        IDialogService dialogs,
        IUiPreferences preferences,
        IClock clock,
        IUiTimer timer,
        IShellService shell,
        IFileSaver saver,
        IThemeService theme,
        IPathPicker? paths = null,
        Func<IAudioPlayer>? players = null,
        Uri? engineUri = null,
        IProcessingMarkers? markers = null,
        ISoundPlayer? sound = null,
        Func<TimeSpan, CancellationToken, Task>? voiceDelay = null,
        IRecorderClient? recorder = null,
        IRecorderEvents? recorderEvents = null,
        IRecorderProcess? recorderProcess = null,
        Func<TimeSpan, CancellationToken, Task>? workerCheckDelay = null)
    {
        markers ??= new ProcessingMarkers();
        _client = client;
        _events = events;
        _process = process;
        _recorderEvents = recorder is null ? null : recorderEvents;
        _recorderProcess = recorder is null ? null : recorderProcess;
        _workerCheckDelay = workerCheckDelay ?? Task.Delay;
        _dispatcher = dispatcher;
        _dialogs = dialogs;
        _localization = localization;
        _preferences = preferences;
        Session = new RecordingSessionService();
        var templates = new MinutesTemplatesViewModel(client);
        Recorder = new RecorderPageViewModel(
            client, localization, preferences, clock, timer, templates, Session, Notify, cancellation: _stop.Token, shell: shell,
            recorder: recorder);
        History = new HistoryViewModel(client, shell, localization, saver, templates, dialogs: dialogs, markers: markers);
        Health = new HealthViewModel(client, localization);
        Processing = new ProcessingIndicatorViewModel(localization);
        Settings = new SettingsViewModel(client, process, localization, paths, Session);
        Vocabulary = new VocabularyViewModel(client, localization);
        Tray = new TrayViewModel(Recorder, localization, preferences);
        Appearance = new AppearanceViewModel(preferences, theme, localization);
        Recovery = new RecoveryViewModel(client, localization, Notify);
        Meeting = new MeetingSuggestionViewModel(localization, Recorder.StartCommand);
        VoiceStatus = new VoiceStatusViewModel(localization, Session, preferences, sound, voiceDelay);
        VoiceStatus.Opened += OnVoiceResultOpened;
        Meetings = new MeetingsPageViewModel(client, History, localization, clock, dialogs, shell, saver, templates, markers: markers);
        History.Players = players is null ? null : (id, tracks) => new PlayerBarViewModel(
            players(), dispatcher, track => AudioUri(engineUri, id, track), tracks, localization);
        History.Renamed = Meetings.OnRenamedAsync;
        History.DeleteMeeting = Meetings.DeleteMeetingAsync;
        History.PropertyChanged += OnHistoryChanged;
        Downloads = new DownloadBarViewModel(localization, Notify);
        Migration = new MigrationViewModel(client, localization, () => Task.WhenAll(History.LoadAsync(), Meetings.LoadAsync()));
        Shell = new ShellViewModel(
            Recorder,
            Meetings,
            new AskPageViewModel(History.Ask, () => Shell?.NavigateCommand.Execute(ShellViewModel.Meetings)),
            Config = new ConfigPageViewModel(
                Settings, new StorageViewModel(client, shell, dialogs, localization), new AboutViewModel(Health, shell), localization),
            Session,
            localization,
            preferences);
        Shell.SessionLeft += OnSessionLeft;
        Shell.PropertyChanged += OnShellChanged;
        Settings.Saved += OnSettingsSaved;
        Session.PropertyChanged += OnSessionChanged;
        var saved = preferences.Load();
        WindowWidth = saved.WindowWidth ?? DefaultWidth;
        WindowHeight = saved.WindowHeight ?? DefaultHeight;
        L = new Strings(localization);
        AppLanguages = [new("en", "AppLanguageEn"), new("pt-BR", "AppLanguagePtBr"), new("es", "AppLanguageEs")];
        SelectedAppLanguage = AppLanguages[0];
        localization.PropertyChanged += OnLanguageChanged;
        RefreshTexts();
    }

    /// <summary>
    /// Localized strings for the views: <c>{Binding L[Start]}</c>. A new instance per language switch,
    /// because compiled indexer bindings only re-read when the source object changes.
    /// </summary>
    [ObservableProperty]
    public partial Strings L { get; private set; }

    /// <summary>The recording every page shows (state, elapsed time, title).</summary>
    public RecordingSessionService Session { get; }

    /// <summary>The Recorder page: Start / Stop, options, meters, live transcript.</summary>
    public RecorderPageViewModel Recorder { get; }

    /// <summary>The sidebar and the current page (phase 35).</summary>
    public ShellViewModel Shell { get; }

    public HistoryViewModel History { get; }

    /// <summary>The sidebar indicator of the background processing queue (phase 40).</summary>
    public ProcessingIndicatorViewModel Processing { get; }

    /// <summary>Meetings still queued, running or paused; closing the app interrupts them until the next start.</summary>
    public int PendingProcessing => Processing.PendingCount;

    /// <summary>The Meetings page (phase 36): meetings by day, with the history detail on the right.</summary>
    public MeetingsPageViewModel Meetings { get; }

    /// <summary>The theme picker of Settings → Desktop app (phase 34).</summary>
    public AppearanceViewModel Appearance { get; }

    /// <summary>Crash recovery dialog (phase 17), opened by <c>recovery_available</c>.</summary>
    public RecoveryViewModel Recovery { get; }

    /// <summary>The suggestion to record a meeting app's call (phase 54).</summary>
    public MeetingSuggestionViewModel Meeting { get; }

    /// <summary>The sidebar's voice command status while recording (phase 59).</summary>
    public VoiceStatusViewModel VoiceStatus { get; }

    /// <summary>The import of the old meeting folders (phase 33): banner, counts and errors.</summary>
    public MigrationViewModel Migration { get; }

    /// <summary>The bar at the bottom of the page area while models download (phase 42).</summary>
    public DownloadBarViewModel Downloads { get; }

    /// <summary>The last migration refresh started by an event (tests await it).</summary>
    public Task MigrationRefresh { get; private set; } = Task.CompletedTask;

    /// <summary>The last recovery step started by an event (tests await it).</summary>
    public Task RecoveryRefresh { get; private set; } = Task.CompletedTask;

    /// <summary>The health check run after a <c>worker_fallback</c> (phase 46): the sidebar shows this PC.</summary>
    public Task HealthRefresh { get; private set; } = Task.CompletedTask;

    /// <summary>The last history reload started by an event (tests await it).</summary>
    public Task HistoryRefresh { get; private set; } = Task.CompletedTask;

    [ObservableProperty]
    public partial double WindowWidth { get; set; }

    [ObservableProperty]
    public partial double WindowHeight { get; set; }

    public IReadOnlyList<ChoiceOption> AppLanguages { get; }

    [ObservableProperty]
    public partial ChoiceOption? SelectedAppLanguage { get; set; }

    public ObservableCollection<string> Notifications { get; } = [];

    /// <summary>The running event loop (null until initialized).</summary>
    public Task? EventLoop { get; private set; }

    /// <summary>The check for a worker that comes up later (null until initialized).</summary>
    public Task? WorkerCheckLoop { get; private set; }

    /// <summary>The recorder's event loop (phase 61; null without a recorder or until initialized).</summary>
    public Task? RecorderEventLoop { get; private set; }

    /// <summary>The recorder process answers (green dot in the sidebar).</summary>
    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(RecorderText), nameof(HasRecorder))]
    public partial bool IsRecorderConnected { get; private set; }

    /// <summary>The app uses a recorder process (the sidebar shows its state).</summary>
    public bool HasRecorder => _recorderEvents is not null;

    public string RecorderText => _localization[IsRecorderConnected ? "RecorderConnected" : "RecorderDisconnected"];

    /// <summary>Events handled so far (lets tests wait for asynchronous delivery).</summary>
    public int HandledEvents { get; private set; }

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(EngineText), nameof(IsEngineConnected), nameof(IsEngineDown),
        nameof(IsEngineGateVisible), nameof(EngineGateTitle))]
    [NotifyCanExecuteChangedFor(nameof(RetryConnectionCommand))]
    public partial EngineStatus EngineStatus { get; private set; } = EngineStatus.Starting;

    /// <summary>
    /// The page needs the engine and it is not connected (phase 62): the page is covered by a panel
    /// that says why, with Retry connection. The Recorder page is never covered: recording works
    /// through the recorder process.
    /// </summary>
    public bool IsEngineGateVisible => !IsEngineConnected && Shell?.CurrentPage is not RecorderPageViewModel;

    public string EngineGateTitle => EngineStatus switch
    {
        EngineStatus.Failed => _localization["EngineGateFailed"],
        EngineStatus.Disconnected => _localization["EngineGateDisconnected"],
        EngineStatus.Reconnecting => _localization["EngineReconnecting"],
        _ => _localization["EngineGateStarting"],
    };

    /// <summary>The last retry started by the button or by an engine that stopped (tests await it).</summary>
    public Task RetryRefresh { get; private set; } = Task.CompletedTask;

    /// <summary>The last reload of the engine's data after a reconnection (tests await it).</summary>
    public Task EngineDataRefresh { get; private set; } = Task.CompletedTask;

    public bool IsEngineConnected => EngineStatus == EngineStatus.Connected;

    /// <summary>The engine dropped or failed to start (red dot in the sidebar).</summary>
    public bool IsEngineDown => EngineStatus is EngineStatus.Disconnected or EngineStatus.Failed;

    public string EngineText => EngineStatus switch
    {
        EngineStatus.Connected => _localization["EngineConnected"],
        EngineStatus.Disconnected => _localization["EngineDisconnected"],
        EngineStatus.Failed => _localization["EngineStartFailed"],
        EngineStatus.Reconnecting => _localization["EngineReconnecting"],
        _ => _localization["EngineStarting"],
    };

    /// <summary>GPU, speech and minutes status (sidebar and settings page).</summary>
    public HealthViewModel Health { get; }

    public SettingsViewModel Settings { get; }

    /// <summary>The Config page (phase 38): sections, search, storage and about.</summary>
    public ConfigPageViewModel Config { get; }

    /// <summary>The glossary editor on the settings page (phase 19).</summary>
    public VocabularyViewModel Vocabulary { get; }

    /// <summary>The system-tray menu (built into a tray icon by the composition root).</summary>
    public TrayViewModel Tray { get; }

    /// <summary>The last save of the interface language (tests await it).</summary>
    public Task LanguageSave { get; private set; } = Task.CompletedTask;

    /// <summary>Connect to (or start) the engine, load its settings, then follow its events.</summary>
    public async Task InitializeAsync()
    {
        await StartRecorderAsync(); // first: recording works before the engine is up (phase 61)
        WorkerCheckLoop = CheckWorkerAsync();
        EngineStatus = EngineStatus.Starting;
        if (await _process.EnsureRunningAsync(_stop.Token) == EngineStartResult.Failed)
        {
            EngineStatus = EngineStatus.Failed;
            Notify(_localization["EngineStartFailed"]);
            _reloadOnConnect = true; // an engine started later (Retry, by hand) is picked up
            RefreshTexts();
            _ready = true;
            EventLoop = FollowEventsAsync();
            return;
        }

        await LoadEngineDataAsync();
        RefreshTexts();
        _ready = true;
        EventLoop = FollowEventsAsync();
    }

    /// <summary>Retry connection (phase 62): start the engine again if needed, then reload its data.</summary>
    [RelayCommand(CanExecute = nameof(CanRetryConnection))]
    private Task RetryConnectionAsync() => RetryRefresh = RetryAsync();

    private bool CanRetryConnection() => EngineStatus is EngineStatus.Failed or EngineStatus.Disconnected;

    private async Task RetryAsync()
    {
        EngineStatus = EngineStatus.Reconnecting;
        if (await _process.EnsureRunningAsync(_stop.Token) == EngineStartResult.Failed)
        {
            EngineStatus = EngineStatus.Failed;
            Notify(_localization["EngineStartFailed"]);
            return;
        }

        _reloadOnConnect = true; // the data loads when the event stream connects
        if (EventLoop is null)
        {
            EventLoop = FollowEventsAsync();
        }
    }

    /// <summary>Health, settings, templates, devices, meetings and config: what the pages show from the engine.</summary>
    private async Task LoadEngineDataAsync()
    {
        await Health.LoadAsync(_stop.Token);
        if (Health.Error is { } healthError)
        {
            Notify(healthError);
        }

        try
        {
            var settings = await _client.GetSettingsAsync(_stop.Token);
            SelectedAppLanguage = AppLanguages.FirstOrDefault(
                option => option.Value == settings.GetString("APP_LANGUAGE")) ?? AppLanguages[0];
            Recorder.ApplySettings(settings);
        }
        catch (Exception error) when (error is EngineApiException or EngineUnavailableException)
        {
            Notify(ErrorText(error));
        }

        await Recorder.LoadTemplatesAsync();
        await Recorder.LoadDevicesAsync(); // recording still works with the engine's default devices
        await History.LoadAsync(_stop.Token);
        await Meetings.LoadAsync(_stop.Token);
        await Config.LoadAsync(_stop.Token); // settings, option lists, storage
        await Vocabulary.LoadAsync(_stop.Token);
    }

    /// <summary>Whether the window may close: asks about unsaved transcript edits, while recording asks and stops the session first, and warns once when meetings are still being processed.</summary>
    public async Task<bool> ConfirmCloseAsync()
    {
        if (!await History.ConfirmLeaveAsync())
        {
            return false; // unsaved transcript edits (phase 21)
        }

        // Every question comes before anything is stopped: cancelling at any point changes nothing.
        var recording = Session.IsRecording;
        if (recording && Recorder.IsViaRecorder)
        {
            // Phase 62: the recorder records without the window; the engine keeps following it.
            var choice = await _dialogs.ChooseAsync(
                _localization["ConfirmCloseTitle"],
                _localization["Close_KeepRecordingMessage"],
                [_localization["Close_KeepRecording"], _localization["Close_StopAndClose"], _localization["Close_Cancel"]]);
            if (choice == 0)
            {
                KeepsRecording = true;
                return true;
            }

            if (choice != 1)
            {
                return false;
            }
        }
        else if (recording && !await _dialogs.ConfirmAsync(
            _localization["ConfirmCloseTitle"], _localization["ConfirmCloseMessage"], _localization["ConfirmCloseYes"], _localization["ConfirmCloseNo"]))
        {
            return false;
        }

        // Pending background processing resumes on the next start (the engine re-queues it): tell the user once.
        // The meeting being recorded joins the queue at Stop, so it counts too.
        var pending = PendingProcessing + (recording ? 1 : 0);
        if (pending > 0 && !await _dialogs.ConfirmAsync(
            _localization["AppTitle"],
            pending == 1 ? _localization["Close_PendingProcessingOne"] : _localization.Format("Close_PendingProcessing", pending),
            _localization["TrayQuit"], _localization["Close_Cancel"]))
        {
            return false;
        }

        if (recording)
        {
            await Recorder.StopCommand.ExecuteAsync(null);
        }

        return true;
    }

    /// <summary>Save the window size, commit a pending delete, wait (at most <paramref name="maxWait"/>) for the recorder to stop, then release the engine. Background processing is not waited for.</summary>
    public async Task ShutdownAsync(TimeSpan maxWait)
    {
        _preferences.Save(_preferences.Load() with { WindowWidth = WindowWidth, WindowHeight = WindowHeight });
        await Meetings.CommitPendingAsync(); // a delete still offering "Undo" goes ahead
        if (!KeepsRecording)
        {
            await Task.WhenAny(Recorder.Idle, Task.Delay(maxWait));
        }

        await _stop.CancelAsync();
        if (!KeepsRecording)
        {
            _process.StopIfStarted(); // kept: it follows the recording, the next app start finds it
        }
    }

    /// <summary>The window closes while the recorder goes on recording (phase 62).</summary>
    public bool KeepsRecording { get; private set; }

    public void Dispose()
    {
        _localization.PropertyChanged -= OnLanguageChanged;
        Session.PropertyChanged -= OnSessionChanged;
        Shell.PropertyChanged -= OnShellChanged;
        Recorder.Dispose();
        Meetings.Dispose();
        Shell.Dispose();
        _stop.Dispose();
    }

    [RelayCommand]
    private void DismissNotification(string message) => Notifications.Remove(message);

    partial void OnEngineStatusChanged(EngineStatus value) => Recorder.IsEngineConnected = value == EngineStatus.Connected;

    private void OnShellChanged(object? sender, PropertyChangedEventArgs args)
    {
        if (args.PropertyName == nameof(ShellViewModel.CurrentPage))
        {
            OnPropertyChanged(nameof(IsEngineGateVisible));
        }
    }

    partial void OnSelectedAppLanguageChanged(ChoiceOption? value)
    {
        if (value is not null && value.Value != _localization.Language)
        {
            _localization.SetLanguage(value.Value);
            if (_ready)
            {
                LanguageSave = SaveLanguageAsync(value.Value); // the choice also becomes APP_LANGUAGE
            }
        }
    }

    private async Task SaveLanguageAsync(string language)
    {
        try
        {
            await Settings.SaveValueAsync("APP_LANGUAGE", language);
        }
        catch (Exception error) when (error is EngineApiException or EngineUnavailableException)
        {
            Notify(ErrorText(error));
            return;
        }

        await Recorder.LoadTemplatesAsync(); // template names follow APP_LANGUAGE
    }

    /// <summary>Apply saved settings the window shows: languages, speaker labels, template.</summary>
    private void OnSettingsSaved(IReadOnlyDictionary<string, string?> values)
    {
        Recorder.OnSettingsSaved(values);
        if (values.TryGetValue("APP_LANGUAGE", out var language) && language is not null && language != _localization.Language)
        {
            _localization.SetLanguage(language); // refreshes every text
        }
        else
        {
            RefreshTexts();
        }
    }

    /// <summary>The URL of a session track (<c>GET /sessions/{id}/audio/{track}</c>, phase 32).</summary>
    public static Uri AudioUri(Uri? engineUri, string sessionId, string track) =>
        new(engineUri ?? new Uri("http://127.0.0.1:8765/"), $"sessions/{Uri.EscapeDataString(sessionId)}/audio/{track}");

    /// <summary>The last return to the list started by the sidebar (tests await it).</summary>
    public Task SessionClosing { get; private set; } = Task.CompletedTask;

    /// <summary>A meeting opened or closed: show its page, or the list again (phase 37).</summary>
    private void OnHistoryChanged(object? sender, PropertyChangedEventArgs args)
    {
        if (args.PropertyName != nameof(HistoryViewModel.Detail))
        {
            return;
        }

        if (History.Detail is { } page)
        {
            Shell.OpenSession(page);
        }
        else
        {
            Shell.CloseSession();
        }
    }

    private void OnSessionLeft(object? sender, EventArgs args) => SessionClosing = LeaveSessionAsync();

    /// <summary>Another page was chosen while a meeting was open: close it, unless the user keeps unsaved edits.</summary>
    private async Task LeaveSessionAsync()
    {
        if (!await History.CloseAsync() && History.Detail is { } page)
        {
            Shell.OpenSession(page);
        }
    }

    /// <summary>A session appeared or finished: the history reloads.</summary>
    private void OnSessionChanged(object? sender, PropertyChangedEventArgs args)
    {
        if (args.PropertyName == nameof(RecordingSessionService.SessionId) && Session.SessionId is { } recorded)
        {
            HistoryRefresh = Recorder.Requests.FollowAsync(recorded); // phase 59: its request history
        }

        if (args.PropertyName != nameof(RecordingSessionService.State))
        {
            return;
        }

        Settings.RestartEngineCommand.NotifyCanExecuteChanged(); // never while recording (phase 62)
        var wasRecording = _shownState is RecordingState.Recording or RecordingState.Paused;
        var wasIdle = _shownState == RecordingState.Idle;
        _shownState = Session.State;
        if (Session.IsRecording && !wasRecording || Session.IsIdle && !wasIdle)
        {
            HistoryRefresh = Task.WhenAll(History.LoadAsync(), Meetings.LoadAsync());
        }
    }

    /// <summary>Start (or find) the recorder process, then follow its events; never blocks the engine start.</summary>
    private async Task StartRecorderAsync()
    {
        if (_recorderProcess is null || _recorderEvents is null)
        {
            return;
        }

        if (await _recorderProcess.EnsureRunningAsync(_stop.Token) == RecorderStartResult.Failed)
        {
            Notify(_localization["RecorderStartFailed"]); // the engine still records by itself
        }

        RecorderEventLoop = FollowRecorderEventsAsync(); // reconnects by itself
    }

    private async Task FollowRecorderEventsAsync()
    {
        try
        {
            await foreach (var recorderEvent in _recorderEvents!.ReadAllAsync(_stop.Token))
            {
                _dispatcher.Post(() =>
                {
                    if (recorderEvent is RecorderConnectionChangedEvent connection)
                    {
                        IsRecorderConnected = connection.Connected;
                    }

                    Recorder.HandleRecorder(recorderEvent);
                    HandledEvents++;
                });
            }
        }
        catch (OperationCanceledException)
        {
            // Shutting down.
        }
    }

    /// <summary>
    /// The engine reports a worker that stops (<c>worker_fallback</c>) but not one that comes up, so the
    /// health is read again while the sidebar says it is off. Only then: a check also asks the language
    /// model's provider, which can be a service on the internet.
    /// </summary>
    private async Task CheckWorkerAsync()
    {
        try
        {
            while (true)
            {
                await _workerCheckDelay(WorkerCheckInterval, _stop.Token);
                if (IsEngineConnected && Health.IsWorkerOff)
                {
                    await Health.LoadAsync(_stop.Token);
                }
            }
        }
        catch (OperationCanceledException)
        {
            // Shutting down.
        }
    }

    private async Task FollowEventsAsync()
    {
        try
        {
            await foreach (var engineEvent in _events.ReadAllAsync(_stop.Token))
            {
                _dispatcher.Post(() => Handle(engineEvent));
            }
        }
        catch (OperationCanceledException)
        {
            // Shutting down.
        }
    }

    private void Handle(EngineEvent engineEvent)
    {
        switch (engineEvent)
        {
            case ConnectionChangedEvent connection:
                EngineStatus = connection.Connected ? EngineStatus.Connected : EngineStatus.Disconnected;
                if (connection.Connected && _reloadOnConnect)
                {
                    _reloadOnConnect = false;
                    EngineDataRefresh = LoadEngineDataAsync(); // settings, templates, devices may have changed
                }

                if (!connection.Connected)
                {
                    _reloadOnConnect = true;
                    if (_process.HasExited && !_respawned)
                    {
                        _respawned = true; // once: an engine that keeps crashing waits for Retry
                        RetryRefresh = RetryAsync();
                    }

                    Processing.Clear(); // the snapshot on reconnect rebuilds it
                    Meetings.OnConnectionLost(); // the rows' badges too
                    History.Ask.OnConnectionLost();
                    Recovery.OnConnectionLost();
                    Migration.OnConnectionLost();
                    Downloads.OnConnectionLost(); // the engine reports its running downloads on reconnect
                }
                else
                {
                    MigrationRefresh = Migration.RefreshAsync();
                }

                break;
            case SessionUpdatedEvent updated:
                Recorder.OnSessionUpdated(updated); // phase 63: another client changed the options
                break;
            case VoiceCommandEvent voice:
                Notify(_localization.Format("VoiceCommandHeard", voice.Phrase));
                Recorder.OnVoiceCommand(voice);
                break;
            case AnswerChunkEvent chunk:
                Recorder.VoiceAnswer.OnChunk(chunk); // a question asked by voice (phase 50)
                History.Ask.OnAnswerChunk(chunk);
                History.Detail?.Ask.OnAnswerChunk(chunk); // the meeting page's Ask tab (phase 37)
                break;
            case AnswerDoneEvent done:
                Recorder.VoiceAnswer.OnDone(done);
                History.Ask.OnAnswerDone(done);
                History.Detail?.Ask.OnAnswerDone(done);
                break;
            case RequestUpdatedEvent request:
                VoiceStatus.OnRequest(request);
                History.Detail?.Requests.OnRequest(request); // the meeting page's Histórico tab
                Recorder.Requests.OnRequest(request);
                break;
            case MeetingDetectedEvent detected:
                if (Session.IsIdle)
                {
                    Meeting.Offer(detected); // never while recording: the engine sends none then either
                }

                break;
            case StatusEvent status:
                if (status.Status is "recording" or "paused")
                {
                    Meeting.OnRecordingStarted();
                }

                var wasIdle = Session.IsIdle;
                Recorder.Handle(status);
                RecoveryRefresh = Recovery.OnStatusAsync(status);
                if (status is { Status: "done", SessionId: { } finished } && (wasIdle || !Session.IsIdle))
                {
                    // A meeting finished in the background: show its minutes and speakers (phase 40).
                    // The recorder going idle already refreshes the list for the one it was recording.
                    HistoryRefresh = Task.WhenAll(History.LoadAsync(), Meetings.OnSessionDoneAsync(finished));
                }

                break;
            case ProcessingEvent processing:
                Processing.OnProcessing(processing);
                HistoryRefresh = processing.Info.State is "done" or "failed"
                    ? Task.WhenAll(History.LoadAsync(), Meetings.OnProcessingAsync(processing))
                    : Meetings.OnProcessingAsync(processing);
                break;
            case DownloadProgressEvent download:
                Downloads.OnProgress(download);
                break;
            case MigrationProgressEvent progress:
                Migration.OnProgress(progress);
                break;
            case MigrationDoneEvent done:
                MigrationRefresh = Migration.OnDoneAsync(done);
                break;
            case RecoveryAvailableEvent offer:
                RecoveryRefresh = Recovery.OfferAsync(offer.SessionIds);
                break;
            case MinutesSkippedEvent skipped:
                Notify(_localization[skipped.Reason == "by_user" ? "MinutesSkippedByUser" : "MinutesSkippedNotReady"]);
                HistoryRefresh = Meetings.LoadAsync(); // the row shows "minutes not generated" (phase 64)
                break;
            case MinutesReadyEvent minutes:
                Notify(_localization["MinutesReady"]);
                HistoryRefresh = Task.WhenAll(History.OnMinutesReadyAsync(minutes.SessionId), Meetings.LoadAsync());
                break;
            case PartialMinutesReadyEvent partial:
                Notify(_localization["PartialMinutesReady"]);
                HistoryRefresh = Task.WhenAll(
                    Recorder.MinutesSoFar.OnReadyAsync(partial), History.OnPartialMinutesReadyAsync(partial));
                break;
            case ActionItemsReadyEvent ready:
                HistoryRefresh = Task.WhenAll(History.OnActionItemsReadyAsync(ready.SessionId), Meetings.LoadAsync());
                break;
            case SpeakersRelabeledEvent relabeled:
                HistoryRefresh = OnSpeakersRelabeledAsync(relabeled.SessionId);
                break;
            case ErrorEvent error:
                Notify(error.Message);
                History.OnError(error.SessionId, error.Code, error.Message);
                Recorder.MinutesSoFar.OnError(error.SessionId, error.Code);
                RecoveryRefresh = Recovery.OnErrorAsync(error);
                if (error.Code == "worker_fallback")
                {
                    HealthRefresh = Health.LoadAsync(_stop.Token);
                }

                break;
            default:
                Recorder.Handle(engineEvent); // segments, partials, levels, languages, model loading
                break;
        }

        HandledEvents++;
    }

    /// <summary>The sidebar's "Ata pronta" / "Resposta pronta" was clicked (phase 59): show it on the Recorder.</summary>
    private void OnVoiceResultOpened(RequestEntry request)
    {
        Shell.NavigateCommand.Execute(ShellViewModel.Recorder);
        if (request.Kind == "ask")
        {
            Recorder.VoiceAnswer.Reopen();
        }
        else
        {
            Recorder.MinutesSoFar.Reopen();
        }
    }

    /// <summary>A <c>speakers_relabeled</c> event: show the final speakers in the live lines and the open detail.</summary>
    private async Task OnSpeakersRelabeledAsync(string? sessionId)
    {
        await Recorder.OnSpeakersRelabeledAsync(sessionId);
        await History.OnSpeakersRelabeledAsync(sessionId);
    }

    private void Notify(string message)
    {
        if (!Notifications.Contains(message))
        {
            Notifications.Add(message);
        }
    }

    private string ErrorText(Exception error) =>
        error is EngineUnavailableException ? _localization["EngineUnavailable"] : error.Message;

    private void OnLanguageChanged(object? sender, PropertyChangedEventArgs args)
    {
        SelectedAppLanguage = AppLanguages.FirstOrDefault(option => option.Value == _localization.Language) ?? AppLanguages[0];
        L = new Strings(_localization);
        RefreshTexts();
        History.RefreshTexts();
        Meetings.RefreshTexts();
        Config.RefreshTexts();
        Tray.RefreshTexts();
        Meeting.RefreshTexts();
        VoiceStatus.RefreshTexts();
        Recorder.Requests.RefreshTexts();
        Shell.RefreshTexts();
        Processing.RefreshTexts();
        Migration.RefreshTexts();
        Downloads.RefreshTexts();
        History.Detail?.Player?.RefreshTexts();
    }

    private void RefreshTexts()
    {
        foreach (var option in AppLanguages)
        {
            option.Refresh(_localization);
        }

        Recorder.RefreshTexts();
        OnPropertyChanged(nameof(EngineText));
        OnPropertyChanged(nameof(RecorderText));
        Health.RefreshTexts();
        Appearance.RefreshTexts();
    }
}
