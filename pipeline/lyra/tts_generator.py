"""MiniMax TTS audio generation for Theo research papers.

Generates narrated MP3 audio for published research papers using MiniMax
speech-2.8-hd + English_expressive_narrator. Paragraphs are synthesized
individually with 2-second pauses, citation markers and references are
stripped, and generation stops when the shared MiniMax plan runs low.

A paper longer than the plan has room for is narrated over several days (owner
decision 2026-12-29). Each finished paragraph is stored in the database at
once (tts_parts: the container keeps no files across a rebuild), the next
cycle continues at the first missing one, and the audio is published only
when the paper is complete. The MP3 is named after the text it narrates, so a
paper that has its audio is never paid for again.

The orchestrator's `tts` step is process_pending_tts.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import httpx
from sqlalchemy import func
from sqlalchemy.orm import Session

from pipeline.database import ResearchRequest, TtsPart, TtsRequest, get_session
from pipeline.lyra.minimax_limiter import (
    InsufficientQuotaError,
    QuotaExhaustedError,
    is_quota_error,
)
from pipeline.lyra.minimax_shared import probe_minimax_quota
from pipeline.lyra.prospector import QuotaFloor, check_quota
from pipeline.utils.card_provenance import text_sha256
from pipeline.utils.job_locks import InstanceLock

logger = logging.getLogger(__name__)

MINIMAX_BASE_URL = "https://api.minimax.io"
MINIMAX_TTS_PATH = "/v1/t2a_v2"

# Voice and model
VOICE_ID = "English_expressive_narrator"
MODEL = "speech-2.8-hd"
PARAGRAPH_PAUSE = "<#2#>"  # 2-second pause between paragraphs
MIN_CHARS_FOR_PARAGRAPH = 100  # skip very short fragments

# base_resp codes MiniMax documents as "retry later" or as a rate, connection or load limit
# (https://platform.minimax.io/docs/api-reference/errorcode.md, read 2026-12-29). The spent plan
# (2056) is not in this list: is_quota_error recognizes it.
TEMPORARY_TTS_CODES = frozenset(
    {1000, 1001, 1002, 1024, 1033, 1039, 1041, 1045, 2045, 2046, 2047, 2062, 2064, 2066}
)

# Requests that still wait for their audio. "generating" counts: the queue runs under
# NARRATION_LOCK, so such a row belongs to a run that a restart cut off.
WAITING_STATUSES = ("pending", "no_quota", "generating")
NARRATION_LOCK = "paper-narration"

# Audio output directory (served by Nginx at /data/audio/)
AUDIO_DIR = Path(__file__).parent.parent.parent / "public" / "data" / "audio"


class TtsUnavailableError(RuntimeError):
    """MiniMax did not narrate this text now. The same call can succeed later."""


# ---------------------------------------------------------------------------
# Plan quota
# ---------------------------------------------------------------------------


def check_speech_quota() -> None:
    """Raise InsufficientQuotaError unless the MiniMax plan has room for another paragraph.

    Speech has no allowance of its own. Every model draws from one pool, `general`, which the
    plan reports in percent (https://platform.minimax.io/docs/m-plan/usage-rules.md, read
    2026-12-29, and measured on this key 2026-10-03). So the safety buffer is a share of the
    pool that stays for news and research: the floors of the prospector, the other background
    job of this container. An unknown quota has room for nothing.
    """
    reading = probe_minimax_quota()
    if not reading["ok"]:
        logger.warning("[TTS] Quota probe failed: %s", reading["error"])
        raise InsufficientQuotaError("speech quota unknown")
    try:
        check_quota()
    except QuotaFloor as exc:
        raise InsufficientQuotaError(f"waiting for speech quota ({exc})") from exc


# ---------------------------------------------------------------------------
# Text preprocessing
# ---------------------------------------------------------------------------


def strip_citations(text: str) -> str:
    """Remove citation markers, references section, and tier labels from paper text."""
    # Remove all [N] inline citation markers
    text = re.sub(r"\[\d+\]", "", text)
    # Remove [Academic] / [Reputable] tier labels
    text = re.sub(r"\[(?:Academic|Reputable)\]", "", text)
    # Remove references section and everything after
    text = re.sub(
        r"\n#{1,3}\s+References?\s*\n.*",
        "",
        text,
        flags=re.DOTALL | re.IGNORECASE,
    )
    # Collapse excess whitespace
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# ---------------------------------------------------------------------------
# TTS synthesis
# ---------------------------------------------------------------------------


def call_minimax_tts(text: str, speed: float = 1.0, voice_id: str = VOICE_ID) -> bytes:
    """Synthesize a single text chunk via MiniMax TTS. Returns raw MP3 bytes.

    `voice_id` defaults to the paper narrator; the site-shorts pipeline passes
    its own voice so both callers share one HTTP path.

    Raises QuotaExhaustedError when the plan is spent, TtsUnavailableError for
    any other refusal that passes, and another error for one that stays.
    """
    api_key = os.getenv("LYRA_MINIMAX_API_KEY", "")
    if not api_key:
        raise RuntimeError("LYRA_MINIMAX_API_KEY not set")

    client = httpx.Client(
        base_url=MINIMAX_BASE_URL,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        timeout=60.0,
    )
    try:
        resp = client.post(
            MINIMAX_TTS_PATH,
            json={
                "model": MODEL,
                "text": text,
                "stream": False,
                "output_format": "hex",
                "language_boost": "English",
                "voice_setting": {
                    "voice_id": voice_id,
                    "speed": speed,
                    "vol": 1.0,
                    "pitch": 0,
                },
                "audio_setting": {
                    "sample_rate": 32000,
                    "bitrate": 128000,
                    "format": "mp3",
                    "channel": 1,
                },
            },
        )
        resp.raise_for_status()
        data = resp.json()
        base = data.get("base_resp", {})
        code = base.get("status_code", -1)
        if code != 0:
            message = f"TTS error {code}: {base.get('status_msg')}"
            if is_quota_error(f"{message} ({code})"):
                raise QuotaExhaustedError(message)
            if code in TEMPORARY_TTS_CODES:
                raise TtsUnavailableError(message)
            raise RuntimeError(message)
        payload = data.get("data")
        hex_audio = payload.get("audio") if isinstance(payload, dict) else None
        if not isinstance(hex_audio, str) or not hex_audio.strip():
            raise RuntimeError("TTS returned no audio")
        return bytes.fromhex(hex_audio)
    except httpx.TransportError as exc:
        raise TtsUnavailableError(f"TTS call failed: {type(exc).__name__}: {exc}") from exc
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        if is_quota_error(exc.response.text):
            raise QuotaExhaustedError(f"TTS HTTP {status}: usage limit reached") from exc
        if status == 429 or status >= 500:
            raise TtsUnavailableError(f"TTS HTTP {status}") from exc
        raise
    finally:
        client.close()


# ---------------------------------------------------------------------------
# MP3 concatenation
# ---------------------------------------------------------------------------


def concatenate_mp3s(chunks: list[bytes]) -> bytes:
    """Concatenate multiple raw MP3 byte strings into a single MP3.

    Uses the ID3v2/MP3 frame concatenation approach — prepends all frames
    from subsequent chunks after the first frame of the first chunk.
    This is sufficient for concatenated speech where a small artifact at
    the boundary is imperceptible.
    """
    if len(chunks) == 1:
        return chunks[0]

    result = bytearray()

    for i, chunk in enumerate(chunks):
        if i == 0:
            result.extend(chunks[i])
        else:
            # Skip ID3v2 header if present at start of non-first chunks
            start = 0
            if chunk[:3] == b"ID3":
                # Find the size bytes in the ID3 header (bytes 4-6, syncsafe)
                size_bytes = chunk[6:10]
                id3_size = (
                    (size_bytes[0] << 21)
                    | (size_bytes[1] << 14)
                    | (size_bytes[2] << 7)
                    | size_bytes[3]
                )
                start = 10 + id3_size
            # Also skip any leading MP3 frames that are just silence (< 500 bytes of near-zero)
            # to avoid a "click" at concatenation boundaries
            result.extend(chunk[start:])

    return bytes(result)


def tag_mp3_ai_generated(path) -> None:
    """Embed a machine-readable AI-generation marker (Art. 50(2) EU AI Act)."""
    from mutagen.id3 import ID3, TXXX, ID3NoHeaderError

    try:
        tags = ID3(path)
    except ID3NoHeaderError:
        tags = ID3()
    tags.add(TXXX(encoding=3, desc="AI-Generated", text="true"))
    tags.add(
        TXXX(
            encoding=3,
            desc="AI-System",
            text="MiniMax speech-2.8-hd — Ancient Nerds Theo TTS",
        )
    )
    tags.save(path)


# ---------------------------------------------------------------------------
# Paper audio generation
# ---------------------------------------------------------------------------


def report_for_audio(result: dict) -> str:
    """The text a reader sees: published_report, which /research/{slug} renders.

    report is used only while published_report does not exist yet (an owner
    queued audio for an unpublished paper). Reading report for a published paper
    narrated the pre-publish draft (memory project-theo-published-report-trap).
    """
    if "published_report" in result:
        return result["published_report"]
    return result.get("report", "")


@dataclass(frozen=True)
class Narration:
    """One paper's text, a call for each part, and the parts that are stored already."""

    paper_id: uuid.UUID
    label: str
    parts: list[str]
    version: str  # names the text, the model and the voice
    stored: frozenset[int]

    @property
    def missing(self) -> list[int]:
        return [position for position in range(len(self.parts)) if position not in self.stored]

    @property
    def missing_chars(self) -> int:
        return sum(len(self.parts[position]) for position in self.missing)

    @property
    def audio_path(self) -> Path:
        """Exists only once the whole text is narrated."""
        return AUDIO_DIR / f"{self.version}.mp3"


