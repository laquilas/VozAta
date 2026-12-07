"""Composition root: the only module that knows concrete providers (architecture §3).

New providers are added to a registry here; orchestrators never change.
"""

from __future__ import annotations

import contextlib
import dataclasses
import functools
import logging
import os
import socket
import sys
import threading
from collections.abc import Callable, Collection, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import FastAPI

from vozata import __version__
from vozata.api.action_items_job import ActionItemsJob
from vozata.api.ask_job import AskJob
from vozata.api.container import ApiContainer
from vozata.api.migration_job import MigrationJob
from vozata.api.minutes_job import MinutesJob
from vozata.api.partial_minutes_job import PartialMinutesJob
from vozata.api.recorder_link import RecorderLink
from vozata.api.request_log import RequestLog
from vozata.api.session_manager import SessionManager, StartOptions, session_observer
from vozata.api.session_sources import SessionSources
from vozata.api.system_info import query_gpu
from vozata.api.voice_dispatch import VoiceCommandDispatcher, VoiceDispatch
from vozata.api.ws import EventBroadcaster
from vozata.audio.capture import WasapiSource
from vozata.audio.catalog import WasapiCatalog
from vozata.audio.chunker import FixedWindowChunker
from vozata.audio.clock import SessionClock
from vozata.audio.decode import PyAvDecoder
from vozata.audio.devices import resolve_devices
from vozata.audio.mixer import MonoMixer, StereoMixer
from vozata.audio.portaudio import PortAudioThread
from vozata.audio.recorder_clock import RecorderClock
from vozata.audio.silero import SileroSpeechDetector
from vozata.audio.tail_source import TailingFileSource
from vozata.audio.vad_chunker import VadChunker
from vozata.commands.detector import VoiceCommandSink
from vozata.commands.matcher import CommandMatcher
from vozata.commands.store import VoiceCommandStore
from vozata.config import ConfigError, Settings
from vozata.connection_checks import ConnectionChecks
from vozata.diarization import models as diarization_models
from vozata.diarization.models import DIARIZATION_MODEL, EMBEDDING_MODEL
from vozata.diarization.runtime import runtime_for
from vozata.diarization.runtime_install import REVISION as SPEAKER_RUNTIME_REVISION
from vozata.diarization.subprocess_diarizer import pyannote_from_settings
from vozata.diarization.subprocess_embedder import pyannote_embedder_from_settings
from vozata.domain import (
    AudioChunk,
    Channel,
    ChunkMode,
    ConversationLanguage,
    MixMode,
    SessionStatus,
    StorageBackend,
    StorageInfo,
    TranscriptSegment,
    TranslationTarget,
)
from vozata.export.docx import DocxExporter
from vozata.export.markdown import MarkdownExporter
from vozata.export.pdf import PdfExporter
from vozata.export.tasks.azure_devops import AzureDevOpsExporter
from vozata.export.tasks.github import GitHubIssuesExporter
from vozata.i18n import TomlLocalizer
from vozata.labels import SpeakerLabeler
from vozata.llm.anthropic import AnthropicLanguageModel
from vozata.llm.anthropic import probe_status as anthropic_probe_status
from vozata.llm.ollama import OllamaLanguageModel
from vozata.llm.openai_compatible import OpenAICompatibleLanguageModel
from vozata.meeting.detector import MeetingDetector
from vozata.minutes.action_items import ActionItemExtractor
from vozata.minutes.generator import MinutesGenerator
from vozata.minutes.session_minutes import stored_template, stored_vocabulary
from vozata.minutes.template_repository import UnknownTemplateError, bundled_templates
from vozata.models.cli_progress import cli_downloader
from vozata.models.download import HubDownloader
from vozata.models.tracker import DownloadTracker
from vozata.net import remote_llm_host
from vozata.ports import (
    AudioMixer,
    AudioSessionMonitor,
    AudioSource,
    BundleImporter,
    Chunker,
    Diarizer,
    DocumentExporter,
    FallbackNotices,
    LanguageModel,
    Localizer,
    ModelDownloader,
    PcmImport,
    RecoverableStore,
    SessionAudio,
    SessionObserver,
    SessionRepository,
    SpeakerEmbedder,
    TaskExporter,
    Transcriber,
    TranscriptSearch,
    Translator,
    WorkerUnreachableError,
)
from vozata.processing.gpu_gate import GpuGate, GpuUsage, GpuUser, gpu_usage
from vozata.processing.job import ProcessingJob, StepKind
from vozata.processing.live_lease import LiveModelTurn
from vozata.processing.queue import ProcessingQueue, ProcessingState
from vozata.qa.answerer import MeetingAnswerer
from vozata.qa.meeting_so_far import MeetingSoFarAnswerer
from vozata.qa.retriever import Retriever
from vozata.recorder.attach import RecordingAttach
from vozata.recorder_client import HttpRecorderClient
from vozata.session import RecordingSession, SessionComponents, SessionStartError
from vozata.session_finisher import SessionFinisher
from vozata.session_title import stored_title
from vozata.settings_file import SettingsFile, SettingsWriteError
from vozata.settings_options import SettingsOptions
from vozata.storage.audio_cache import WavCache
from vozata.storage.audio_import import AudioFileImporter, ImportableAudio
from vozata.storage.files.audio import FileAudioStore
from vozata.storage.files.bundle_import import FileBundleImporter
from vozata.storage.files.folder import open_session_folder as open_files_folder
from vozata.storage.files.recycle_bin import Send2TrashRecycler
from vozata.storage.files.repository import FileSessionRepository
from vozata.storage.migration import FolderImporter
from vozata.storage.recovery import SessionRecovery
from vozata.storage.search_index import SearchIndex
from vozata.storage.session_folder import SessionFolder
from vozata.storage.session_store import SessionStore
from vozata.storage.source_archive import SourceArchive
from vozata.storage.sqlite.audio import SqliteAudioStore
from vozata.storage.sqlite.bundle_import import SqliteBundleImporter
from vozata.storage.sqlite.db import Database
from vozata.storage.sqlite.location import onedrive_root
from vozata.storage.sqlite.repository import SqliteSessionRepository
from vozata.storage.sqlite.search import SqliteSearch
from vozata.transcription import openai_compatible
from vozata.transcription.faster_whisper import FasterWhisperTranscriber
from vozata.transcription.language_lock import LanguageLock
from vozata.transcription.shared import SharedTranscriber
from vozata.translation import opus_mt
from vozata.vocabulary import VocabularyStore, merge_terms
from vozata.worker.local import lan_addresses
from vozata.worker.tasks import WorkerTask, offered, worker_tasks
from vozata.worker_client.client import WorkerClient
from vozata.worker_client.discovery import discover_workers
from vozata.worker_client.notices import LoggedNotices, ObserverNotices
from vozata.worker_client.speakers import WorkerDiarizer, WorkerEmbedder
from vozata.worker_client.status import worker_status
from vozata.worker_client.transcriber import WorkerTranscriber
from vozata.worker_client.translator import WorkerTranslator

DEFAULT_VOCABULARY_FILE = "vocabulary.txt"  # next to `.env` when VOCABULARY_FILE is empty
DEFAULT_VOICE_COMMANDS_FILE = "voice_commands.json"  # phase 50, next to `.env` as well
AUDIO_CACHE_DIR = "cache"  # in `OUTPUT_DIR` (phase 32)

_log = logging.getLogger(__name__)

