from dataclasses import dataclass
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy.ext.asyncio import AsyncEngine
from support import event_seed as seed
from support.http import principal

V5 = "/event/v5"


@dataclass
class World:
    leader: UUID
    mem: UUID
    choir: UUID
    tenor: UUID
    bass: UUID
    events: dict[str, seed.Seeded]


async def _world(engine: AsyncEngine) -> World:
    leader = await seed.person(engine, "Lead")
    mem = await seed.person(engine, "Mem")
    choir = await seed.collective(engine, "Choir", leader)
    mem_member = await seed.member(engine, mem, choir)
    abramov = await seed.member(engine, await seed.person(engine, "Abramov"), choir)
    gone = await seed.member(
        engine, await seed.person(engine, "Gone"), choir, active=False
    )
    zeta = await seed.member(engine, await seed.person(engine, "Zeta"), choir)
    tenor = await seed.role(engine, choir, "Tenor", [mem_member])
    bass = await seed.role(engine, choir, "Bass", [zeta])
    events: dict[str, seed.Seeded] = {}
    for offset in range(-2, 2):
        event = await seed.event(engine, f"E{offset:+d}", seed.day(offset), [choir])
        events[f"E{offset:+d}"] = event
        for member in (mem_member, abramov):
            await seed.attendance(
                engine, event.of(choir), member, offset < 0, marked=offset < 0
            )
    await seed.attendance(engine, events["E-1"].of(choir), gone, marked=True)
    return World(leader, mem, choir, tenor, bass, events)


def _surnames(rows: list[dict[str, Any]]) -> list[str]:
    return [r["member"]["person"]["surname"] for r in rows]