def _load_narration(paper_id: uuid.UUID) -> Narration:
    """Read a paper's current text and what is stored of it. Raises ValueError without a text.

    Stored paragraphs of another text, model or voice are discarded: two
    versions never share one audio.
    """
    with get_session() as session:
        paper = session.query(ResearchRequest).filter(ResearchRequest.id == paper_id).first()
        if not paper:
            raise ValueError(f"Paper {paper_id} not found")
        if not paper.result_json:
            raise ValueError(f"Paper {paper_id} has no result_json")
        report = report_for_audio(json.loads(paper.result_json))
        if not report:
            raise ValueError(f"Paper {paper_id} has no report text")
        paragraphs = [p.strip() for p in strip_citations(report).split("\n\n")]
        parts = [f"{p}{PARAGRAPH_PAUSE}" for p in paragraphs if len(p) >= MIN_CHARS_FOR_PARAGRAPH]
        if not parts:
            raise ValueError(f"Paper {paper_id} has no usable paragraphs after cleaning")

        label = str(paper.slug or paper_id)
        version = text_sha256("\n\n".join([MODEL, VOICE_ID, *parts]))
        discarded = (
            session.query(TtsPart)
            .filter(TtsPart.paper_id == paper_id, TtsPart.text_sha256 != version)
            .delete(synchronize_session=False)
        )
        if discarded:
            logger.info(
                "[TTS] Paper %s changed, discarded %d paragraphs of the old version",
                label,
                discarded,
            )
        stored = session.query(TtsPart.position).filter(TtsPart.paper_id == paper_id)
        return Narration(
            paper_id, label, parts, version, frozenset(position for (position,) in stored)
        )


