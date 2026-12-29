"""Specialist analysis --- runs specialists on per-angle sources, tracks
contribution scores, handles convergence detection and panel management."""

import asyncio
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pipeline.lyra.config import _get_settings
from pipeline.lyra.handlers import BaseHandler
from pipeline.lyra.minimax_shared import (
    MiniMaxTerminalError,
    _coerce_to_schema,
    minimax_chat_anthropic,
    parse_fenced_json,
    structured_llm_call,
)
from pipeline.lyra.schemas import SPECIALIST_FINDINGS_SCHEMA

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
from pipeline.lyra.research_events import (
    AngleSaturated,
    ContentFetched,
    FindingsProduced,
    NewAngleDiscovered,
    SourcesAudited,
    SpecialistPruned,
    SpecialistRecruited,
)
from pipeline.lyra.research_state import ActiveSpecialist, ResearchAngle
from pipeline.lyra.theo_specialists import (
    _SPECIALIST_BY_ID,
    SPECIALIST_POOL,
    build_specialist_prompt,
    select_specialists,
)

logger = logging.getLogger(__name__)


class SpecialistHandler(BaseHandler):
    def register(self):
        # Listen on BOTH — SourcesAudited (direct) and ContentFetched (after fetch)
        # Whichever fires first triggers the specialist. ContentFetched is optional.
        self.bus.on(SourcesAudited, self._on_content_fetched)
        self.bus.on(ContentFetched, self._on_content_fetched)

    # ------------------------------------------------------------------
    # Event entry point
    # ------------------------------------------------------------------

    async def _on_content_fetched(self, event: ContentFetched | SourcesAudited):
        # Guard: don't run specialist twice for the same angle+round
        angle = next((a for a in self.state.angles if a.id == event.angle_id), None)
        if not angle or angle.saturated or self.state.error:
            return
        # Skip if we already ran specialists for this search round
        expected_rounds = len(angle.recent_claim_counts)
        if expected_rounds > 0 and expected_rounds >= angle.search_rounds:
            return  # already processed this round

        # This angle's specialists, without those pruned from the run's panel
        panel_lookup = {s.specialist_id: s for s in self.state.panel}
        pruned_ids = [s.specialist_id for s in self.state.panel if not s.active]
        active_spec_ids = [i for i in angle.assigned_specialists if i not in pruned_ids]
        if angle.has_new_sources and not active_spec_ids:
            # New angle, or all its specialists were pruned: select by its domains
            specs = select_specialists(
                domain_tags=angle.specialist_domains,
                question=self.state.question,
                count=max(3, min(6, len(angle.specialist_domains) + 2)),
                force_include=self.state.force_include,
                force_exclude=[*self.state.force_exclude, *pruned_ids],
            )
            active_spec_ids = [s.id for s in specs]
            angle.assigned_specialists.extend(active_spec_ids)

            if not active_spec_ids:
                # An unrecorded round would only stall the run without naming why.
                raise RuntimeError(f"No active specialist available for angle '{angle.topic}'")

        # Every source is analysed once, so only specialists with an unread one are asked.
        unread = {i: sids for i in active_spec_ids if (sids := angle.unread_sources(i))}
        if not unread:
            self.state.log(
                "specialist", f"No unread source for angle '{angle.topic}', skipping analysis"
            )
            angle.recent_claim_counts.append(0)
            await self._check_saturation(angle)
            await self.bus.emit(
                FindingsProduced(
                    angle_id=angle.id,
                    new_claims=0,
                    total_claims=len(angle.findings),
                )
            )
            await self._start_next_round(angle, [])
            return

        # Build ActiveSpecialist wrappers for tracking (reuse from panel if exists)
        active_panel: list[ActiveSpecialist] = []
        for spec_id in unread:
            if spec_id not in panel_lookup:
                spec = _SPECIALIST_BY_ID[spec_id]
                panel_lookup[spec_id] = ActiveSpecialist(
                    specialist_id=spec.id,
                    name=spec.name,
                    domain=spec.domain,
                )
                self.state.panel.append(panel_lookup[spec_id])
            active_panel.append(panel_lookup[spec_id])

        self.emit_sse(
            {
                "type": "pipeline",
                "stage": f"specialist_{angle.id}",
                "status": "start",
                "meta": {
                    "subtask_total": len(active_panel),
                    "angle": angle.topic,
                    "specialists": [s.name for s in active_panel],
                },
            }
        )
        self.emit_sse(
            {
                "type": "status",
                "content": (
                    f"Running {len(active_panel)} specialists on '{angle.topic}' "
                    f"({len(angle.source_ids)} sources)..."
                ),
            }
        )

        # Run these specialists in parallel
        analyses = await self._run_specialists_parallel(active_panel, angle, unread)
        for sid in angle.source_ids:
            readers = [spec_id for spec_id, sids in unread.items() if sid in sids]
            if readers:
                angle.analyzed_sources[sid] = [i for i in readers if i not in analyses]

        # Process results: count new claims, update scores, register claims
        new_claims_total = 0
        specialist_gaps: list[str] = []
        cross_angle_topics: list[tuple[str, str]] = []  # (topic, source_angle_id)

        for panel_spec in active_panel:
            analysis = analyses.get(panel_spec.specialist_id)
            if analysis is None:
                # No usable answer is not a round without a contribution.
                continue
            panel_spec.rounds_participated += 1

            findings = analysis.get("findings", [])
            uncertainties = analysis.get("uncertainties", [])

            # Count NEW claims not already in angle.findings. Boundary
            # guard: even with json_schema enforcement, MiniMax has been
            # observed to emit bare strings inside arrays-of-objects under
            # load (same failure mode that crashed cross_pollination in
            # c7a8948 and decomposition in 10f55ae). Run #13 died here at
            # ContentFetched with the same AttributeError after 2h44m. Skip
            # non-dict entries rather than abort the whole specialist run.
            known_claims = {
                f.get("claim", "").lower().strip(): f for f in angle.findings if isinstance(f, dict)
            }
            new_findings = []
            for finding in findings:
                if not isinstance(finding, dict):
                    logger.warning(
                        "specialist %s returned non-dict finding: %s",
                        panel_spec.specialist_id,
                        repr(finding)[:120],
                    )
                    continue
                claim_text = finding.get("claim", "").strip()
                if not claim_text:
                    continue
                known = known_claims.setdefault(claim_text.lower(), finding)
                if known is finding:
                    new_findings.append(finding)
                    continue
                # A repeated claim is not new, but its sources still support it.
                # The registry's claim shares the source_ids list.
                if "source_ids" in known:
                    known["source_ids"].extend(
                        [
                            sid
                            for sid in dict.fromkeys(finding.get("source_ids", []))
                            if sid not in known["source_ids"]
                        ]
                    )

            new_count = len(new_findings)
            new_claims_total += new_count

            # Update contribution score
            for finding in new_findings:
                source_ids = finding.get("source_ids", [])
                # Check tier of supporting sources
                has_good_source = False
                for sid in source_ids:
                    source = self.state.registry.get_reference(sid)
                    if source and source.reliability_tier in (1, 2):
                        has_good_source = True
                        break
                panel_spec.contribution_score += 0.3 if has_good_source else 0.1

            for _u in uncertainties:
                panel_spec.contribution_score += 0.1

            # Track consecutive zero rounds
            if new_count == 0:
                panel_spec.consecutive_zero_rounds += 1
            else:
                panel_spec.consecutive_zero_rounds = 0

            # Add new findings to angle
            for finding in new_findings:
                finding["specialist_id"] = panel_spec.specialist_id
                angle.findings.append(finding)
                # Register in citation registry
                self.state.registry.add_claim(
                    claim_text=finding.get("claim", ""),
                    source_ids=finding.get("source_ids", []),
                    specialist_id=panel_spec.specialist_id,
                    confidence=finding.get("confidence", "medium"),
                )

            # Collect gaps for query refinement
            specialist_gaps.extend(uncertainties)

            # Check for cross-angle connections
            cross_topics = self._detect_cross_angle_connections(
                new_findings,
                angle,
                panel_spec,
            )
            cross_angle_topics.extend(cross_topics)

        # Novelty check --- classify new claims as restatement/incremental/rabbit_hole
        genuine_novelty = 0
        rabbit_holes_found: list[str] = []
        if new_claims_total > 0 and len(angle.findings) > new_claims_total:
            # Only run novelty check if we have existing findings to compare against
            novelty = await self._check_novelty(angle, new_claims_total)
            genuine_novelty = novelty["incremental"] + novelty["rabbit_holes"]
            rabbit_holes_found = novelty["rabbit_hole_topics"]
            # Keep every surfaced hole on the angle — unexplored ones become
            # knowledge-graph frontier nodes at run end.
            angle.rabbit_holes.extend(rabbit_holes_found)

            # Extend max rounds if rabbit holes found
            if rabbit_holes_found:
                self.state.log(
                    "specialist",
                    f"Rabbit holes in '{angle.topic}': {rabbit_holes_found}",
                )
                # Grant bonus rounds for each rabbit hole (up to double the base max).
                # Quality > speed: the user explicitly does NOT want research depth
                # capped to fit the wall-clock budget. The orchestrator timeout
                # has been raised instead (api/services/theo_worker.py).
                angle_max = self.state.config.max_search_rounds_per_angle
                bonus = min(len(rabbit_holes_found), angle_max)
                # Store effective max on the angle so saturation checks use it.
                # A later round with fewer holes takes no granted round back.
                effective_max = angle_max + bonus
                if effective_max > angle.effective_max_rounds:
                    angle.effective_max_rounds = effective_max
                    if angle.search_rounds < effective_max:
                        self.state.log(
                            "specialist",
                            f"Angle '{angle.topic}' granted {bonus} bonus rounds (max now {effective_max})",
                        )
        else:
            # First round --- all claims are novel by definition
            genuine_novelty = new_claims_total

        # Track GENUINE novelty for convergence (not raw claim count)
        incomplete = len(analyses) < len(active_panel)
        angle.recent_claim_counts.append(
            None if incomplete and genuine_novelty == 0 else genuine_novelty
        )

        self.emit_sse(
            {
                "type": "pipeline",
                "stage": f"specialist_{angle.id}",
                "status": "done",
                "meta": {
                    "angle": angle.topic,
                    "new_claims": genuine_novelty,
                    "raw_new_claims": new_claims_total,
                    "rabbit_holes": len(rabbit_holes_found),
                    "total_claims": len(angle.findings),
                    "round": angle.search_rounds,
                },
            }
        )
        self.state.log(
            "specialist",
            f"Angle '{angle.topic}': {new_claims_total} new claims ({len(angle.findings)} total)",
        )

        # Prune underperforming specialists
        await self._prune_specialists()

        # Recruit new specialists if cross-angle connections reveal new domains
        await self._recruit_from_connections(cross_angle_topics)

        # Check saturation
        await self._check_saturation(angle)

        # Emit cross-angle discoveries as new angles
        for topic, spawned_from in cross_angle_topics:
            await self.bus.emit(
                NewAngleDiscovered(
                    topic=topic,
                    description=f"Cross-angle connection discovered from '{angle.topic}'",
                    spawned_from=spawned_from,
                )
            )

        # Emit findings event
        await self.bus.emit(
            FindingsProduced(
                angle_id=angle.id,
                new_claims=new_claims_total,
                total_claims=len(angle.findings),
            )
        )

        await self._start_next_round(angle, specialist_gaps if new_claims_total > 0 else [])

    async def _start_next_round(self, angle: ResearchAngle, gaps: list[str]):
        """Search again, for the gaps the specialists named if there are any.

        After round 1: wait for cross-pollination before triggering round 2.
        After cross-pollination: trigger subsequent rounds for convergence verification.
        Skip round 2 trigger here --- the orchestrator handles it via AngleCreated
        after cross-pollination completes. Only trigger for round 3+.
        A failure further down the cascade has already ended the run.
        """
        if (
            not angle.saturated
            and not self.state.error
            and self.state.cross_pollinated
            and angle.search_rounds > 1
        ):
            from pipeline.lyra.handlers.angle_search import SearchHandler

            search_handler = self.bus.get_handler(SearchHandler)
            if search_handler:
                if gaps:
                    await search_handler.refine_and_search(angle.id, gaps)
                else:
                    await search_handler.search_angle(angle.id)
        # Round 1 done but not yet cross-pollinated --- convergence checker will handle it

    # ------------------------------------------------------------------
    # Sources context (per-angle, not full registry)
    # ------------------------------------------------------------------

    def _build_angle_sources_context(self, angle: ResearchAngle, source_ids: list[str]) -> str:
        """Format one specialist's unread sources into a text block for the prompt.

        Previous rounds' findings are passed as context summary instead of
        re-sending all old sources. This keeps specialist input bounded
        without throwing away any research.
        """
        lines: list[str] = []
        for sid in source_ids:
            source = self.state.registry.get_reference(sid)
            if not source:
                continue
            tier_str = ""
            if source.reliability_tier == 1:
                tier_str = " [Academic]"
            elif source.reliability_tier == 2:
                tier_str = " [Reputable]"
            # NOTE: source id MUST NOT be wrapped in [brackets]. The LLM has
            # been observed to copy [<12-hex-sid>] tokens into claim text,
            # which then fails the citation audit (non_numeric_markers). Use
            # `Source #<sid>:` so the id is visually a label, not a marker.
            lines.append(
                f"Source #{sid}: {source.title}{tier_str}\n"
                f"URL: {source.url}\n"
                f"Snippet: {source.snippet}\n"
            )
        sources_context = "\n".join(lines)
        if not angle.findings:
            return sources_context
        prev_summary = "\n".join(f"- {f.get('claim', '')}" for f in angle.findings[:30])
        return (
            f"## Previously established findings ({len(angle.findings)} claims)\n\n"
            f"{prev_summary}\n\n"
            f"## New sources to analyze ({len(source_ids)} sources)\n\n"
            f"{sources_context}"
        )

    # ------------------------------------------------------------------
    # Parallel specialist execution
    # ------------------------------------------------------------------

    async def _run_specialists_parallel(
        self,
        panel: list[ActiveSpecialist],
        angle: ResearchAngle,
        unread: dict[str, list[str]],
    ) -> dict[str, dict]:
        """Run the panel's specialists in parallel via ThreadPoolExecutor.

        Each specialist reads its own `unread` source IDs. Returns
        {specialist_id: parsed_analysis_dict}. A specialist without a usable
        answer is missing there: one malformed answer must not end a run of many
        hours. Raises when that leaves a source which no specialist analysed.
        """
        settings = _get_settings()
        max_tokens = self.state.config.max_tokens_per_call
        question = self.state.question
        contexts = {
            spec_id: self._build_angle_sources_context(angle, source_ids)
            for spec_id, source_ids in unread.items()
        }

        def _run_one(panel_spec: ActiveSpecialist) -> tuple[str, dict]:
            system_prompt, user_prompt = build_specialist_prompt(
                _SPECIALIST_BY_ID[panel_spec.specialist_id],
                question,
                contexts[panel_spec.specialist_id],
            )

            for _ in range(2):
                raw = structured_llm_call(
                    system_prompt,
                    user_prompt,
                    SPECIALIST_FINDINGS_SCHEMA,
                    max_tokens,
                    settings=settings,
                    temperature=settings.temperature_research,
                    coerce=False,
                )
                self.state.llm_call_count += 1
                # Validate the round signal before schema recovery can supply [].
                # Inside an actual list, keep the established per-item recovery.
                # The model drops required fields at times: ask it once more.
                if isinstance(raw.get("findings"), list):
                    return panel_spec.specialist_id, _coerce_to_schema(
                        raw, SPECIALIST_FINDINGS_SCHEMA
                    )
            raise MiniMaxTerminalError("Two answers in a row had no findings list")

        loop = asyncio.get_running_loop()
        worker_count = min(len(panel), self.state.config.max_concurrent_llm_calls)
        analyses: dict[str, dict] = {}

        # run_in_executor does NOT copy contextvars — without ctx.run the
        # specialist calls lose both the limiter's low-priority lane binding
        # (batch runs raced at full speed, observed live 2026-07-26) and the
        # token_accounting state. Each worker gets a copy of the CURRENT
        # context, same as asyncio.to_thread would do.
        import contextvars

        with ThreadPoolExecutor(max_workers=worker_count) as pool:
            futures = {
                loop.run_in_executor(pool, contextvars.copy_context().run, _run_one, ps): ps
                for ps in panel
            }
            results = await asyncio.gather(*futures.keys(), return_exceptions=True)

        unusable: list[MiniMaxTerminalError] = []
        for panel_spec, result in zip(panel, results, strict=True):
            if isinstance(result, MiniMaxTerminalError):
                unusable.append(result)
                message = f"No usable answer from specialist {panel_spec.specialist_id}: {result}"
                logger.warning(message)
                self.state.log("specialist", message)
                continue
            if isinstance(result, BaseException):
                # The event bus records failures and routes quota exhaustion
                # to the worker. A failed round conveys no novelty signal.
                raise result
            spec_id, parsed = result
            analyses[spec_id] = parsed

        if angle.has_new_sources and not analyses:
            raise unusable[0]
        return analyses

    # ------------------------------------------------------------------
    # Novelty assessment
    # ------------------------------------------------------------------

    async def _check_novelty(self, angle: ResearchAngle, new_count: int) -> dict:
        """Classify new findings as restatement/incremental/rabbit_hole.

        Only an explicit "restatement" takes a claim out of the novelty count.
        A claim the answer does not assess counts as incremental: reporting
        zero would prematurely saturate the angle and quietly shorten the
        research.
        """
        prompt = (PROMPTS_DIR / "v2_novelty_check.txt").read_text(encoding="utf-8")

        # Build existing vs new findings for comparison
        existing = angle.findings[:-new_count] if len(angle.findings) > new_count else []
        new = angle.findings[-new_count:]

        existing_text = json.dumps([{"claim": f.get("claim", "")} for f in existing[:20]], indent=2)
        new_text = json.dumps([{"claim": f.get("claim", "")} for f in new], indent=2)

        user_msg = (
            f"## Research angle: {angle.topic}\n\n"
            f"## Existing findings ({len(existing)} total, showing top 20)\n\n{existing_text}\n\n"
            f"## New findings from this round ({len(new)})\n\n{new_text}"
        )

        settings = _get_settings()
        try:
            async with self.semaphore:
                raw = await asyncio.to_thread(
                    minimax_chat_anthropic,
                    prompt,
                    user_msg,
                    # M3's interleaved thinking shares this budget with output;
                    # 4096 was getting truncated mid-array on novelty assessments
                    # with 10+ new findings. Match the main specialist call so
                    # thinking has room without starving the JSON output.
                    self.state.config.max_tokens_per_call,
                    settings,
                    temperature=settings.temperature_research,
                )
        except MiniMaxTerminalError as exc:
            # Degraded mode: without an answer no claim is assessed.
            logger.warning(
                "[novelty] check failed terminally for angle '%s' — counting all "
                "%d new claims as incremental: %s",
                angle.topic,
                new_count,
                exc,
            )
            return {"incremental": new_count, "rabbit_holes": 0, "rabbit_hole_topics": []}
        self.state.llm_call_count += 1

        parsed = parse_fenced_json(raw, default=None, log_label="angle_specialist")
        answer = parsed if isinstance(parsed, dict) else {}

        # Count from assessments array instead of trusting LLM summary
        assessments = answer.get("assessments")
        verdicts = [
            a.get("classification")
            for a in (assessments if isinstance(assessments, list) else [])
            if isinstance(a, dict)
        ]
        restatements = verdicts.count("restatement")
        incremental = verdicts.count("incremental")
        rabbit_holes = verdicts.count("rabbit_hole")
        unassessed = max(0, new_count - restatements - incremental - rabbit_holes)
        if unassessed:
            logger.warning(
                "[novelty] answer for angle '%s' leaves %d of %d new claims unassessed — "
                "counting them as incremental",
                angle.topic,
                unassessed,
                new_count,
            )

        topics = answer.get("rabbit_hole_topics")
        rabbit_hole_topics = [
            t
            for t in (topics if isinstance(topics, list) else [])
            if isinstance(t, str) and t.strip()
        ]
        if rabbit_hole_topics != (topics or []) or (rabbit_holes and not rabbit_hole_topics):
            logger.warning(
                "[novelty] rabbit_hole_topics for angle '%s' has %d usable topics: %.200r",
                angle.topic,
                len(rabbit_hole_topics),
                topics,
            )

        self.state.log(
            "novelty",
            f"Angle '{angle.topic}': {restatements} restatements, {incremental} incremental, "
            f"{rabbit_holes} rabbit holes, {unassessed} unassessed",
        )

        return {
            "incremental": incremental + unassessed,
            "rabbit_holes": rabbit_holes,
            "rabbit_hole_topics": rabbit_hole_topics,
        }

    # ------------------------------------------------------------------
    # Saturation detection
    # ------------------------------------------------------------------

    async def _check_saturation(self, angle: ResearchAngle):
        """Mark angle as saturated if last N rounds all produced zero new claims."""
        threshold = self.state.config.saturation_threshold
        recent = angle.recent_claim_counts[-threshold:]
        if len(recent) >= threshold and all(c == 0 for c in recent):
            angle.saturated = True
            self.state.log(
                "specialist",
                f"Angle '{angle.topic}' saturated: {threshold} consecutive zero-claim rounds",
            )
            await self.bus.emit(AngleSaturated(angle_id=angle.id))

        # Also saturate if we hit the hard cap on search rounds
        # Use effective_max_rounds if rabbit holes granted bonus rounds
        max_rounds = max(
            self.state.config.max_search_rounds_per_angle,
            angle.effective_max_rounds,
        )
        if angle.search_rounds >= max_rounds and not angle.saturated:
            angle.saturated = True
            self.state.log(
                "specialist",
                f"Angle '{angle.topic}' saturated: hit max search rounds ({angle.search_rounds})",
            )
            await self.bus.emit(AngleSaturated(angle_id=angle.id))

    # ------------------------------------------------------------------
    # Cross-angle connection detection
    # ------------------------------------------------------------------

    def _detect_cross_angle_connections(
        self,
        new_findings: list[dict],
        current_angle: ResearchAngle,
        panel_spec: ActiveSpecialist,
    ) -> list[tuple[str, str]]:
        """Check if new findings mention topics from OTHER angles.

        Returns list of (new_sub_topic, current_angle_id) for genuinely new
        discoveries that don't already match an existing angle.
        """
        other_angles = [a for a in self.state.angles if a.id != current_angle.id]
        if not other_angles:
            return []

        discovered: list[tuple[str, str]] = []

        for finding in new_findings:
            claim_lower = finding.get("claim", "").lower()
            evidence_lower = finding.get("evidence", "").lower()
            combined = claim_lower + " " + evidence_lower

            for other in other_angles:
                # Check if any key terms from the other angle appear in this finding
                other_words = set(other.topic.lower().split())
                # Require at least 2 meaningful words to match (skip common words)
                skip_words = {"the", "of", "and", "in", "a", "to", "for", "on", "is", "at", "by"}
                meaningful = other_words - skip_words
                if len(meaningful) < 2:
                    continue

                matches = sum(1 for w in meaningful if w in combined)
                if matches >= 2:
                    panel_spec.interdisciplinary_hits += 1
                    self.state.cross_angle_connections.append(
                        {
                            "from_angle": current_angle.id,
                            "to_angle": other.id,
                            "claim": finding.get("claim", ""),
                            "specialist": panel_spec.specialist_id,
                        }
                    )

        # Caveat-text → new-angle extraction has been disabled (2026-05-11).
        # The heuristic was producing unbounded topic drift: a single
        # specialist caveat like "the Great Sphinx of Giza may require
        # further investigation" was being lifted as the topic of a spawned
        # angle, which cross_pollination then enriched with off-topic
        # search queries. A Sea Peoples run spent hours querying Sphinx
        # imagery before stalling. Cross-angle connections (above) still
        # populate state.cross_angle_connections — the only thing removed
        # is the unstructured caveat-to-topic pathway.
        return discovered

    # ------------------------------------------------------------------
    # Specialist pruning
    # ------------------------------------------------------------------

    async def _prune_specialists(self):
        """Remove specialists that consistently produce zero new claims."""
        config = self.state.config
        pruned: list[str] = []

        for panel_spec in self.state.panel:
            if not panel_spec.active:
                continue
            if (
                panel_spec.consecutive_zero_rounds >= config.prune_after_zero_rounds
                and panel_spec.interdisciplinary_hits == 0
                and len(self.state.active_specialists) > config.min_specialists
            ):
                panel_spec.active = False
                pruned.append(panel_spec.specialist_id)
                self.state.log(
                    "specialist",
                    f"Pruned specialist '{panel_spec.name}' ({panel_spec.specialist_id}): "
                    f"{panel_spec.consecutive_zero_rounds} zero rounds, "
                    f"score={panel_spec.contribution_score:.1f}",
                )

        for spec_id in pruned:
            self.emit_sse(
                {
                    "type": "status",
                    "content": f"Specialist '{spec_id}' pruned (no contributions)",
                }
            )
            await self.bus.emit(SpecialistPruned(specialist_id=spec_id))

    # ------------------------------------------------------------------
    # Specialist recruitment
    # ------------------------------------------------------------------

    async def _recruit_from_connections(
        self,
        cross_angle_topics: list[tuple[str, str]],
    ):
        """If cross-angle connections reveal a domain not covered by the panel,
        recruit a matching specialist from SPECIALIST_POOL."""
        if not cross_angle_topics:
            return

        config = self.state.config
        if len(self.state.active_specialists) >= config.max_specialists:
            return

        current_ids = {s.specialist_id for s in self.state.panel}
        combined_text = " ".join(topic for topic, _ in cross_angle_topics).lower()

        # Score pool specialists against the cross-angle text
        best_candidate = None
        best_score = 0
        for spec in SPECIALIST_POOL:
            if spec.id in current_ids:
                continue
            score = sum(1 for kw in spec.trigger_keywords if kw.lower() in combined_text)
            if score > best_score:
                best_score = score
                best_candidate = spec

        if best_candidate and best_score >= 2:
            new_panel_spec = ActiveSpecialist(
                specialist_id=best_candidate.id,
                name=best_candidate.name,
                domain=best_candidate.domain,
            )
            self.state.panel.append(new_panel_spec)
            self.state.log(
                "specialist",
                f"Recruited specialist '{best_candidate.name}' ({best_candidate.id}) "
                f"based on cross-angle connections (score={best_score})",
            )
            self.emit_sse(
                {
                    "type": "status",
                    "content": f"Recruited specialist '{best_candidate.name}' for emerging topic",
                }
            )
            await self.bus.emit(SpecialistRecruited(specialist_id=best_candidate.id))