# Providers that load a local model get it through the `ModelDownloader` (phase 42).
TRANSCRIBERS: dict[str, Callable[[Settings, ModelDownloader], Transcriber]] = {
    "faster_whisper": FasterWhisperTranscriber,
    "openai_compatible": openai_compatible.from_settings,
    # phase 44: Whisper on a GPU PC of the local network, this PC's when it does not answer
    "vozata_worker": lambda settings, downloader: build_transcriber(settings, downloader),
}
WORKER = "vozata_worker"
LOCAL_SPEECH = "faster_whisper"  # what speech falls back to when the worker does not answer
LOCAL_SPEAKERS = "pyannote"  # phase 45: what speaker identification falls back to
LOCAL_TRANSLATION = "opus_mt"  # phase 46: what live translation falls back to
DIARIZERS: dict[str, Callable[[Settings, ModelDownloader], Diarizer]] = {
    "pyannote": pyannote_from_settings,  # child process: keeps torch away from ctranslate2
    # phase 45: pyannote on the worker PC, this PC's when it does not answer
    "vozata_worker": lambda settings, downloader: build_worker_diarizer(settings, downloader),
}
EMBEDDERS: dict[str, Callable[[Settings, ModelDownloader], SpeakerEmbedder]] = {
    "pyannote": pyannote_embedder_from_settings,  # long-lived child process (phase 15)
    "vozata_worker": lambda settings, downloader: build_worker_embedder(settings, downloader),
}
LANGUAGE_MODELS: dict[str, Callable[[Settings], LanguageModel]] = {
    "ollama": lambda settings: OllamaLanguageModel(
        settings.ollama_url, settings.ollama_model, settings.ollama_keep_alive
    ),
    # phase 53: LM Studio, vLLM, the llama.cpp server, OpenAI
    "openai_compatible": lambda settings: OpenAICompatibleLanguageModel(
        settings.openai_llm_url, settings.openai_llm_model, settings.openai_llm_key
    ),
    "anthropic": lambda settings: AnthropicLanguageModel(
        settings.anthropic_api_key, settings.anthropic_model
    ),
}

TRANSLATORS: dict[str, Callable[[Settings, ModelDownloader], Translator]] = {
    "opus_mt": lambda settings, downloader: opus_mt.from_settings(
        settings.translation_model_dir, downloader
    ),
    # phase 46: opus-mt on the worker PC, this PC's when it does not answer
    "vozata_worker": lambda settings, downloader: build_worker_translator(settings, downloader),
}


def build_downloads(broadcaster: EventBroadcaster) -> DownloadTracker:
    """The engine's model downloads, published as `download_progress` events (phase 42)."""
    return DownloadTracker(
        lambda state: broadcaster.publish("download_progress", None, state.to_payload())
    )


def _downloader(settings: Settings, downloader: ModelDownloader | None) -> ModelDownloader:
    """`downloader`, else the CLI's (progress printed to stderr, phase 42)."""
    if downloader is not None:
        return downloader
    return cli_downloader(settings, build_localizer(settings))


def _vad_chunker(
    settings: Settings, channel: Channel, on_chunk: Callable[[AudioChunk], None]
) -> Chunker:
    return VadChunker(
        channel,
        settings.sample_rate,
        on_chunk,
        SileroSpeechDetector(settings.sample_rate, settings.vad_threshold),
        min_silence=settings.vad_min_silence_ms / 1000,
        min_chunk=settings.vad_min_chunk_seconds,
        max_chunk=settings.vad_max_chunk_seconds,
        speech_pad=settings.vad_speech_pad_ms / 1000,
    )


CHUNKERS: dict[ChunkMode, Callable[[Settings, Channel, Callable[[AudioChunk], None]], Chunker]] = {
    ChunkMode.VAD: _vad_chunker,
    ChunkMode.FIXED: lambda settings, channel, on_chunk: FixedWindowChunker(
        channel, settings.chunk_seconds, settings.sample_rate, on_chunk
    ),
}
EXPORTERS: dict[str, Callable[[], DocumentExporter]] = {
    "md": MarkdownExporter,
    "docx": DocxExporter,
    "pdf": PdfExporter,
}


@dataclass(frozen=True)
class TaskTarget:
    """A task export target (phase 23): offered only when `configured(settings)` is true."""

    configured: Callable[[Settings], bool]
    build: Callable[[Settings], TaskExporter]


TASK_EXPORTERS: dict[str, TaskTarget] = {
    "azure_devops": TaskTarget(
        lambda s: bool(s.azdo_org_url and s.azdo_project and s.azdo_pat),
        lambda s: AzureDevOpsExporter(s.azdo_org_url or "", s.azdo_project or "", s.azdo_pat or ""),
    ),
    "github": TaskTarget(
        lambda s: bool(s.github_repo and s.github_token),
        lambda s: GitHubIssuesExporter(s.github_repo or "", s.github_token or ""),
    ),
}
# Storage backends (phases 30-32), chosen by `STORAGE_BACKEND`: the only place that builds them.
# `sqlite` keeps the audio in the database too (phase 32); `files` keeps WAVs in `OUTPUT_DIR/<id>/`.
REPOSITORIES: dict[StorageBackend, Callable[[Settings], SessionRepository]] = {
    StorageBackend.SQLITE: lambda settings: SqliteSessionRepository(
        open_database(settings), settings.output_dir
    ),
    StorageBackend.FILES: lambda settings: FileSessionRepository(
        SessionStore(settings.output_dir),
        Send2TrashRecycler(),  # deleted folders (phase 36)
    ),
}
AUDIO_STORES: dict[StorageBackend, Callable[[Settings], SessionAudio]] = {
    StorageBackend.SQLITE: lambda settings: SqliteAudioStore(
        open_database(settings),
        settings.sample_rate,
        MIXERS[settings.mix_mode](),
        audio_cache(settings),
    ),
    StorageBackend.FILES: lambda settings: FileAudioStore(
        SessionStore(settings.output_dir),
        settings.sample_rate,
        Send2TrashRecycler(),  # discarded audio (phase 39)
    ),
}
SEARCHES: dict[StorageBackend, Callable[[Settings], SqliteSearch | SearchIndex]] = {
    StorageBackend.SQLITE: lambda settings: SqliteSearch(open_database(settings)),
    StorageBackend.FILES: lambda settings: SearchIndex(settings.output_dir / "index.db"),
}
_databases: dict[Path, Database] = {}  # one per file in this process, shared by every user
_databases_lock = threading.Lock()
MIXERS: dict[MixMode, Callable[[], AudioMixer]] = {
    MixMode.MONO: MonoMixer,
    MixMode.STEREO: StereoMixer,
}
_ACTIVE = (SessionStatus.RECORDING, SessionStatus.PAUSED, SessionStatus.FINALIZING)
MINUTES_TEMPLATES = bundled_templates()  # validated at import (phase 20)


def _provider[T](registry: Mapping[str, T], key: str, value: str) -> T:
    if value not in registry:
        raise ConfigError(key, value, "invalid_choice", allowed=", ".join(sorted(registry)))
    return registry[value]


