"""Composition root (Uncle Bob's "Main"): the only module that knows every concrete class and the DI framework.

Everything else receives its collaborators through constructors and never imports dishka.
"""

from collections.abc import Iterator

from dishka import Container, Provider, Scope, make_container, provide
from google.adk.apps import App
from google.adk.models import BaseLlm, FallbackModel, Gemini
from google.adk.runners import Runner
from google.adk.sessions import BaseSessionService
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.cloud import bigquery
from google.genai import types

from retail_agent.agent.analysis_tools import AnalysisTools
from retail_agent.agent.analyst import build_analyst_app
from retail_agent.agent.chat import AnalystChat
from retail_agent.agent.inspection import TurnInspector
from retail_agent.agent.instruction import AnalystInstruction
from retail_agent.agent.report_tools import ReportTools
from retail_agent.agent.turn import turn_config
from retail_agent.config import Settings
from retail_agent.domain.catalog import DataCatalog
from retail_agent.domain.query_service import QueryLimits, QueryService
from retail_agent.domain.report_library import ReportLibrary, ReportStore
from retail_agent.domain.result_sanitizer import ResultSanitizer
from retail_agent.domain.sql_policy import SqlPolicy
from retail_agent.domain.thelook import THELOOK_CATALOG
from retail_agent.domain.trace import TraceReader
from retail_agent.domain.turn_metrics import MetricsStore
from retail_agent.domain.user_directory import UserDirectory
from retail_agent.domain.warehouse import Warehouse
from retail_agent.infra.bigquery_warehouse import BigQueryWarehouse
from retail_agent.infra.sqlite_metrics_store import SqliteMetricsStore
from retail_agent.infra.sqlite_report_store import SqliteReportStore
from retail_agent.infra.toml_user_directory import TomlUserDirectory
from retail_agent.infra.tracing import SqliteTraceReader, enable_local_tracing

JOB_LABELS = {"app": "retail-data-agent"}
TRACES_FILE = "traces.db"


class AppProvider(Provider):
    scope = Scope.APP

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self._settings = settings

    @provide
    def settings(self) -> Settings:
        return self._settings

    @provide
    def catalog(self) -> DataCatalog:
        return THELOOK_CATALOG

    @provide
    def bigquery_client(self, settings: Settings) -> Iterator[bigquery.Client]:
        client = bigquery.Client(project=settings.google_cloud_project)
        yield client
        client.close()  # type: ignore[no-untyped-call]  # google-cloud-bigquery leaves Client.close untyped

    @provide
    def warehouse(self, client: bigquery.Client, settings: Settings) -> Warehouse:
        return BigQueryWarehouse(
            client,
            max_bytes_billed=settings.max_scan_bytes,
            timeout_seconds=settings.query_timeout_seconds,
            labels=JOB_LABELS,
        )

    @provide
    def user_directory(self, settings: Settings) -> UserDirectory:
        return TomlUserDirectory(settings.users_file)

    @provide
    def query_limits(self, settings: Settings) -> QueryLimits:
        return QueryLimits(max_scan_bytes=settings.max_scan_bytes, max_rows=settings.max_result_rows)

    sql_policy = provide(SqlPolicy)
    result_sanitizer = provide(ResultSanitizer)
    query_service = provide(QueryService)
    analysis_tools = provide(AnalysisTools)
    report_tools = provide(ReportTools)

    @provide
    def report_store(self, settings: Settings) -> ReportStore:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        return SqliteReportStore(settings.data_dir / "reports.db")

    @provide
    def report_library(self, store: ReportStore) -> ReportLibrary:
        return ReportLibrary(store)

    @provide
    def instruction(self, catalog: DataCatalog, settings: Settings) -> AnalystInstruction:
        return AnalystInstruction(catalog, max_rows=settings.max_result_rows)

    @provide
    def model(self, settings: Settings) -> BaseLlm:
        retry = types.HttpRetryOptions(attempts=settings.model_http_attempts)
        return FallbackModel(
            models=[
                Gemini(model=settings.primary_model, retry_options=retry),
                Gemini(model=settings.fallback_model, retry_options=retry),
            ]
        )

    @provide
    def app(
        self,
        model: BaseLlm,
        instruction: AnalystInstruction,
        tools: AnalysisTools,
        report_tools: ReportTools,
        settings: Settings,
    ) -> App:
        return build_analyst_app(
            model,
            instruction,
            tools,
            report_tools,
            max_tool_retries=settings.max_tool_retries,
            max_llm_calls=settings.max_llm_calls_per_turn,
            thinking_level=settings.thinking_level,
            show_thoughts=settings.show_thoughts,
        )

    @provide
    def session_service(self, settings: Settings) -> BaseSessionService:
        """Local SQLite sessions; production uses Cloud SQL or Vertex AI Sessions (docs/HLD.md section 8, item 2)."""
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        return SqliteSessionService(db_path=str(settings.data_dir / "sessions.db"))

    @provide
    def runner(self, app: App, session_service: BaseSessionService) -> Runner:
        return Runner(app=app, session_service=session_service)

    @provide
    def metrics_store(self, settings: Settings) -> MetricsStore:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        return SqliteMetricsStore(settings.data_dir / "metrics.db")

    @provide
    def trace_reader(self, settings: Settings) -> TraceReader:
        return SqliteTraceReader(settings.data_dir / TRACES_FILE)

    turn_inspector = provide(TurnInspector)

    @provide
    def analyst_chat(
        self, runner: Runner, directory: UserDirectory, metrics: MetricsStore, settings: Settings
    ) -> AnalystChat:
        return AnalystChat(
            runner,
            directory,
            metrics,
            turn_config(settings.max_llm_calls_per_turn, capture_content=settings.trace_content),
            primary_model=settings.primary_model,
        )


def build_container(settings: Settings) -> Container:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    enable_local_tracing(settings.data_dir / TRACES_FILE)
    return make_container(AppProvider(settings))
