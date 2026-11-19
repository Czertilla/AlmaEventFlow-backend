"""One-time job, run once after profile started to keep the heads of units:

    python -m org.bootstrap.republish
    python -m org.bootstrap.republish --dry-run
    python -m org.bootstrap.republish --collectives

The profile service opens the full name of the head of a university or a faculty
to every user, so it keeps their `principal_id`. A university or a faculty
announced before profile stored it carries no head there; this announces them
again. With `--collectives` the collectives go too, so that `event` learns their
university (the search of collectives filters by it).
"""

import argparse
import asyncio
from collections.abc import Awaitable, Callable, Sequence
from logging import basicConfig, getLogger

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from core.database.sqlalchemy import new_session
from core.schema.message.org import OrganizationData

logger = getLogger("org.bootstrap")

UNIT_TYPES = ("university", "faculty")

Publish = Callable[[list[OrganizationData]], Awaitable[object]]


async def announce(
    maker: async_sessionmaker[AsyncSession],
    publish: Publish,
    types: Sequence[str] = UNIT_TYPES,
    *,
    dry_run: bool = False,
) -> int:
    async with maker() as session:
        rows = (
            await session.execute(
                text(
                    "SELECT o.id, o.name, o.type, o.principal_id, "
                    "COALESCE(c.university_id, f.university_id) AS university_id "
                    "FROM organization o "
                    "LEFT JOIN collective c ON c.id = o.id "
                    "LEFT JOIN faculty f ON f.id = o.id "
                    "WHERE o.type = ANY(:types) ORDER BY o.id"
                ),
                {"types": list(types)},
            )
        ).all()
    organizations = [
        OrganizationData(
            id=row.id,
            name=row.name,
            type=row.type,
            principal_id=row.principal_id,
            university_id=row.university_id,
        )
        for row in rows
    ]
    if organizations and not dry_run:
        await publish(organizations)
    return len(organizations)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="only count")
    parser.add_argument(
        "--collectives", action="store_true", help="announce the collectives too"
    )
    return parser


def main() -> None:
    basicConfig(level="INFO", format="%(asctime)s %(message)s")
    args = _build_parser().parse_args()

    async def run() -> int:
        from core.broker.kafka import broker
        from org.api.kafka.pub.organization import on_organization_updated

        await broker.start()
        try:
            types = (*UNIT_TYPES, "collective") if args.collectives else UNIT_TYPES
            return await announce(
                new_session, on_organization_updated, types, dry_run=args.dry_run
            )
        finally:
            await broker.stop()

    count = asyncio.run(run())
    logger.info(
        "%d organization(s)%s", count, " counted" if args.dry_run else " announced"
    )


if __name__ == "__main__":
    main()