def _narrate(narration: Narration) -> None:
    """Make the missing paragraphs, each stored before the next one is paid for, and the MP3."""
    logger.info(
        "[TTS] Generating audio for paper %s: %d of %d paragraphs missing",
        narration.label,
        len(narration.missing),
        len(narration.parts),
    )
    for position in narration.missing:
        check_speech_quota()
        part = narration.parts[position]
        audio = call_minimax_tts(part)
        with get_session() as session:
            session.add(
                TtsPart(
                    paper_id=narration.paper_id,
                    text_sha256=narration.version,
                    position=position,
                    audio=audio,
                )
            )
        logger.info(
            "[TTS] Paragraph %d/%d done: %d chars, %d bytes",
            position + 1,
            len(narration.parts),
            len(part),
            len(audio),
        )

        # Small delay to avoid hammering the API
        time.sleep(0.5)

    with get_session() as session:
        stored = (
            session.query(TtsPart.audio)
            .filter(
                TtsPart.paper_id == narration.paper_id, TtsPart.text_sha256 == narration.version
            )
            .order_by(TtsPart.position)
        )
        chunks = [audio for (audio,) in stored]
    if len(chunks) != len(narration.parts):
        raise RuntimeError(
            f"Paper {narration.paper_id}: {len(chunks)} of {len(narration.parts)} paragraphs stored"
        )

    # The file gets its name last, because the name says that this text is narrated.
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    unfinished = narration.audio_path.with_suffix(".part")
    unfinished.write_bytes(concatenate_mp3s(chunks))
    tag_mp3_ai_generated(unfinished)
    unfinished.replace(narration.audio_path)


