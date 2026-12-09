"""Settings from environment variables, with a minimal .env loader (no extra dependency)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ONTOLOGY_FILE = ROOT / "ontop/input/ontology.ttl"


def load_dotenv(path: Path = ROOT / ".env") -> None:
    """Copy KEY=VALUE lines from .env into os.environ.

    Variables already set in the environment win (CI injects secrets that way).
    Empty values are skipped: an empty ANTHROPIC_API_KEY would otherwise shadow
    other credential sources the SDK can use.
    """
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.removeprefix("export ").split("=", 1)
        key, value = key.strip(), value.strip()
        if value[:1] in ("'", '"'):
            value = value[1:].split(value[0], 1)[0]
        else:
            value = value.split(" #", 1)[0].strip()
        if value and key not in os.environ:
            os.environ[key] = value


@dataclass(frozen=True)
class Settings:
    sparql_endpoint: str
    model: str
    effort: str
    max_turns: int

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        return cls(
            sparql_endpoint=os.environ.get("SPARQL_ENDPOINT", "http://localhost:8080/sparql"),
            model=os.environ.get("AGENT_MODEL", "claude-opus-5-5"),
            effort=os.environ.get("AGENT_EFFORT", "high"),
            max_turns=int(os.environ.get("AGENT_MAX_TURNS", "30")),
        )
