from dataclasses import asdict, dataclass, field
from typing import List, Optional


@dataclass
class RunReport:
    """Resumen serializable de una corrida del agente de alertas."""

    status: str
    engine_time: Optional[str] = None
    source: Optional[str] = None
    zones_alerted: List[str] = field(default_factory=list)
    zones_suppressed: List[str] = field(default_factory=list)
    channel: Optional[str] = None
    composer: Optional[str] = None
    llm_attempts: int = 0
    fallback_reason: Optional[str] = None
    cost_usd: float = 0.0
    message: Optional[str] = None
    detail: Optional[str] = None

    def to_dict(self) -> dict:
        """Return the report as a JSON-serializable dictionary."""
        return asdict(self)
