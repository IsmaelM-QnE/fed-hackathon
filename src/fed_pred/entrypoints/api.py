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
from fed_pred.infrastructure.storage import (
    JsonEvaluationRepository, JsonlPredictionCheckpointStore, JsonPacketRepository,
)

_DEFAULT_ROOT = Path(__file__).resolve().parents[3]


def _build_state_payload(root: Path) -> dict[str, Any]:
    eval_repo = JsonEvaluationRepository(root / "results")
    checkpoints_store = JsonlPredictionCheckpointStore(root / "artifacts/predictions_cache.jsonl")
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

    def packet_repo() -> JsonPacketRepository:
        return JsonPacketRepository(workspace / "data/pit/fomc_packets.json")

    def checkpoint_store() -> JsonlPredictionCheckpointStore:
        return JsonlPredictionCheckpointStore(workspace / "artifacts/predictions_cache.jsonl")

    def eval_repo() -> JsonEvaluationRepository:
        return JsonEvaluationRepository(workspace / "results")

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/state")
    def get_state() -> dict[str, Any]:
        return _build_state_payload(workspace)

    @app.get("/api/evaluation")
    def get_evaluation() -> dict[str, Any]:
        repo = eval_repo()
        evaluation = repo.load_evaluation()
        error_analysis = repo.load_error_analysis()
        if not evaluation:
            return {"total_meetings": 0, "models": [], "shared_meeting_ids": [], "shared_comparison": [], "timeline": [], "error_analysis": []}
        return {**evaluation, "error_analysis": error_analysis.get("models", [])}

    @app.get("/api/meetings")
    def list_meetings() -> dict[str, Any]:
        try:
            packets = packet_repo().load()
        except FedPredError:
            return {"meetings": []}
        predictions = checkpoint_store().load()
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
                "predictions": by_meeting.get(packet.meeting_id, []),
            })
        return {"meetings": items}

    @app.get("/api/meetings/{meeting_id}")
    def get_meeting_detail(meeting_id: str) -> dict[str, Any]:
        try:
            packets = packet_repo().load()
        except FedPredError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        match = next((p for p in packets if p.meeting_id == meeting_id), None)
        if match is None:
            raise HTTPException(status_code=404, detail=f"Meeting {meeting_id} not found")
        preds = [p.to_dict() for p in checkpoint_store().load() if p.meeting_id == meeting_id]
        return {
            "packet": match.to_dict(),
            "prompts": {
                "v1": build_anonymized_prompt(match, "v1"),
                "v2": build_anonymized_prompt(match, "v2"),
            },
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
