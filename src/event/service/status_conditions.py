from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from event.dto.collective_settings import StatusCondition


class Fact(StrEnum):
    """What a condition reads about an event; each is loaded once for all the
    events of a collective, and only when some rule needs it."""

    UNMARKED = "unmarked"


@dataclass(frozen=True, slots=True)
class EventFacts:
    location_id: UUID | None
    has_stages: bool
    unmarked: int = 0


@dataclass(frozen=True, slots=True)
class ConditionSpec:
    label: str
    check: Callable[[EventFacts], bool]
    needs: frozenset[Fact] = frozenset()


CONDITIONS: dict[StatusCondition, ConditionSpec] = {
    StatusCondition.NONE: ConditionSpec("Всегда", lambda _: True),
    StatusCondition.HAS_LOCATION: ConditionSpec(
        "Указано место", lambda facts: facts.location_id is not None
    ),
    StatusCondition.HAS_STAGES: ConditionSpec(
        "Есть этапы", lambda facts: facts.has_stages
    ),
    StatusCondition.ALL_MARKED: ConditionSpec(
        "Все отметились",
        lambda facts: facts.unmarked == 0,
        frozenset({Fact.UNMARKED}),
    ),
}


def needed(conditions: set[StatusCondition]) -> set[Fact]:
    return {fact for condition in conditions for fact in CONDITIONS[condition].needs}