def build_transcriber(
    settings: Settings,
    downloader: ModelDownloader,
    notices: FallbackNotices | None = None,
    relocate: Callable[[Settings], str | None] | None = None,
) -> Transcriber:
    """The `STT_PROVIDER` transcriber. For `vozata_worker` the worker is probed now (<= 3 s): when
    it does not answer, `relocate` may find it at a new address (phase 47); otherwise speech runs
    on this PC (`faster_whisper`) and `notices` says so. When the worker is lost later,
    `WorkerTranscriber` switches the same way. A refused token is a `ConfigError`."""
    if settings.stt_provider != WORKER:
        return _provider(TRANSCRIBERS, "STT_PROVIDER", settings.stt_provider)(settings, downloader)
    notices = notices or LoggedNotices()

    def local() -> Transcriber:
        return TRANSCRIBERS[LOCAL_SPEECH](settings, downloader)

    client = _reach_worker(settings, "speech", notices, relocate)
    return local() if client is None else WorkerTranscriber(client, local, notices)


def _reach_worker(
    settings: Settings,
    task: str,
    notices: FallbackNotices,
    relocate: Callable[[Settings], str | None] | None,
) -> WorkerClient | None:
    """A probed client of `WORKER_URL` (or of the address `relocate` finds, phase 47); None after
    telling `notices` that `task` runs on this PC. Raises `ConfigError` without `WORKER_URL` or
    for a refused token."""
    if not settings.worker_url:
        raise ConfigError("WORKER_URL", "", "worker_url_missing")
    try:
        return _probed_worker(settings.worker_url, settings.worker_token)
    except WorkerUnreachableError as error:
        moved = relocate(settings) if relocate is not None else None
        try:
            return _probed_worker(moved, settings.worker_token) if moved else _gone(error)
        except WorkerUnreachableError:
            notices.fallback(task, error.host)
            return None


def _gone(error: WorkerUnreachableError) -> WorkerClient:
    raise error


def build_worker_diarizer(
    settings: Settings,
    downloader: ModelDownloader,
    notices: FallbackNotices | None = None,
    relocate: Callable[[Settings], str | None] | None = None,
) -> Diarizer:
    """Phase 45: diarization on the worker, else the local pyannote with a notice."""
    notices = notices or LoggedNotices()

    def local() -> Diarizer:
        return DIARIZERS[LOCAL_SPEAKERS](settings, downloader)

    client = _reach_worker(settings, "speakers", notices, relocate)
    return local() if client is None else WorkerDiarizer(client, local, notices)


def build_worker_embedder(
    settings: Settings,
    downloader: ModelDownloader,
    notices: FallbackNotices | None = None,
    relocate: Callable[[Settings], str | None] | None = None,
) -> SpeakerEmbedder:
    """Phase 45: the live speaker embedder on the worker, else the local one with a notice."""
    notices = notices or LoggedNotices()

    def local() -> SpeakerEmbedder:
        return EMBEDDERS[LOCAL_SPEAKERS](settings, downloader)

    client = _reach_worker(settings, "speakers", notices, relocate)
    return local() if client is None else WorkerEmbedder(client, local, notices)


def build_worker_translator(
    settings: Settings,
    downloader: ModelDownloader,
    notices: FallbackNotices | None = None,
    relocate: Callable[[Settings], str | None] | None = None,
) -> Translator:
    """Phase 46: live translation on the worker, else the local opus-mt with a notice."""
    notices = notices or LoggedNotices()

    def local() -> Translator:
        return TRANSLATORS[LOCAL_TRANSLATION](settings, downloader)

    client = _reach_worker(settings, "translation", notices, relocate)
    return local() if client is None else WorkerTranslator(client, local, notices)


def _probed_worker(url: str, token: str | None) -> WorkerClient:
    client = WorkerClient(url, token)
    try:
        client.probe()
    except BaseException:
        client.close()
        raise
    return client


def worker_relocator(on_moved: Callable[[str], None]) -> Callable[[Settings], str | None]:
    """Phase 47: the paired worker (`WORKER_ID`) at another address, found by a discovery
    broadcast; `on_moved` gets the new URL (the API saves it as `WORKER_URL`)."""

    def relocate(settings: Settings) -> str | None:
        if not settings.worker_id:
            return None
        for worker in discover_workers(settings.worker_discovery_port, lan_addresses()):
            if worker.id == settings.worker_id and worker.url != settings.worker_url:
                _log.info("The VozAta worker %s moved to %s", worker.id, worker.url)
                on_moved(worker.url)
                return worker.url
        return None

    return relocate


def build_worker_app(
    settings: Settings, token: str | None, worker_id: str | None = None
) -> FastAPI:
    """`vozata worker` (phases 44, 47): the worker's API over this PC's models."""
    from vozata.worker.app import create_worker_app
    from vozata.worker.discovery import DiscoveryResponder
    from vozata.worker.local import WorkerIdentity
    from vozata.worker.speakers import DiarizeJobs, EmbedService
    from vozata.worker.speech import LoadedModel, SpeechService
    from vozata.worker.translation import TranslateService

    def whisper() -> LoadedModel:
        transcriber = FasterWhisperTranscriber(settings, _downloader(settings, None))
        cuda = transcriber.device == "cuda"
        return LoadedModel(
            transcriber, settings.whisper_model if cuda else settings.whisper_cpu_model
        )

    name = settings.worker_name or socket.gethostname()
    gpu_info = functools.cache(query_gpu)

    def found() -> dict[str, object]:  # what a discovery answer says: nothing secret
        gpu = gpu_info()
        return {
            "id": worker_id,
            "name": name,
            "port": settings.worker_port,
            "version": __version__,
            "gpu": gpu.name if gpu.available else None,
        }

    # a loopback worker (no id) cannot be reached from the network: nothing to answer
    responders = [DiscoveryResponder(settings.worker_discovery_port, found)] if worker_id else []
    tasks = build_worker_tasks(settings)
    on = set(offered(tasks))
    return create_worker_app(
        token,
        gpu_info=gpu_info,
        speech=SpeechService(whisper),
        identity=WorkerIdentity(worker_id, name, settings.worker_port),
        addresses=lan_addresses,
        background=responders,
        # phase 45: speakers need the pyannote models (HF_TOKEN) and, phase 51, the extra
        diarize_jobs=DiarizeJobs(
            lambda: DIARIZERS[LOCAL_SPEAKERS](settings, _downloader(settings, None))
        )
        if "speakers" in on
        else None,
        embedder=EmbedService(
            lambda: EMBEDDERS[LOCAL_SPEAKERS](settings, _downloader(settings, None))
        )
        if "speakers" in on
        else None,
        # phase 46: translation needs the `translation` extra on the worker PC
        translator=TranslateService(
            lambda: TRANSLATORS[LOCAL_TRANSLATION](settings, _downloader(settings, None))
        )
        if "translation" in on
        else None,
        tasks=tasks,
    )


def build_worker_tasks(settings: Settings) -> list[WorkerTask]:
    """Phase 51: what this PC's worker offers and why a task is missing."""
    runtime = runtime_for(settings)
    return worker_tasks(
        settings.hf_token,
        translation_extra=opus_mt.has_extra(),
        diarization_extra=diarization_models.has_extra(runtime),  # phase 56
        speakers_outdated=runtime.packaged and runtime.is_outdated(SPEAKER_RUNTIME_REVISION),
    )


def build_localizer(settings: Settings) -> Localizer:
    return TomlLocalizer(settings.app_language)


def build_labeler(settings: Settings, localizer: Localizer) -> SpeakerLabeler:
    return SpeakerLabeler(localizer, settings.mic_label, settings.system_label)


def _at(settings: Settings, output_dir: Path | None) -> Settings:
    return settings if output_dir is None else dataclasses.replace(settings, output_dir=output_dir)


