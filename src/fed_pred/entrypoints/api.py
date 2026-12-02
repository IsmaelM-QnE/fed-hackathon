from __future__ import annotations

import asyncio
import json
from collections import Counter
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from fed_pred.domain.anonymizer import build_anonymized_prompt
from fed_pred.domain.exceptions import FedPredError
from fed_pred.domain.banks import BANKS
from fed_pred.infrastructure.storage import (
    JsonEvaluationRepository, JsonlPredictionCheckpointStore, JsonPacketRepository, bank_paths,
)

_DEFAULT_ROOT = Path(__file__).resolve().parents[3]


def _build_state_payload(root: Path, bank: str = "fed") -> dict[str, Any]:
    paths = bank_paths(root, bank)
    eval_repo = JsonEvaluationRepository(paths.results)
    checkpoints_store = JsonlPredictionCheckpointStore(paths.checkpoints)
    state = eval_repo.load_run_state()
    checkpoints = checkpoints_store.load()
    counts = Counter((item.round_id, item.model_name) for item in checkpoints)
    tokens_by_round: dict[str, dict[str, int]] = {}
    for item in checkpoints:
        bucket = tokens_by_round.setdefault(
            f"{item.round_id}:{item.model_name}",
            {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0, "count": 0},
        )
        bucket["input_tokens"] += item.input_tokens
        bucket["cached_input_tokens"] += item.cached_input_tokens
        bucket["output_tokens"] += item.output_tokens
        bucket["count"] += 1
    return {
        "run_state": state,
        "checkpoint_counts": [
            {"round_id": r, "model_name": m, "count": c} for (r, m), c in sorted(counts.items())
        ],
        "token_summary": tokens_by_round,
    }


def create_app(root: Path | None = None) -> FastAPI:
    """Create the FastAPI REST + SSE dashboard backend for a repository root."""
    workspace = (root or _DEFAULT_ROOT).resolve()
    app = FastAPI(title="FOMC Point-in-Time Predictor API", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["GET"],
        allow_headers=["*"],
    )

    def checked(bank: str) -> str:
        if bank not in BANKS:
            raise HTTPException(status_code=404, detail=f"Unknown central bank: {bank}")
        return bank

    def packet_repo(bank: str) -> JsonPacketRepository:
        return JsonPacketRepository(bank_paths(workspace, checked(bank)).packets)

    def checkpoint_store(bank: str) -> JsonlPredictionCheckpointStore:
        return JsonlPredictionCheckpointStore(bank_paths(workspace, checked(bank)).checkpoints)

    def eval_repo(bank: str) -> JsonEvaluationRepository:
        return JsonEvaluationRepository(bank_paths(workspace, checked(bank)).results)

    @app.get("/api/banks")
    def list_banks() -> dict[str, Any]:
        banks = []
        for code, profile in BANKS.items():
            try:
                dates = sorted(packet.decision_date for packet in packet_repo(code).load())
            except FedPredError:
                dates = []
            has_ai = any(item.round_id != "baseline" for item in checkpoint_store(code).load())
            banks.append({
                **profile.metadata(),
                "meetings": len(dates),
                "first_decision": dates[0].isoformat() if dates else None,
                "last_decision": dates[-1].isoformat() if dates else None,
                "has_ai": has_ai,
            })
        return {"banks": banks}

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/state")
    def get_state(bank: str = "fed") -> dict[str, Any]:
        return _build_state_payload(workspace, checked(bank))

    @app.get("/api/evaluation")
    def get_evaluation(bank: str = "fed") -> dict[str, Any]:
        repo = eval_repo(bank)
        evaluation = repo.load_evaluation()
        error_analysis = repo.load_error_analysis()
        if not evaluation:
            return {"total_meetings": 0, "models": [], "shared_meeting_ids": [], "shared_comparison": [], "timeline": [], "error_analysis": []}
        return {**evaluation, "error_analysis": error_analysis.get("models", [])}

    @app.get("/api/meetings")
    def list_meetings(bank: str = "fed") -> dict[str, Any]:
        try:
            packets = packet_repo(bank).load()
        except FedPredError:
            return {"meetings": []}
        predictions = checkpoint_store(bank).load()
        by_meeting: dict[str, list[dict[str, Any]]] = {}
        for pred in predictions:
            by_meeting.setdefault(pred.meeting_id, []).append(pred.to_dict())
        items = []
        for packet in sorted(packets, key=lambda p: p.decision_date):
            items.append({
                "meeting_id": packet.meeting_id,
                "decision_date": packet.decision_date.isoformat(),
                "cutoff_date": packet.cutoff_date.isoformat(),
                "ground_truth": packet.ground_truth.to_dict(),
                "derived_features": dict(packet.derived_features),
                "audit": dict(packet.audit),
                "prev_statement_date": (
                    packet.prev_statement.meeting_date.isoformat() if packet.prev_statement else None
                ),
                "predictions": by_meeting.get(packet.meeting_id, []),
            })
        return {"meetings": items}

    @app.get("/api/meetings/{meeting_id}")
    def get_meeting_detail(meeting_id: str, bank: str = "fed") -> dict[str, Any]:
        try:
            packets = packet_repo(bank).load()
        except FedPredError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        match = next((p for p in packets if p.meeting_id == meeting_id), None)
        if match is None:
            raise HTTPException(status_code=404, detail=f"Meeting {meeting_id} not found")
        preds = [p.to_dict() for p in checkpoint_store(bank).load() if p.meeting_id == meeting_id]
        return {
            "packet": match.to_dict(),
            # The anonymizer only knows Fed statements and series, so other banks expose no prompt.
            "prompts": {
                "v1": build_anonymized_prompt(match, "v1"),
                "v2": build_anonymized_prompt(match, "v2"),
            } if bank == "fed" else {},
            "predictions": preds,
        }

    @app.get("/api/stream")
    async def stream_state() -> StreamingResponse:
        async def event_generator():
            last_serialized = ""
            while True:
                payload = _build_state_payload(workspace)
                serialized = json.dumps(payload, sort_keys=True)
                if serialized != last_serialized:
                    last_serialized = serialized
                    yield f"event: state\ndata: {serialized}\n\n"
                else:
                    yield ": keepalive\n\n"
                await asyncio.sleep(1.5)

        return StreamingResponse(event_generator(), media_type="text/event-stream")

    return app


app = create_app()