async def _walk(
    api: httpx.AsyncClient,
    url: str,
    headers: dict[str, str],
    key: str = "cursor",
    next_key: str = "next_cursor",
    **params: Any,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        query = {**params, **({key: cursor} if cursor else {})}
        page = await api.get(url, params=query, headers=headers)
        assert page.status_code == 200, page.text
        body = page.json()
        rows += body["rows"]
        cursor = body[next_key]
        if cursor is None:
            return rows


async def test_the_roster_pages_in_a_readers_order_and_filters_on_the_server(
    api: httpx.AsyncClient, event_engine: AsyncEngine
) -> None:
    world = await _world(event_engine)
    url = f"{V5}/collectives/{world.choir}/roster"
    leader = principal(person_id=world.leader)

    by_name = await _walk(api, url, leader, order="name", limit=2)
    by_roles = await _walk(
        api,
        url,
        leader,
        order="roles",
        role_order=[str(world.bass), str(world.tenor)],
        limit=3,
    )
    former = await _walk(api, url, leader, order="name", is_active="false")
    tenors = await _walk(api, url, leader, order="name", role_id=[str(world.tenor)])
    addable = await _walk(
        api,
        url,
        leader,
        order="name",
        not_declared_to=str(world.events["E+0"].of(world.choir)),
    )
    first = await api.get(url, params={"order": "name", "limit": 1}, headers=leader)
    other_order = await api.get(
        url,
        params={"order": "roles", "cursor": first.json()["next_cursor"]},
        headers=leader,
    )
    member = await api.get(url, headers=principal(person_id=world.mem))
    stranger = await api.get(url, headers=principal(person_id=world.choir))

    assert _surnames(by_name) == ["Abramov", "Mem", "Zeta", "Gone"]
    assert _surnames(by_roles) == ["Zeta", "Mem", "Abramov", "Gone"]
    assert [r["role_id"] for r in by_roles[:2]] == [str(world.bass), str(world.tenor)]
    assert _surnames(former) == ["Gone"]
    assert _surnames(tenors) == ["Abramov", "Mem", "Gone"]
    assert _surnames(addable) == ["Zeta", "Gone"]
    assert [r["name"] for r in first.json()["roles"]] == ["Bass", "Tenor"]
    assert other_order.status_code == 422
    assert other_order.json()["detail"] == "ROSTER_CURSOR_INVALID"
    assert member.status_code == 200
    assert stranger.status_code == 403


async def test_the_matrix_pages_by_member_and_carries_their_places_only(
    api: httpx.AsyncClient, event_engine: AsyncEngine
) -> None:
    world = await _world(event_engine)
    url = f"{V5}/collectives/{world.choir}/attendance-matrix"
    leader = principal(person_id=world.leader)
    window = {"anchor": seed.iso(0), "limit": 2, "order": "name", "member_limit": 2}

    first = await api.get(url, params=window, headers=leader)
    body = first.json()
    second = await api.get(
        url,
        params={
            "date_from": seed.iso(-2),
            "date_to": seed.iso(1),
            "order": "name",
            "member_limit": 2,
            "member_cursor": body["next_member_cursor"],
        },
        headers=leader,
    )
    member = await api.get(url, headers=principal(person_id=world.mem))

    assert first.status_code == 200, first.text
    assert _surnames(body["rows"]) == ["Abramov", "Mem"]
    assert [e["name"] for e in body["events"]] == ["E-2", "E-1", "E+0", "E+1"]
    assert len(body["attendances"]) == 8
    assert [r["name"] for r in body["roles"]] == ["Bass", "Tenor"]
    rest = second.json()
    assert _surnames(rest["rows"]) == ["Zeta", "Gone"]
    assert rest["next_member_cursor"] is None
    assert [e["name"] for e in rest["events"]] == ["E-2", "E-1", "E+0", "E+1"]
    assert [a["is_attended"] for a in rest["attendances"]] == [False]
    assert member.status_code == 403


async def test_the_profile_lists_its_active_members_to_a_member_page_by_page(
    api: httpx.AsyncClient, event_engine: AsyncEngine
) -> None:
    world = await _world(event_engine)
    url = f"{V5}/collectives/{world.choir}/profile"
    member = principal(person_id=world.mem)
    period = {"date_from": seed.iso(-30), "date_to": seed.iso(0)}

    summary = await api.get(url, params=period, headers=member)
    by_rate = await _walk(
        api, f"{url}/members", member, order="rate", limit=1, **period
    )
    by_name = await _walk(api, f"{url}/members", member, order="name", **period)
    leader = principal(person_id=world.leader)
    lead_summary = await api.get(url, params=period, headers=leader)
    lead_names = await _walk(api, f"{url}/members", leader, order="name", **period)
    stranger = await api.get(
        f"{url}/members", headers=principal(person_id=world.choir)
    )

    body = summary.json()
    assert summary.status_code == 200, summary.text
    assert "members" not in body
    assert body["member_total"] == 3
    assert lead_summary.json()["member_total"] == 4
    assert body["collective"]["active_members"] == 3
    assert body["summary"]["attended"] == 4
    assert [
        (r["person"]["surname"], r["rate"], r["past"]) for r in by_rate
    ] == [("Abramov", 1.0, 2), ("Mem", 1.0, 2), ("Zeta", None, 0)]
    assert [r["person"]["surname"] for r in by_name] == ["Abramov", "Mem", "Zeta"]
    assert [r["person"]["surname"] for r in lead_names] == [
        "Abramov",
        "Mem",
        "Zeta",
        "Gone",
    ]
    assert by_name[1]["upcoming"] == 1
    assert stranger.status_code == 403


async def test_the_event_page_counts_places_and_pages_them(
    api: httpx.AsyncClient, event_engine: AsyncEngine
) -> None:
    world = await _world(event_engine)
    event = world.events["E-1"]
    participation = event.of(world.choir)
    member = principal(person_id=world.mem)

    page = await api.get(f"{V5}/events/{event.id}", headers=member)
    places = await _walk(
        api,
        f"{V5}/participations/{participation}/attendances",
        member,
        order="name",
        limit=2,
    )
    stranger = await api.get(
        f"{V5}/participations/{participation}/attendances",
        headers=principal(person_id=world.choir),
    )

    assert page.status_code == 200, page.text
    (item,) = page.json()["participations"]
    assert "attendances" not in item
    assert (
        item["attended_count"],
        item["total_count"],
        item["unmarked_count"],
        item["unverified_count"],
    ) == (2, 3, 0, 3)
    assert item["my_attendance"]["is_attended"] is True
    assert _surnames(places) == ["Abramov", "Mem", "Gone"]
    assert places[2]["attendance"]["is_attended"] is False
    assert {p["attendance"]["participation_id"] for p in places} == {str(participation)}
    assert stranger.status_code == 403