def open_database(settings: Settings) -> Database:
    """The database of `settings.database_file`, opened (and migrated) once per process.

    Opening a database in a OneDrive folder logs a warning (also shown by `GET /health`).
    """
    path = settings.database_file
    key = Path(os.path.normcase(os.path.abspath(path)))
    with _databases_lock:
        database = _databases.get(key)
        if database is None:
            root = onedrive_root(path, settings.onedrive_roots)
            if root is not None:
                _log.warning(
                    "The database %s is in the OneDrive folder %s: sync can lock or corrupt it "
                    "while the engine runs. Set DATABASE_PATH to a folder outside OneDrive.",
                    path,
                    root,
                )
            database = _databases[key] = Database(path)
        return database


def close_databases() -> None:
    """Close every database this process opened (tests; the engine keeps them open)."""
    with _databases_lock:
        databases = list(_databases.values())
        _databases.clear()
    for database in databases:
        database.close()


def audio_cache(settings: Settings) -> WavCache:
    """`OUTPUT_DIR/cache`: WAVs built from the database, up to `AUDIO_CACHE_MB` (phase 32)."""
    return WavCache(settings.output_dir / AUDIO_CACHE_DIR, settings.audio_cache_mb * 1024 * 1024)


def clean_audio_cache(settings: Settings) -> None:
    """Trim the WAV cache to its limit (engine start); a failure is only logged."""
    if settings.storage_backend is not StorageBackend.SQLITE:
        return
    try:
        audio_cache(settings).clean()
    except OSError:
        _log.exception("Cleaning the audio cache failed")


def storage_info(settings: Settings) -> StorageInfo:
    """The backend, its database file (SQLite) and the OneDrive root that holds it, if any."""
    if settings.storage_backend is not StorageBackend.SQLITE:
        return StorageInfo(settings.storage_backend.value)
    path = settings.database_file
    return StorageInfo(
        settings.storage_backend.value, path, onedrive_root(path, settings.onedrive_roots)
    )


def build_store(settings: Settings, output_dir: Path | None = None) -> SessionRepository:
    """The session repository of `OUTPUT_DIR` (or of `output_dir`, for a CLI session folder).

    With `sqlite` and an empty `DATABASE_PATH`, the database is `vozata.db` in that folder.
    """
    return REPOSITORIES[settings.storage_backend](_at(settings, output_dir))


def build_audio_store(settings: Settings, output_dir: Path | None = None) -> SessionAudio:
    """The audio store matching `build_store` (same `output_dir`)."""
    return AUDIO_STORES[settings.storage_backend](_at(settings, output_dir))


def build_folder_importer(settings: Settings) -> FolderImporter | None:
    """The import of the session folders of `OUTPUT_DIR` into `vozata.db` (phase 33); None
    with `STORAGE_BACKEND=files` (nothing to import into)."""
    repository = build_store(settings)
    audio = build_audio_store(settings)
    if not isinstance(repository, SqliteSessionRepository) or not isinstance(
        audio, SqliteAudioStore
    ):
        return None
    files = FileSessionRepository(SessionStore(settings.output_dir))
    return FolderImporter(
        settings.output_dir,
        files,
        FileAudioStore(files.store, settings.sample_rate),
        repository,
        audio,
        settings.sample_rate,
    )


def build_bundle_importer(settings: Settings) -> BundleImporter:
    """Meeting ZIPs (phase 39) into the configured storage backend."""
    repository = build_store(settings)
    audio = build_audio_store(settings)
    if isinstance(repository, SqliteSessionRepository) and isinstance(audio, SqliteAudioStore):
        return SqliteBundleImporter(repository, audio, settings.sample_rate)
    if not isinstance(repository, FileSessionRepository) or not isinstance(audio, FileAudioStore):
        raise TypeError(f"no meeting import for {type(repository).__name__}")
    return FileBundleImporter(repository, audio, MIXERS[settings.mix_mode]())


def build_audio_importer(
    settings_file: SettingsFile,
    repository: SessionRepository,
    audio: SessionAudio,
    env_file: Path | None = None,
) -> AudioFileImporter | None:
    """Audio files recorded elsewhere (phase 60) into the configured storage backend, with the
    current settings and glossary of a new recording; None when the store cannot take them."""
    if not isinstance(audio, ImportableAudio):
        return None
    settings = settings_file.current
    return AudioFileImporter(
        repository,
        audio,
        PyAvDecoder(settings.sample_rate),
        lambda: settings_file.current,
        MIXERS[settings.mix_mode](),
        vocabulary=lambda: session_vocabulary(settings_file.current, (), env_file),
    )


def build_migration_job(
    settings: Settings, manager: SessionManager, broadcaster: EventBroadcaster, localizer: Localizer
) -> MigrationJob | None:
    """The folder import as a background job of `serve`: it waits while a session is busy and,
    when it imported interrupted recordings, offers to recover them (`recovery_available`)."""
    importer = build_folder_importer(settings)
    if importer is None:
        return None

    def offer_recovery() -> None:
        interrupted = manager.interrupted_sessions()
        if interrupted:
            broadcaster.publish("recovery_available", None, {"session_ids": interrupted})

    return MigrationJob(
        importer, broadcaster, localizer, should_pause=lambda: manager.busy, on_done=offer_recovery
    )


def build_search_index(settings: Settings) -> SqliteSearch | SearchIndex:
    """`segments_fts` in the database (`sqlite`) or `OUTPUT_DIR/index.db` (`files`)."""
    return SEARCHES[settings.storage_backend](settings)


def open_session_folder(settings: Settings, session_dir: Path) -> SessionFolder:
    """A session folder named on the command line (`minutes`, `diarize`), in the storage of
    its parent folder."""
    path = session_dir.resolve()
    if settings.storage_backend is StorageBackend.FILES:
        return open_files_folder(path, settings.sample_rate)
    at = _at(settings, path.parent)
    database = at.database_file.resolve()
    return SessionFolder(path, build_store(at), build_audio_store(at), database, database)


def vocabulary_path(settings: Settings, env_file: Path | None = None) -> Path:
    """`VOCABULARY_FILE`, else `vocabulary.txt` next to the `.env` file (phase 19)."""
    if settings.vocabulary_file is not None:
        return settings.vocabulary_file
    return (env_file or Path(".env")).parent / DEFAULT_VOCABULARY_FILE


def voice_commands_path(settings: Settings, env_file: Path | None = None) -> Path:
    """`VOICE_COMMANDS_FILE`, else `voice_commands.json` next to the `.env` file (phase 50)."""
    if settings.voice_commands_file is not None:
        return settings.voice_commands_file
    return (env_file or Path(".env")).parent / DEFAULT_VOICE_COMMANDS_FILE


def build_command_matcher(
    settings: Settings, env_file: Path | None = None
) -> CommandMatcher | None:
    """The voice commands of `VOICE_COMMANDS_FILE` after `WAKE_WORD` (phase 50); None when off."""
    if not settings.voice_commands_enabled:
        return None
    store = VoiceCommandStore(voice_commands_path(settings, env_file), build_localizer(settings))
    return CommandMatcher(settings.wake_word, store.read())


def command_filter(settings: Settings) -> Callable[[TranscriptSegment], bool] | None:
    """Phase 50: the segments addressed to VozAta, left out of the minutes and action items."""
    matcher = build_command_matcher(settings)
    return None if matcher is None else (lambda segment: matcher.addressed(segment.text))


