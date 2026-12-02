from __future__ import annotations

import fcntl
import json
import os
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from fed_pred.domain.exceptions import FedPredError
from fed_pred.domain.leakage_guard import validate_packet_no_leakage
from fed_pred.domain.models import FomcMeetingPacket, JsonRecord, PredictionResult


@dataclass(frozen=True)
class BankPaths:
    """Where one central bank's dataset, checkpoints and results live under a workspace root."""
    packets: Path
    checkpoints: Path
    results: Path
    run_lock: Path
    evaluation_lock: Path
    raw: Path


def bank_paths(root: Path, bank: str = "fed") -> BankPaths:
    # The Fed keeps its original unprefixed locations so existing artifacts stay valid.
    if bank == "fed":
        return BankPaths(
            root / "data/pit/fomc_packets.json", root / "artifacts/predictions_cache.jsonl",
            root / "results", root / "artifacts/predictions_run.lock",
            root / "results/evaluation.lock", root / "data/raw",
        )
    return BankPaths(
        root / f"data/pit/{bank}_packets.json", root / f"artifacts/{bank}_predictions_cache.jsonl",
        root / f"results/{bank}", root / f"artifacts/{bank}_predictions_run.lock",
        root / f"results/{bank}_evaluation.lock", root / "data/raw",
    )


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
            file.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


@contextmanager
def file_lock(path: Path) -> Iterator[None]:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        yield


def _write_json(path: Path, value: JsonRecord | list[JsonRecord]) -> None:
    atomic_write_text(path, json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def _encode_checkpoint(prediction: PredictionResult) -> str:
    return json.dumps(prediction.to_dict(), ensure_ascii=False, allow_nan=False) + "\n"


class JsonPacketRepository:
    def __init__(self, path: Path) -> None:
        self.path = path

    def save(self, packets: Sequence[FomcMeetingPacket]) -> None:
        for packet in packets:
            validate_packet_no_leakage(packet)
        _write_json(self.path, [packet.to_dict() for packet in packets])

    def load(self) -> list[FomcMeetingPacket]:
        try:
            records = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(records, list):
                raise ValueError("Expected a JSON array")
            packets = [FomcMeetingPacket.from_dict(record) for record in records]
        except FileNotFoundError as error:
            raise FedPredError(f"Dataset {self.path} is missing. Run build-dataset first.") from error
        except (ValueError, KeyError, TypeError) as error:
            raise FedPredError(f"Invalid packet data in {self.path}") from error
        for packet in packets:
            validate_packet_no_leakage(packet)
        return packets


class JsonlPredictionCheckpointStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> list[PredictionResult]:
        try:
            contents = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        results = []
        for line_number, line in enumerate(contents.split("\n"), start=1):
            if not line.strip():
                continue
            try:
                results.append(PredictionResult.from_dict(json.loads(line)))
            except (ValueError, KeyError, TypeError) as error:
                raise FedPredError(f"Invalid checkpoint at {self.path}:{line_number}") from error
        return results

    def append(self, prediction: PredictionResult) -> None:
        # Keep readers on complete JSONL snapshots, with one writer per commit.
        with file_lock(self.path.with_suffix(".lock")):
            results = self.load()
            if any(result.key == prediction.key for result in results):
                return
            results.append(prediction)
            atomic_write_text(self.path, "".join(map(_encode_checkpoint, results)))


class JsonEvaluationRepository:
    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def _load(self, filename: str) -> JsonRecord:
        path = self.directory / filename
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Expected a JSON object")
        except FileNotFoundError:
            return {}
        except ValueError as error:
            raise FedPredError(f"Invalid JSON in {path}") from error
        return data

    def save_evaluation(self, evaluation: JsonRecord) -> None:
        _write_json(self.directory / "evaluation.json", evaluation)

    def load_evaluation(self) -> JsonRecord:
        return self._load("evaluation.json")

    def save_error_analysis(self, analysis: JsonRecord) -> None:
        _write_json(self.directory / "error_analysis.json", analysis)

    def load_error_analysis(self) -> JsonRecord:
        return self._load("error_analysis.json")

    def save_run_state(self, state: JsonRecord) -> None:
        _write_json(self.directory / "run_state.json", state)

    def load_run_state(self) -> JsonRecord:
        return self._load("run_state.json")
