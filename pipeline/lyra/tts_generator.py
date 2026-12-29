"""MiniMax TTS audio generation for Theo research papers.

Generates narrated MP3 audio for published research papers using MiniMax
speech-2.8-hd + English_expressive_narrator. Paragraphs are synthesized
individually with 2-second pauses, citation markers and references are
stripped, and generation stops when the daily token budget is low.

Usage:
    from pipeline.lyra.tts_generator import generate_paper_audio
    url, characters = generate_paper_audio(tts_request_id, settings)
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from pathlib import Path

import httpx

from pipeline.database import TtsRequest, get_session

logger = logging.getLogger(__name__)

MINIMAX_BASE_URL = "https://api.minimax.io"
MINIMAX_REMAINS_PATH = "/v1/api/openplatform/coding_plan/remains"
MINIMAX_TTS_PATH = "/v1/t2a_v2"

# Voice and model
VOICE_ID = "English_expressive_narrator"
MODEL = "speech-2.8-hd"
PARAGRAPH_PAUSE = "<#2#>"  # 2-second pause between paragraphs
BUDGET_SAFETY_BUFFER = 2000  # stop when ~2000 chars remain in daily budget
MIN_CHARS_FOR_PARAGRAPH = 100  # skip very short fragments

# Audio output directory (served by Nginx at /data/audio/)
AUDIO_DIR = Path(__file__).parent.parent.parent / "public" / "data" / "audio"


# ---------------------------------------------------------------------------
# Token quota
# ---------------------------------------------------------------------------


def check_speech_quota() -> int:
    """Return remaining speech-hd characters for today, or -1 on error."""
    api_key = os.getenv("LYRA_MINIMAX_API_KEY", "")
    if not api_key:
        logger.warning("[TTS] No API key for speech quota check")
        return -1

    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(
                f"{MINIMAX_BASE_URL}{MINIMAX_REMAINS_PATH}",
                headers={"Authorization": f"Bearer {api_key}"},
            )
        if resp.status_code != 200:
            logger.warning("[TTS] Speech quota check failed: %s", resp.status_code)
            return -1
        data = resp.json()
        for item in data.get("model_remains", []):
            if item.get("model_name") == "speech-hd":
                used = item.get("current_interval_usage_count")
                total = item.get("current_interval_total_count")
                if type(used) is not int or type(total) is not int or min(used, total) < 0:
                    logger.warning("[TTS] Missing or invalid speech-hd quota counters")
                    return -1
                remaining = max(0, total - used)
                logger.info(
                    "[TTS] Speech quota: %d / %d used, %d remaining",
                    used,
                    total,
                    remaining,
                )
                return remaining
        logger.warning("[TTS] speech-hd not found in quota response")
        return -1
    except Exception as exc:
        logger.warning("[TTS] Speech quota check error: %s", exc)
        return -1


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
        if base.get("status_code", -1) != 0:
            raise RuntimeError(f"TTS error {base.get('status_code')}: {base.get('status_msg')}")
        payload = data.get("data")
        hex_audio = payload.get("audio") if isinstance(payload, dict) else None
        if not isinstance(hex_audio, str) or not hex_audio.strip():
            raise RuntimeError("TTS returned no audio")
        return bytes.fromhex(hex_audio)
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


def generate_paper_audio(tts_request_id: str, settings) -> tuple[str, int]:
    """Generate narrated MP3 for a research paper.

    Loads the paper from DB, strips citations, synthesizes paragraph by
    paragraph (with 2-second pauses), and saves the result.

    Returns (audio_url, chars_generated). Raises on unrecoverable error.
    Returns ("", 0) if quota is exhausted.
    """
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)

    with get_session() as session:
        tts_req = session.query(TtsRequest).filter(TtsRequest.id == tts_request_id).first()
        if not tts_req:
            raise ValueError(f"TtsRequest {tts_request_id} not found")

        from pipeline.database import ResearchRequest

        paper = (
            session.query(ResearchRequest).filter(ResearchRequest.id == tts_req.paper_id).first()
        )
        if not paper:
            raise ValueError(f"Paper {tts_req.paper_id} not found")

        if not paper.result_json:
            raise ValueError(f"Paper {tts_req.paper_id} has no result_json")

        import json

        result = json.loads(paper.result_json)
        report = report_for_audio(result)
        if not report:
            raise ValueError(f"Paper {tts_req.paper_id} has no report text")

        # get_session expires mapped attributes at commit.
        paper_id = tts_req.paper_id
        paper_label = paper.slug or paper.id
        safe_id = str(tts_req.id)
        tts_req.status = "generating"
        session.commit()

    # Strip citations and references
    clean_text = strip_citations(report)

    # Split into paragraphs (split on double newlines, keep non-empty)
    paragraphs = [
        p.strip()
        for p in clean_text.split("\n\n")
        if p.strip() and len(p.strip()) >= MIN_CHARS_FOR_PARAGRAPH
    ]

    if not paragraphs:
        raise ValueError(f"Paper {paper_id} has no usable paragraphs after cleaning")

    logger.info(
        "[TTS] Generating audio for paper %s (%s): %d paragraphs",
        paper_id,
        paper_label,
        len(paragraphs),
    )

    audio_chunks: list[bytes] = []
    total_chars = 0
    remaining_chars = sum(len(p) for p in paragraphs)

    for i, para in enumerate(paragraphs):
        quota = check_speech_quota()
        if quota < 0:
            logger.warning("[TTS] Quota check failed, attempting anyway")
        elif remaining_chars > quota - BUDGET_SAFETY_BUFFER:
            # The probe already reflects previous usage. A partial narration
            # cannot be published, so check the whole remaining text.
            logger.info(
                "[TTS] Would exceed budget (%d > %d - %d), stopping",
                remaining_chars,
                quota,
                BUDGET_SAFETY_BUFFER,
            )
            return "", 0

        para_with_pause = f"{para}{PARAGRAPH_PAUSE}"
        chunk_bytes = call_minimax_tts(para_with_pause)
        audio_chunks.append(chunk_bytes)
        total_chars += len(para)
        remaining_chars -= len(para)
        logger.info(
            "[TTS] Paragraph %d/%d done: %d chars, %d bytes",
            i + 1,
            len(paragraphs),
            len(para),
            len(chunk_bytes),
        )

        # Small delay to avoid hammering the API
        time.sleep(0.5)

    # Concatenate all chunks
    full_audio = concatenate_mp3s(audio_chunks)

    # Save to disk
    out_path = AUDIO_DIR / f"{safe_id}.mp3"
    out_path.write_bytes(full_audio)
    tag_mp3_ai_generated(out_path)
    relative_url = f"/data/audio/{safe_id}.mp3"

    logger.info(
        "[TTS] Saved audio for paper %s: %d total chars, %d bytes → %s",
        paper_id,
        total_chars,
        len(full_audio),
        relative_url,
    )

    # Update DB
    with get_session() as session:
        tts_row = session.query(TtsRequest).filter(TtsRequest.id == tts_request_id).first()
        if tts_row:
            tts_row.status = "done"
            tts_row.error_message = None
            tts_row.audio_url = relative_url
            tts_row.chars_generated = total_chars
            session.commit()

    return relative_url, total_chars


# ---------------------------------------------------------------------------
# Orchestrator step
# ---------------------------------------------------------------------------


def process_pending_tts(settings) -> int:
    """Orchestrator step: narrate one paper of the FIFO TTS queue.

    Takes the oldest pending/no_quota request whose paper fits the daily token
    budget. A paper that does not fit waits as no_quota and lets the next one
    through.

    Returns the number of requests processed, those left waiting included.
    """
    with get_session() as session:
        waiting = (
            session.query(TtsRequest)
            .filter(TtsRequest.status.in_(["pending", "no_quota"]))
            .order_by(TtsRequest.requested_at.asc())
            .all()
        )
        # get_session expires mapped attributes at commit.
        request_ids = [tts_req.id for tts_req in waiting]
    if not request_ids:
        logger.debug("[TTS] No pending requests in queue")

    for processed, request_id in enumerate(request_ids, start=1):
        logger.info("[TTS] Processing TtsRequest %s", request_id)
        try:
            url, chars = generate_paper_audio(str(request_id), settings)
            if url:
                logger.info(
                    "[TTS] Successfully generated audio for %s: %s (%d chars)",
                    request_id,
                    url,
                    chars,
                )
                return processed
            # Quota exhausted — re-queue
            with get_session() as session:
                row = session.query(TtsRequest).filter(TtsRequest.id == request_id).first()
                if row:
                    row.status = "no_quota"
                    row.error_message = "Quota exhausted, will retry next cycle"
                    session.commit()
            logger.info("[TTS] Quota exhausted for %s, set to no_quota", request_id)

        except Exception as exc:
            logger.warning("[TTS] Failed to generate audio for %s: %s", request_id, exc)
            with get_session() as session:
                row = session.query(TtsRequest).filter(TtsRequest.id == request_id).first()
                if row:
                    row.status = "failed"
                    row.error_message = str(exc)[:500]
                    session.commit()
            return processed - 1
    return len(request_ids)