def session_vocabulary(
    settings: Settings, session_terms: Sequence[str], env_file: Path | None = None
) -> list[str]:
    """The session terms, then the glossary; an unreadable glossary is logged and skipped."""
    try:
        glossary = VocabularyStore(vocabulary_path(settings, env_file)).read()
    except (OSError, UnicodeDecodeError) as error:
        _log.warning("Reading the vocabulary file failed: %s", error)
        glossary = []
    return merge_terms(session_terms, glossary)


def build_minutes_generator(
    settings: Settings, localizer: Localizer | None = None, template: str | None = None
) -> MinutesGenerator:
    """Minutes with `template` (default: `MINUTES_TEMPLATE`) in `APP_LANGUAGE`.

    Raises `UnknownTemplateError` for an id that is not bundled.
    """
    factory = _provider(LANGUAGE_MODELS, "LLM_PROVIDER", settings.llm_provider)
    template_id = template or settings.minutes_template
    localized = MINUTES_TEMPLATES.get(template_id).localized(settings.app_language)
    return MinutesGenerator(
        factory(settings),
        localizer or build_localizer(settings),
        settings.llm_max_chars,
        localized,
        exclude=command_filter(settings),
    )


def build_action_item_extractor(
    settings: Settings, localizer: Localizer | None = None
) -> ActionItemExtractor:
    """Action items in `APP_LANGUAGE` from the `LLM_PROVIDER` model (phase 23)."""
    llm = _provider(LANGUAGE_MODELS, "LLM_PROVIDER", settings.llm_provider)(settings)
    return ActionItemExtractor(
        llm,
        localizer or build_localizer(settings),
        settings.llm_max_chars,
        exclude=command_filter(settings),
    )


def build_answerer(
    settings: Settings, store: SessionRepository, search_index: TranscriptSearch | None
) -> MeetingAnswerer:
    """Answers about the meetings (phase 24) in `APP_LANGUAGE`, within `LLM_MAX_CHARS`."""
    llm = _provider(LANGUAGE_MODELS, "LLM_PROVIDER", settings.llm_provider)(settings)
    localizer = build_localizer(settings)
    labeler = build_labeler(settings, localizer)
    retriever = Retriever(store, search_index, labeler, localizer, settings.llm_max_chars)
    return MeetingAnswerer(llm, retriever, localizer)


def task_targets(settings: Settings) -> list[str]:
    """The configured task export targets, in registry order (phase 23)."""
    return [name for name, target in TASK_EXPORTERS.items() if target.configured(settings)]


def build_task_exporter(settings: Settings, target: str) -> TaskExporter | None:
    """The exporter for `target`; None when it is unknown or not configured."""
    entry = TASK_EXPORTERS.get(target)
    if entry is None or not entry.configured(settings):
        return None
    return entry.build(settings)


def build_diarizer_factory(
    settings: Settings,
    downloader: ModelDownloader | None = None,
    notices: FallbackNotices | None = None,
) -> Callable[[], Diarizer] | None:
    """The configured diarizer, built only when a session needs it; None when disabled.
    `downloader` (default: the CLI's) fetches its model; the same holds for the factories
    below."""
    if not settings.diarization_enabled:
        return None
    _provider(DIARIZERS, "DIARIZATION_PROVIDER", settings.diarization_provider)  # fail fast
    return functools.partial(build_diarizer, settings, downloader, notices)


def build_diarizer(
    settings: Settings,
    downloader: ModelDownloader | None = None,
    notices: FallbackNotices | None = None,
) -> Diarizer:
    """The `DIARIZATION_PROVIDER` diarizer, whether or not `DIARIZATION_ENABLED` is set; a
    fallback from the worker is told through `notices` (phase 45)."""
    if settings.diarization_provider == WORKER:
        return build_worker_diarizer(settings, _downloader(settings, downloader), notices)
    factory = _provider(DIARIZERS, "DIARIZATION_PROVIDER", settings.diarization_provider)
    return factory(settings, _downloader(settings, downloader))


def build_embedder_factory(
    settings: Settings,
    downloader: ModelDownloader | None = None,
    notices: FallbackNotices | None = None,
) -> Callable[[], SpeakerEmbedder] | None:
    """The live speaker embedder (`DIARIZATION_PROVIDER`), built on the live worker's thread;
    None unless `LIVE_DIARIZATION_ENABLED`."""
    if not settings.live_diarization_enabled:
        return None
    factory = _provider(EMBEDDERS, "DIARIZATION_PROVIDER", settings.diarization_provider)
    if settings.diarization_provider == WORKER:
        return functools.partial(
            build_worker_embedder, settings, _downloader(settings, downloader), notices
        )
    return functools.partial(factory, settings, _downloader(settings, downloader))


def build_translator_factory(
    settings: Settings,
    translate_to: TranslationTarget | None = None,
    downloader: ModelDownloader | None = None,
    notices: FallbackNotices | None = None,
) -> tuple[str | None, Callable[[], Translator] | None]:
    """The live translation target and translator factory (phase 29); `(None, None)` when off.

    `translate_to` (the Start screen choice) overrides `TRANSLATE_TO`. The translator itself is
    built by the translation worker on its own thread, so a slow model load never delays capture.
    """
    target = translate_to or settings.translate_to
    if target is TranslationTarget.OFF:
        return None, None
    factory = _provider(TRANSLATORS, "TRANSLATION_PROVIDER", settings.translation_provider)
    if settings.translation_provider == WORKER:  # phase 46: a fallback is told through `notices`
        return target.value, functools.partial(
            build_worker_translator, settings, _downloader(settings, downloader), notices
        )
    return target.value, functools.partial(factory, settings, _downloader(settings, downloader))


