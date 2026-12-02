from __future__ import annotations

import json
import re
import subprocess
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from fed_pred.domain.anonymizer import build_anonymized_prompt
from fed_pred.domain.exceptions import PredictionError
from fed_pred.domain.models import FomcMeetingPacket, JsonRecord, PredictionResult, RateDirection

_BACKOFF_SECONDS = (10, 20, 40, 80)
_RATE_LIMIT_RE = re.compile(r"\b429\b|rate[\s_-]*limit|too many requests|usage limit", re.IGNORECASE)
_PREDICTION_FIELDS = {"direction", "delta_bps", "confidence", "key_drivers", "reasoning"}
_ALLOWED_DELTAS = {-100, -75, -50, -25, 0, 25, 50, 75}


def _events(stdout: str) -> list[JsonRecord]:
    try:
        events = [json.loads(line) for line in stdout.split("\n") if line.strip()]
        if any(not isinstance(event, dict) for event in events):
            raise ValueError("Expected JSONL objects")
    except ValueError as error:
        raise PredictionError("Codex returned malformed JSONL") from error
    return events


def _prediction_payload(message: str) -> JsonRecord:
    try:
        data = json.loads(message)
        if not isinstance(data, dict) or set(data) != _PREDICTION_FIELDS:
            raise ValueError("Unexpected prediction fields")
        delta = data["delta_bps"]
        if type(delta) is not int or delta not in _ALLOWED_DELTAS:
            raise ValueError("Unsupported delta_bps")
        direction = RateDirection(data["direction"])
        if direction != RateDirection.from_delta(delta):
            raise ValueError("direction disagrees with delta_bps")
        confidence = data["confidence"]
        if type(confidence) not in (int, float) or not 0 <= confidence <= 1:
            raise ValueError("Invalid confidence")
        drivers = data["key_drivers"]
        if not isinstance(drivers, list) or not 1 <= len(drivers) <= 5 or any(
            not isinstance(driver, str) for driver in drivers
        ):
            raise ValueError("Invalid key_drivers")
        if not isinstance(data["reasoning"], str):
            raise ValueError("Invalid reasoning")
        return {**data, "direction": direction}
    except ValueError as error:
        raise PredictionError(f"Invalid Codex prediction: {error}") from error


def _parse_turn(events: list[JsonRecord]) -> tuple[JsonRecord, dict[str, int]]:
    message: str | None = None
    usage: dict[str, int] | None = None
    for event in events:
        if event.get("type") == "item.completed":
            item = event.get("item")
            if isinstance(item, dict) and item.get("type") == "agent_message":
                message = item.get("text")
        if event.get("type") == "turn.completed":
            usage = event.get("usage")
    if not isinstance(message, str) or not isinstance(usage, dict):
        raise PredictionError("Codex returned no completed prediction and usage")
    tokens = {}
    for name in ("input_tokens", "cached_input_tokens", "output_tokens"):
        count = usage.get(name, 0)
        if type(count) is not int or count < 0:
            raise PredictionError(f"Invalid Codex usage count: {name}")
        tokens[name] = count
    return _prediction_payload(message), tokens


class CodexPredictor:
    def __init__(
        self, model_name: str, schema_path: Path, prompt_version: str = "v1", timeout_seconds: int = 180,
    ) -> None:
        self.model_name = model_name
        self.schema_path = schema_path.resolve()
        self.prompt_version = prompt_version
        self.timeout_seconds = timeout_seconds

    def _command(self, directory: str) -> list[str]:
        return [
            "codex", "exec", "--sandbox", "read-only", "--ephemeral", "--skip-git-repo-check",
            "--ignore-user-config", "-m", self.model_name, "-c", 'model_reasoning_effort="low"',
            "-c", 'web_search="disabled"', "--disable", "shell_tool",
            "--output-schema", str(self.schema_path), "--json", "-C", directory, "-",
        ]

    def _run_turn(self, prompt: str) -> tuple[JsonRecord, dict[str, int]]:
        if not self.schema_path.is_file():
            raise PredictionError(f"Prediction schema is missing: {self.schema_path}")
        with TemporaryDirectory(prefix="fed_pred_isolated_") as directory:
            for delay in (*_BACKOFF_SECONDS, None):
                try:
                    result = subprocess.run(
                        self._command(directory), cwd=directory, input=prompt, capture_output=True,
                        text=True, encoding="utf-8", timeout=self.timeout_seconds, check=False,
                    )
                except (OSError, subprocess.TimeoutExpired) as error:
                    raise PredictionError(f"Could not run isolated Codex: {error}") from error

                if result.returncode != 0 and _RATE_LIMIT_RE.search(result.stderr):
                    failures = [result.stderr]
                else:
                    events = _events(result.stdout)
                    failures = [
                        json.dumps(event) for event in events if event.get("type") in {"error", "turn.failed"}
                    ]
                    if result.returncode == 0 and any(event.get("type") == "turn.completed" for event in events):
                        return _parse_turn(events)

                details = "\n".join((*failures, result.stderr)).strip()
                if _RATE_LIMIT_RE.search(details):
                    if delay is None:
                        raise PredictionError("Codex rate limit persisted after four retries")
                    sleep(delay)
                    continue
                message = details[-600:] or "No error details"
                raise PredictionError(f"Codex failed (exit {result.returncode}): {message}")
        raise AssertionError("Codex retry loop must return or raise")

    def predict(self, packet: FomcMeetingPacket, round_id: str) -> PredictionResult:
        prompt = build_anonymized_prompt(packet, self.prompt_version)
        start = monotonic()
        payload, usage = self._run_turn(prompt)
        return PredictionResult(
            meeting_id=packet.meeting_id,
            model_name=self.model_name,
            round_id=round_id,
            decision_date=packet.decision_date,
            prompt_version=self.prompt_version,
            prompt_hash=sha256(prompt.encode("utf-8")).hexdigest(),
            latency_ms=round((monotonic() - start) * 1000),
            **payload,
            **usage,
        )
