"""
In-memory health tracking for /status. Not persisted: it resets on restart,
which is fine since it describes the bot's *current* running state.
"""
import datetime
from dataclasses import dataclass, field

NOT_CHECKED = object()  # sentinel: the feature hasn't been checked yet


@dataclass
class HealthTracker:
    last_check: datetime.datetime | None = None
    # feature name -> error message from its latest check, or None if it succeeded
    errors: dict[str, str | None] = field(default_factory=dict)

    def record(self, feature: str, error: Exception | None) -> None:
        self.errors[feature] = str(error) if error is not None else None

    def status_of(self, feature: str):
        """Returns NOT_CHECKED, None (healthy), or the latest error message."""
        return self.errors.get(feature, NOT_CHECKED)