def build_session(
    settings: Settings,
    observer: SessionObserver,
    *,
    language: ConversationLanguage | None = None,
    mic_device: int | None = None,
    system_device: int | None = None,
    shared: SharedTranscriber | None = None,
    template: str | None = None,
    vocabulary: Sequence[str] = (),
    env_file: Path | None = None,
    translate_to: TranslationTarget | None = None,
    title: str | None = None,
    gate: GpuGate | None = None,
    gpu_usage: GpuUsage | None = None,
    live_models: LiveModelTurn | None = None,
    live_transcription: bool | None = None,
    downloader: ModelDownloader | None = None,
    worker_moved: Callable[[str], None] = lambda url: None,
    voice_dispatch: VoiceDispatch | None = None,
    attach: RecordingAttach | None = None,
    generate_minutes: bool | None = None,
    minutes_not_ready: bool = False,
) -> RecordingSession:
    """A ready-to-start session; no stream is opened and no folder created until `start()`.

    With `attach` (phase 61) the session opens no device: it follows that recording of the
    recorder process from its files (from the first frame), on the recording's timeline, and is
    created on the recording's start time (so it gets the recording's id).

    Devices default to the WASAPI default microphone and the default output's loopback. Every
    PortAudio call runs on one `PortAudioThread`, closed by the session when capture ends. With a
    `shared` transcriber (`WHISPER_KEEP_LOADED`) the model stays loaded after the session unless
    minutes follow (VRAM rule). `template` (default `MINUTES_TEMPLATE`) is the minutes template,
    stored in `session.json` even when minutes are off. `vocabulary` (this meeting's terms) is
    merged with the glossary file (`vocabulary_path(settings, env_file)`), session terms first.
    `translate_to` (default `TRANSLATE_TO`) is the live translation language (phase 29); `title`
    (normalized, phase 35) is stored in the metadata. With a `gate` (`serve`), the session holds
    its live GPU priority while recording when `gpu_usage` says its speech or speaker model runs on
    the local GPU (phase 40); with `live_models` its models load only once the previous
    session's abandoned pipeline closed. `live_transcription` (default `LIVE_TRANSCRIPTION`,
    phase 41) is the per-recording option; it is stored in `session.json`. `downloader` (default:
    the CLI's) fetches the models that are not cached yet (phase 42). A paired worker found at a
    new address is used and `worker_moved` gets that address (phase 47). With `voice_dispatch`
    and `VOICE_COMMANDS_ENABLED`, commands heard in the microphone go to it (phase 50) and the wake
    word leads the vocabulary (Whisper hints).
    """
    _provider(TRANSCRIBERS, "STT_PROVIDER", settings.stt_provider)  # fail before any device opens
    matcher = build_command_matcher(settings, env_file) if voice_dispatch is not None else None
    downloader = _downloader(settings, downloader)
    localizer = build_localizer(settings)

    def before_fallback(task: str) -> None:
        if task == "speech":  # the local Whisper loads next: hold the GPU like a local session
            session.hold_speech_fallback()

    notices = ObserverNotices(observer, localizer, before=before_fallback)
    if settings.stt_provider == WORKER:
        shared = None  # the kept Whisper is this PC's; the worker keeps its own
    template = template or settings.minutes_template
    MINUTES_TEMPLATES.get(template)  # an unknown template fails before any device is opened
    minutes = (
        build_minutes_generator(settings, localizer, template)
        if settings.generate_minutes
        else None
    )
    diarizer_factory = build_diarizer_factory(settings, downloader, notices)
    translation_target, translator_factory = build_translator_factory(
        settings, translate_to, downloader, notices
    )
    if attach is not None:
        sources, device_names, clock, release = _attached_capture(settings, attach)
    else:
        sources, device_names, clock, release = _device_capture(
            settings, localizer, mic_device, system_device
        )
    components = SessionComponents(
        sources=sources,
        device_names=device_names,
        clock=clock,
        transcriber_factory=(
            (
                lambda: build_transcriber(
                    settings, downloader, notices, worker_relocator(worker_moved)
                )
            )
            if shared is None
            else functools.partial(shared.lease, keep=minutes is None and diarizer_factory is None)
        ),
        mixer=MIXERS[settings.mix_mode](),
        minutes=minutes,
        localizer=localizer,
        labeler=build_labeler(settings, localizer),
        release=release,
        chunker_factory=functools.partial(CHUNKERS[settings.chunk_mode], settings),
        diarizer_factory=diarizer_factory,
        search_index=build_search_index(settings),
        minutes_template=template,
        vocabulary=tuple(
            merge_terms(
                [settings.wake_word] if matcher is not None else [],
                session_vocabulary(settings, vocabulary, env_file),
            )
        ),
        action_items=build_action_item_extractor(settings, localizer)
        if minutes is not None and settings.extract_action_items
        else None,
        embedder_factory=build_embedder_factory(settings, downloader, notices),
        translate_to=translation_target,
        translator_factory=translator_factory,
        voice_commands=(
            (
                lambda sid: VoiceCommandSink(
                    matcher,
                    lambda cmd, at: voice_dispatch(sid, cmd, at),
                    on_repeat=lambda cmd, at: voice_dispatch.repeated(sid, cmd, at),
                )
            )
            if matcher is not None and voice_dispatch is not None
            else None
        ),
        title=title,
        gate=gate,
        gpu_usage=gpu_usage,
        live_models=live_models,
        live_transcription=settings.live_transcription
        if live_transcription is None
        else live_transcription,
        started_at=attach.started_at if attach is not None else None,
        recorder_id=attach.recording_id if attach is not None else None,
        recorder_folder=attach.folder if attach is not None else None,
        generate_minutes=generate_minutes,
        minutes_not_ready=minutes_not_ready,
        translators=lambda target: build_translator_factory(
            settings, TranslationTarget(target), downloader, notices
        ),
        vocabulary_for=lambda terms: tuple(
            merge_terms(
                [settings.wake_word] if matcher is not None else [],
                session_vocabulary(settings, terms, env_file),
            )
        ),
    )
    session = RecordingSession(
        settings,
        build_store(settings),
        build_audio_store(settings),
        components,
        observer,
        language or settings.transcription_language,
    )
    return session


Capture = tuple[Mapping[Channel, AudioSource], dict[Channel, str], Any, Callable[[], None]]


def _device_capture(
    settings: Settings,
    localizer: Localizer,
    mic_device: int | None,
    system_device: int | None,
) -> Capture:
    """The session opens the devices itself, on one `PortAudioThread` (closed by `release`)."""
    try:
        audio = PortAudioThread()
    except TimeoutError:
        message = localizer.t("errors.session.audio_unavailable")
        raise SessionStartError("audio_unavailable", message) from None
    try:
        devices = resolve_devices(audio.call, audio.pa, mic_device, system_device)
    except BaseException:
        audio.close()
        raise
    clock = SessionClock()
    sources = {
        channel: WasapiSource(
            device, clock, settings.sample_rate, pa=audio.pa, call_audio=audio.call
        )
        for channel, device in devices.items()
    }
    return sources, {c: d.name for c, d in devices.items()}, clock, audio.close


def _attached_capture(settings: Settings, attach: RecordingAttach) -> Capture:
    """The recorder process captures; the session follows its files (phase 61)."""
    sources = {
        channel: TailingFileSource(attach.folder, channel, settings.sample_rate)
        for channel in (Channel.MIC, Channel.SYSTEM)
    }
    return sources, dict(attach.device_names), RecorderClock(attach.started_at), lambda: None


class _CaptureOver:
    """The clock of a recovered session: capture ended with the crash (phase 17)."""

    def start(self) -> None:
        pass

    def now(self) -> float:
        return 0.0


def _no_transcriber() -> Transcriber:
    raise RuntimeError("A recovered session is not transcribed again")


def _stored_components(
    settings: Settings,
    store: SessionRepository,
    session_id: str,
    models: Collection[StepKind] | None = None,
    downloader: ModelDownloader | None = None,
    notices: FallbackNotices | None = None,
) -> tuple[SessionComponents, dict[str, Any]]:
    """The stop-step components of a stored session, and its metadata.

    Nothing is captured or transcribed; the minutes template, glossary and mix mode come from
    the session's metadata, so the result matches what its own stop would have produced. The
    search index is the one of `OUTPUT_DIR`, used only when the session lives there. `models`
    names the steps whose model is built (`diarize`: the diarizer, `minutes`: the minutes
    generator, `action_items`: the extractor; each its own language model client); None builds
    every configured one, an empty collection none (phase 40: one step per attempt).
    """
    wanted = set(StepKind) if models is None else set(models)
    meta = store.read_meta(session_id)
    localizer = build_localizer(settings)
    template = stored_template(meta) or settings.minutes_template
    minutes = (
        build_minutes_generator(settings, localizer, template)
        if settings.generate_minutes and StepKind.MINUTES in wanted
        else None
    )
    extract = settings.generate_minutes and settings.extract_action_items
    recorded = meta.get("settings")
    mix_value = recorded.get("MIX_MODE") if isinstance(recorded, dict) else None
    mix_mode = MixMode(mix_value) if mix_value in set(MixMode) else settings.mix_mode
    folder = store.folder(session_id)
    in_output_dir = folder is None or folder.parent.resolve() == settings.output_dir.resolve()
    components = SessionComponents(
        sources={},
        device_names={},
        clock=_CaptureOver(),
        transcriber_factory=_no_transcriber,
        mixer=MIXERS[mix_mode](),
        minutes=minutes,
        localizer=localizer,
        labeler=build_labeler(settings, localizer),
        diarizer_factory=build_diarizer_factory(settings, downloader, notices)
        if StepKind.DIARIZE in wanted
        else None,
        search_index=build_search_index(settings) if in_output_dir else None,
        minutes_template=template,
        vocabulary=tuple(stored_vocabulary(meta)),
        action_items=build_action_item_extractor(settings, localizer)
        if extract and StepKind.ACTION_ITEMS in wanted
        else None,
    )
    return components, meta


