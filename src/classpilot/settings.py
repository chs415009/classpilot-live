"""Load config/settings.yaml, with env var and per-run overrides."""

import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SETTINGS_PATH = PROJECT_ROOT / "config" / "settings.yaml"


class PollSettings(BaseModel):
    # Defaults that prep writes into the manifest `params`; the live poll rule reads
    # the manifest, so a lesson keeps the values it was generated with.
    min_responses: int = 5
    wrong_ratio_threshold: float = 0.60
    poll_answer_seconds: int = 60


class QuestionSettings(BaseModel):
    confidence_threshold: float = 0.70
    retrieval_top_k: int = 3
    # Stage 9: a Guardian claim with no chunk passes if this share of its content words
    # is in one retrieved chunk (no extra negation); None turns the word check off.
    guardian_rescue_coverage: float | None = 0.8
    # Stage 12: the Guardian gets its own timeout, capped by what is left of the
    # per-question deadline (the agent answers within about deadline_seconds, Q-19).
    guardian_timeout_seconds: float = 15
    deadline_seconds: float = 30
    # Stage 12: the Analyst sees the retrieved chunks, each cut to this many characters.
    analyst_chunk_chars: int = 600
    # Stage 12: a malformed reply is asked again (not timeouts), while at least
    # min_retry_seconds of the deadline are left.
    malformed_retries: int = 1
    min_retry_seconds: float = 5
    # Stage 13: after a Guardian fail, the Responder rewrites its answer once without the
    # unsupported claims and the Guardian checks it again, while at least
    # repair_min_seconds of the deadline are left. Code still makes the decision.
    guardian_repair: bool = False
    repair_min_seconds: float = 12
    # A repaired answer is kept only if every claim the Guardian lists for it has at
    # least this share of its content words in one retrieved chunk (code check, no extra
    # negation; Stage 13 batch 3: second tries let 3 inferred answers through). None: off.
    repair_min_word_share: float | None = 0.5


class LLMSettings(BaseModel):
    model: str | None = None
    timeout_seconds: float = 10
    compiled_program: str | None = None  # id of compiled/<id>.json; None: uncompiled


class ImagePageSettings(BaseModel):
    # Areas are fractions of the page, after removing objects every page shares
    # (template drawings, logos). Stage 1: image area >= 0.10 found the image slides.
    image_area: float = 0.10  # >= this -> image
    drawing_area: float = 0.30  # >= this -> image (diagrams made of shapes)
    unsure_image_area: float = 0.02  # >= this -> unsure
    unsure_drawing_area: float = 0.10  # >= this -> unsure
    min_text_chars: int = 10  # fewer text-layer chars -> unsure (maybe text as outlines)


class ParseSettings(BaseModel):
    # Local conversion (prep/convert.py). LibreOffice runs in Docker, never on the host.
    libreoffice_image: str = "classpilot-libreoffice:1"
    libreoffice_timeout_seconds: float = 180
    render_scale: float = 2.0  # 144 dpi
    min_render_scale: float = 0.5
    png_max_bytes: int = 3_750_000  # Cortex image limit for Claude models is 3.75 MB
    # Alignment: share of a slide's python-pptx words found on its PDF page.
    alignment_min_overlap: float = 0.6
    alignment_min_words: int = 3  # slides with fewer words are not compared
    image_page: ImagePageSettings = ImagePageSettings()
    # Snowflake step (Stage 5): vision for image/unsure pages, AI_PARSE_DOCUMENT for
    # references. Timeouts are STATEMENT_TIMEOUT_IN_SECONDS (server-side cancel).
    vision_model: str = "claude-haiku-4-5"
    vision_max_tokens: int = 800
    vision_timeout_seconds: int = 60
    parse_timeout_seconds: int = 300
    # Cortex Search: at most 512 tokens per chunk (default embedding model), ~4 chars each.
    chunk_max_chars: int = 1500


class ObjectNames(BaseModel):
    # Snowflake object names of the parse layer (IMPLEMENTATION_NOTES 4.4, Q-17).
    # Role, warehouse, database, and schema come from .env.
    raw_stage: str = "RAW_MATERIALS"
    raw_files: str = "RAW_FILES"
    parsed_pages: str = "PARSED_PAGES"
    chunks: str = "LESSON_CHUNKS_V2"
    search_service: str = "LESSON_SEARCH_V2"