# ---------------------------------------------------------------------------
# Orchestrator step
# ---------------------------------------------------------------------------


def _update_waiting(session: Session, paper_id: uuid.UUID, **values: str | int | None) -> None:
    """Set these columns on every request that waits for this paper's audio."""
    session.query(TtsRequest).filter(
        TtsRequest.paper_id == paper_id, TtsRequest.status.in_(WAITING_STATUSES)
    ).update(values, synchronize_session=False)


def _publish(narration: Narration) -> None:
    """Give the finished MP3 to everyone who waits for this paper. It holds the paragraphs now."""
    audio_url = f"/data/audio/{narration.audio_path.name}"
    with get_session() as session:
        _update_waiting(
            session,
            narration.paper_id,
            status="done",
            error_message=None,
            audio_url=audio_url,
            chars_generated=sum(len(part) for part in narration.parts),
        )
        session.query(TtsPart).filter(TtsPart.paper_id == narration.paper_id).delete(
            synchronize_session=False
        )
    logger.info("[TTS] Paper %s has its audio: %s", narration.label, audio_url)


def _wait(narration: Narration, status: str, reason: Exception) -> None:
    """Leave the paper in the queue with its progress. A later cycle continues it."""
    with get_session() as session:
        stored = session.query(TtsPart).filter(TtsPart.paper_id == narration.paper_id).count()
        progress = f"{stored} of {len(narration.parts)} paragraphs narrated"
        message = f"{progress}, {reason}, will retry next cycle"
        _update_waiting(session, narration.paper_id, status=status, error_message=message[:500])
    logger.info("[TTS] Paper %s waits: %s", narration.label, message)


def _fail(paper_id: uuid.UUID, reason: Exception) -> None:
    logger.warning("[TTS] Failed to generate audio for paper %s: %s", paper_id, reason)
    with get_session() as session:
        _update_waiting(session, paper_id, status="failed", error_message=str(reason)[:500])


def process_pending_tts(settings) -> int:
    """Orchestrator step: narrate one paper of the FIFO TTS queue.

    Takes the paper that has waited longest. When an earlier cycle could not
    finish it, papers with less left to narrate pass it.

    Returns the number of papers narrated to the end (0 or 1).
    """
    lock = InstanceLock(NARRATION_LOCK)
    if not lock.try_acquire():
        # A timed-out step still narrates in its thread, or someone ran the step by hand.
        logger.info("[TTS] Another run is narrating, leaving the queue to it")
        return 0
    try:
        return _narrate_queue()
    finally:
        lock.release()


def _narrate_queue() -> int:
    with get_session() as session:
        waiting = (
            session.query(TtsRequest.paper_id)
            .filter(TtsRequest.status.in_(WAITING_STATUSES))
            .group_by(TtsRequest.paper_id)
            .order_by(func.min(TtsRequest.requested_at))
        )
        paper_ids = [paper_id for (paper_id,) in waiting]

    queue = []
    for paper_id in paper_ids:
        try:
            narration = _load_narration(paper_id)
        except ValueError as exc:
            _fail(paper_id, exc)
            continue
        if narration.audio_path.exists():
            _publish(narration)
        else:
            queue.append(narration)
    if queue and queue[0].stored:
        # The plan names no number of characters, so only a try shows that a paper does not fit.
        queue.sort(key=lambda narration: narration.missing_chars)

    for narration in queue:
        with get_session() as session:
            _update_waiting(session, narration.paper_id, status="generating")
        try:
            _narrate(narration)
        except (InsufficientQuotaError, QuotaExhaustedError) as exc:
            _wait(narration, "no_quota", exc)
            return 0  # the plan is closed for every paper
        except TtsUnavailableError as exc:
            # The error may come from this text alone, so it must not hold up the queue.
            _wait(narration, "pending", exc)
            continue
        except Exception as exc:
            _fail(narration.paper_id, exc)
            return 0
        _publish(narration)
        return 1
    return 0