def build_finisher(
    settings: Settings,
    store: SessionRepository,
    audio: SessionAudio,
    observer: SessionObserver,
    session_id: str,
    models: Collection[StepKind] | None = None,
    downloader: ModelDownloader | None = None,
) -> SessionFinisher:
    """The stop steps of a stored session (phase 40), with the components of its metadata.

    The title is read from `session.json` each time the minutes are written, so a rename made
    while the session waits for its turn is used. `models` limits the models built to those of
    the named steps (None: all; empty: none, so only `mix`, `index` and `ended` do anything);
    `SessionFinisher.close()` closes the language model clients built; the diarizer gets its model
    through `downloader` (default: the CLI's).
    """
    notices = ObserverNotices(observer, build_localizer(settings))  # phase 45: speakers fallback
    components, meta = _stored_components(settings, store, session_id, models, downloader, notices)
    language = ConversationLanguage(meta.get("language", ConversationLanguage.AUTO.value))
    return SessionFinisher(
        settings,
        store,
        audio,
        components,
        observer,
        session_id,
        LanguageLock(language, lambda detected: None),
        lambda: stored_title(store.read_meta(session_id)),
    )


def build_recovery(
    settings: Settings,
    output_dir: Path | None = None,
    *,
    store: SessionRepository | None = None,
    audio: SessionAudio | None = None,
    stale_after: float = 0.0,
) -> SessionRecovery:
    """Crash recovery over `store` / `audio` (default: those of `output_dir`, else `OUTPUT_DIR`):
    finds `interrupted` sessions and repairs their files; their processing job finishes them.
    `stale_after` > 0 leaves alone sessions with a recent heartbeat (CLI)."""
    store = store or build_store(settings, output_dir)
    audio = audio or build_audio_store(settings, output_dir)
    repairs = [part for part in (audio, store) if isinstance(part, RecoverableStore)]
    return SessionRecovery(store, repairs, stale_after)


def cli_stale_after(settings: Settings) -> float:
    """How old a heartbeat must be before the CLI treats a session as interrupted (phase 17)."""
    return 2 * settings.autosave_seconds + 5


def hf_hub_cache() -> Path:
    """Where Hugging Face models (Whisper, pyannote) are downloaded (`HF_HOME` / `HF_HUB_CACHE`)."""
    try:
        from huggingface_hub import constants
    except ImportError:  # pragma: no cover - installed with faster-whisper
        return Path.home() / ".cache" / "huggingface" / "hub"
    return Path(constants.HF_HUB_CACHE)


def build_setting_options(
    settings_now: Callable[[], Settings], gpu_available: Callable[[], bool]
) -> SettingsOptions:
    """The Config page lists (phase 38): registry keys, cached models, Ollama's pulled models."""
    providers = {
        "stt_providers": list(TRANSCRIBERS),
        "llm_providers": list(LANGUAGE_MODELS),
        "diarization_providers": list(DIARIZERS),
        "translation_providers": list(TRANSLATORS),
    }
    return SettingsOptions(
        providers, hf_hub_cache(), lambda: settings_now().ollama_url, gpu_available
    )


def build_meeting_detector(
    settings: Callable[[], Settings],
    recording: Callable[[], bool],
    broadcaster: EventBroadcaster,
    monitor: AudioSessionMonitor | None = None,
) -> MeetingDetector | None:
    """Phase 54: `meeting_detected {app, name}` when a meeting app is in a call and nothing
    records. Windows only (its audio session API); None elsewhere."""
    if monitor is None:
        if sys.platform != "win32":
            return None
        from vozata.audio.sessions import WindowsAudioSessions

        monitor = WindowsAudioSessions()

    def publish(app: str, name: str) -> None:
        broadcaster.publish("meeting_detected", None, {"app": app, "name": name})

    return MeetingDetector(monitor, settings, recording, publish)


