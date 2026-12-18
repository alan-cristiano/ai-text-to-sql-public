import json
from dataclasses import dataclass
from pathlib import Path

DATASET_PATH = Path(__file__).with_name("dataset.json")


@dataclass(frozen=True)
class EvalCase:
    id: str
    question: str
    sql: str
    ordered: bool = False


def load_dataset(path: Path = DATASET_PATH) -> list[EvalCase]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return [EvalCase(**item) for item in raw]