class PrepSettings(BaseModel):
    # Generation and the prep-time Guardian (Stage 6, IMPLEMENTATION_NOTES 5 and 7.4).
    poll_count: int = 5  # at most this many polls; fewer are accepted
    max_retries: int = 1  # retries with Guardian feedback before the fallback
    malformed_retries: int = 1  # same call again after an unparseable reply (not timeouts)
    max_framing_claims: int = 2  # content-free transition/motivation sentences allowed
    rescue_coverage: float = 0.8  # claim words in a given chunk that pass a Guardian miss
    model: str | None = None  # Cortex model for generation; None: llm.model
    compiled_program: str | None = None  # compiled/<id>.json for prep tasks; None: uncompiled
    llm_timeout_seconds: float = 60  # per call; prep is not time-critical
    max_tokens: int = 1500
    retrieval_top_k: int = 4  # extra chunks retrieved per generated item
    retrieval_search_k: int = 12  # search depth when reference chunks are required
    script_reference_chunks: int = 2  # at least this many reference chunks per script
    fallback_segment_slides: int = 3  # slides per segment when the Segmenter fails
    fallback_script: str = "Please look at the slide on screen."
    # Stage 13 strategies (all off by default: the Stage 12 behavior).
    # Retries per item kind; None: max_retries.
    script_max_retries: int | None = None
    poll_max_retries: int | None = None
    explanation_max_retries: int | None = None
    # The poll Guardian's quote that shows a wrong option wrong goes to that option's
    # ExplanationWriter (and its chunk into the writer's chunks).
    explanation_evidence: bool = False
    # The last attempt of a script or explanation asks for a plainer text (no examples,
    # analogies, or framing), added to the Guardian's feedback.
    conservative_last_attempt: bool = False
    # When wrong options are left without an explanation, write the poll again this many
    # times with feedback; the version with the most explained options is kept.
    poll_rewrites: int = 0
    # Cortex model for the writers (ScriptWriter, PollWriter, ExplanationWriter) only;
    # the Segmenter, PollPlacer, and the prep Guardians keep prep.model. None: prep.model.
    writer_model: str | None = None
    # Cortex models for the Segmenter and the PollPlacer (Stage 13); None: prep.model.
    # Wave 2: a Sonnet Segmenter made fewer, larger segments (L2: 3, so only 3 polls).
    segmenter_model: str | None = None
    placer_model: str | None = None


class ServiceSettings(BaseModel):
    # FastAPI service (Stage 8). Paths are relative to the repo root.
    data_dir: str = "outputs/service"  # uploads, tables (mock), manifests, slide images, traces
    max_upload_mb: int = 100  # AI_PARSE_DOCUMENT accepts up to 100 MB per file
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:5173"]


class ReportSettings(BaseModel):
    # Post-class report (GET /sessions/{id}/report). Rows come from the pipeline's REPORT
    # views in the .env database (read-only, CLASSPILOT_AGENT_ROLE); the views' v1
    # columns are the interface (pipeline/dbt/models/report/schema.yml).
    report_schema: str = "REPORT"
    session_view: str = "V_SESSION_SUMMARY"
    questions_view: str = "V_QUESTIONS"
    poll_results_view: str = "V_POLL_RESULTS"
    # The summary: one LLM call per report, prose only (numbers come from code).
    model: str | None = None  # Cortex model; None: llm.model
    timeout_seconds: float = 30
    max_tokens: int = 1024


class Settings(BaseModel):
    backend: Literal["mock", "cortex"] = "mock"
    poll: PollSettings = PollSettings()
    question: QuestionSettings = QuestionSettings()
    llm: LLMSettings = LLMSettings()
    parse: ParseSettings = ParseSettings()
    prep: PrepSettings = PrepSettings()
    service: ServiceSettings = ServiceSettings()
    report: ReportSettings = ReportSettings()
    objects: ObjectNames = ObjectNames()


def _deep_merge(base: dict, extra: dict) -> dict:
    merged = dict(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def load_settings(path: Path = DEFAULT_SETTINGS_PATH, overrides: dict | None = None) -> Settings:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    data = data or {}
    if os.environ.get("BACKEND"):
        data["backend"] = os.environ["BACKEND"]
    # Experiments (Stage 13): a YAML of overrides merged over the settings file.
    extra = os.environ.get("CLASSPILOT_SETTINGS_OVERRIDE")
    if extra:
        data = _deep_merge(data, yaml.safe_load(Path(extra).read_text(encoding="utf-8")) or {})
    if overrides:
        data = _deep_merge(data, overrides)
    return Settings.model_validate(data)