def build_api_container(settings: Settings, env_file: Path | None = None) -> ApiContainer:
    """Everything `api.app.create_app` needs, wired with the real providers.

    Sessions, minutes jobs and the language-model check read the current settings, so keys saved
    through `PUT /settings` apply from the next session; the others need an engine restart.
    """
    localizer = build_localizer(settings)
    labeler = build_labeler(settings, localizer)
    store = build_store(settings)
    audio = build_audio_store(settings)
    clean_audio_cache(settings)
    broadcaster = EventBroadcaster()
    downloads = build_downloads(broadcaster)  # phase 42: one bar for every model download
    downloader = HubDownloader(downloads, settings.hf_hub_offline)
    env_file = env_file or Path(".env")
    settings_file = SettingsFile(env_file, settings)
    shared = None
    if settings.whisper_keep_loaded and settings.stt_provider != WORKER:
        transcriber = _provider(TRANSCRIBERS, "STT_PROVIDER", settings.stt_provider)
        shared = SharedTranscriber(lambda: transcriber(settings, downloader))
    gpu_info = functools.cache(query_gpu)  # the GPU does not change while running
    gate = GpuGate()  # phase 40: live recordings pre-empt the queue's GPU steps
    live_models = LiveModelTurn()  # a new recording loads its models once the last one closed

    def usage(current: Settings) -> GpuUsage:
        return gpu_usage(current, gpu_info().available)

    def publish_processing(state: ProcessingState) -> None:
        broadcaster.publish("processing", state.session_id, state.to_payload())

    queue = ProcessingQueue(gate, publish_processing)
    queue.start()

    def worker_moved(url: str) -> None:
        """Phase 47: the paired worker answered at a new address; keep it for the next time."""
        try:
            settings_file.update({"WORKER_URL": url})
        except SettingsWriteError:
            _log.warning("Could not save the worker's new address %s", url)

    def job_factory(session_id: str, repair: bool, closed: threading.Event | None) -> ProcessingJob:
        current = settings_file.current
        from vozata.bootstrap_processing import build_processing_job  # imports this module

        observer = session_observer(broadcaster, labeler, session_id)
        return build_processing_job(
            current,
            store,
            audio,
            observer,
            session_id,
            repair=repair,
            closed=closed,
            gate_usage=usage(current),
            shared=shared,
            downloader=downloader,
            worker_moved=worker_moved,
            model_ready=llm_reachable,  # phase 64: no minutes, and a marker, when it is down
        )

    def session_factory(observer: SessionObserver, options: StartOptions) -> RecordingSession:
        current = settings_file.current
        return build_session(
            current,
            observer,
            language=options.language,
            mic_device=options.mic_device,
            system_device=options.system_device,
            template=options.template,
            vocabulary=options.vocabulary,
            env_file=env_file,
            shared=shared,
            translate_to=options.translate_to,
            title=options.title,
            gate=gate,
            gpu_usage=usage(current),
            live_models=live_models,
            live_transcription=options.live_transcription,
            downloader=downloader,
            worker_moved=worker_moved,
            voice_dispatch=voice_dispatch,
            attach=options.attach,
            generate_minutes=options.generate_minutes,
            minutes_not_ready=options.minutes_not_ready,
        )

    def llm_reachable() -> bool:
        current = settings_file.current
        model = _provider(LANGUAGE_MODELS, "LLM_PROVIDER", current.llm_provider)(current)
        try:
            return model.is_available()
        finally:
            close = getattr(model, "close", None)
            if close is not None:
                close()

    _provider(LANGUAGE_MODELS, "LLM_PROVIDER", settings.llm_provider)  # fail fast on a bad key
    search_index = build_search_index(settings)
    recovery = build_recovery(settings, store=store, audio=audio)  # 17: sessions not live here
    manager = SessionManager(
        session_factory,
        store,
        broadcaster,
        labeler,
        recovery=recovery,
        queue=queue,
        job_factory=job_factory,
    )
    recorder_link = (
        RecorderLink(
            settings.output_dir,
            manager,
            store,
            HttpRecorderClient(settings.recorder_port),
            check_template=_known_template,
            cleanup=lambda session_id: _ingest(settings, store, audio, session_id),
        )
        if settings.recorder_enabled
        else None
    )

    def free_whisper() -> None:
        """VRAM rule: unload the kept Whisper before the language model loads, unless a recording
        is using it right now (asked under its lease, the unload would still happen when the
        recording ends, dropping a model it keeps loaded). An Ollama on another PC needs no
        VRAM here: Whisper stays loaded."""
        if remote_llm_host(settings_file.current) is not None:
            return
        current = manager.current
        recording = current is not None and current.status in _ACTIVE
        if shared is not None and not recording:
            shared.release()

    def minutes_generator(template: str | None = None) -> MinutesGenerator:
        free_whisper()
        return build_minutes_generator(settings_file.current, None, template)  # current language

    def answerer() -> MeetingAnswerer:
        free_whisper()
        return build_answerer(settings_file.current, store, search_index)  # current language

    def action_item_extractor() -> ActionItemExtractor:
        free_whisper()
        return build_action_item_extractor(settings_file.current)  # current language

    def llm_on_gpu() -> bool:
        return usage(settings_file.current).llm

    def check_priority(current: Settings) -> AbstractContextManager[None]:
        return gate.priority(GpuUser.CHECK) if usage(current).llm else contextlib.nullcontext()

    def index(session_id: str) -> None:
        search_index.index_session(session_id, store.load_transcript(session_id))

    options = build_setting_options(lambda: settings_file.current, lambda: gpu_info().available)
    threading.Thread(
        target=search_index.ensure, args=(store,), name="search-index", daemon=True
    ).start()  # sessions recorded before phase 22 become searchable
    migration = build_migration_job(settings, manager, broadcaster, localizer)  # started by the app
    requests = RequestLog(store, broadcaster)  # phase 59: each meeting's request history
    partial_minutes = PartialMinutesJob(
        minutes_generator,
        store,
        labeler,
        broadcaster,
        localizer,
        gate=gate,
        uses_gpu=llm_on_gpu,
        requests=requests,
    )

    def meeting_so_far() -> MeetingSoFarAnswerer:
        """Phase 50: voice questions, over the whole meeting so far."""
        free_whisper()
        current = settings_file.current
        llm = _provider(LANGUAGE_MODELS, "LLM_PROVIDER", current.llm_provider)(current)
        local = build_localizer(current)
        return MeetingSoFarAnswerer(
            llm,
            store,
            build_labeler(current, local),
            local,
            current.llm_max_chars,
            command_filter(current),
        )

    voice_questions = AskJob(
        meeting_so_far,
        broadcaster,
        localizer,
        gate=gate,
        uses_gpu=llm_on_gpu,
        origin="voice",
        requests=requests,
    )
    voice_dispatch = VoiceCommandDispatcher(
        broadcaster, localizer, partial_minutes, voice_questions, requests=requests
    )

    return ApiContainer(
        settings=settings,
        settings_file=settings_file,
        localizer=localizer,
        labeler=labeler,
        store=store,
        broadcaster=broadcaster,
        manager=manager,
        devices=WasapiCatalog(),
        gpu_info=gpu_info,
        meeting_detector=build_meeting_detector(
            lambda: settings_file.current, lambda: manager.current is not None, broadcaster
        ),
        llm_reachable=llm_reachable,
        regenerate_minutes=MinutesJob(
            store,
            minutes_generator,
            labeler,
            broadcaster,
            localizer,
            queue=queue,
            uses_gpu=llm_on_gpu,
            index=index,
            requests=requests,
        ),
        release_models=shared.release if shared is not None else lambda: None,
        stop_processing=queue.stop,
        exporters={name: build() for name, build in EXPORTERS.items()},
        search_index=search_index,
        vocabulary_file=lambda: vocabulary_path(settings_file.current, env_file),
        voice_commands_file=lambda: voice_commands_path(settings_file.current, env_file),
        ask=AskJob(
            answerer, broadcaster, localizer, gate=gate, uses_gpu=llm_on_gpu, requests=requests
        ),
        partial_minutes=partial_minutes,
        requests=requests,
        extract_action_items=ActionItemsJob(
            store,
            action_item_extractor,
            labeler,
            broadcaster,
            localizer,
            queue=queue,
            uses_gpu=llm_on_gpu,
            index=index,
            requests=requests,
        ),
        task_targets=lambda: task_targets(settings_file.current),
        task_exporter=lambda target: build_task_exporter(settings_file.current, target),
        storage=storage_info(settings),
        audio=audio,
        audio_cache=audio.cache if isinstance(audio, SqliteAudioStore) else None,
        migration=migration,
        bundle_importer=build_bundle_importer(settings),
        audio_importer=build_audio_importer(settings_file, store, audio, env_file),
        setting_options=options.collect,
        connection_check=ConnectionChecks(
            (DIARIZATION_MODEL, EMBEDDING_MODEL),
            priority=check_priority,
            anthropic_probe=anthropic_probe_status,  # phase 53
        ).run,
        downloads=downloads,
        worker_status=lambda current: worker_status(current.worker_url or "", current.worker_token),
        discover_workers=lambda current: discover_workers(
            current.worker_discovery_port, lan_addresses()
        ),
        recorder_link=recorder_link,
        sources=build_session_sources(settings, store, audio, manager),
    )


def build_session_sources(
    settings: Settings, store: SessionRepository, audio: SessionAudio, manager: SessionManager
) -> SessionSources | None:
    """The meetings' kept audio sources (phase 66); None when the store cannot take a remix."""
    if not isinstance(audio, PcmImport):
        return None
    return SessionSources(
        SourceArchive(settings.output_dir),
        store,
        audio,
        manager,
        settings.sample_rate,
        settings.sources_keep_days,
    )


def _ingest(
    settings: Settings, store: SessionRepository, audio: SessionAudio, session_id: str
) -> bool:
    from vozata.bootstrap_processing import ingest_recording  # imports this module

    return ingest_recording(settings, store, audio, session_id)


def _known_template(template: str) -> bool:
    try:
        MINUTES_TEMPLATES.get(template)
    except UnknownTemplateError:
        return False
    return True
