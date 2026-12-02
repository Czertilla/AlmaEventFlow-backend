# Event service

Read with the root `AGENTS.md`, which holds the cross-service conventions. This file is what is particular to `event`.

## Routes of a collective's principal

- `/event/v1/me/collectives/{collective_id}/...` routes that take a member, role, attendance or
  participation id depend on `verify_*_of_collective` (`event/dependency/principal.py`), not on
  `verify_collective_principal` alone: the principal must not reach another collective's rows.

## Page aggregates (API v2)

- **A page loads with one request** (of bounded data: "Page reads" in the root `AGENTS.md`). v1 is the CRUD of one resource, meant for the administration;
  what a screen shows is read through v2 read models that join the pieces on the server. Never add
  an N+1 on the client (a request per row, per member name, per location): the data is already in the
  service's own tables (`person`, `organization`, `location`, `member`, `role`, `event_stage`
  projections), so one query can carry it. A new page gets its own read model next to the others.
- The read side is `ViewRepo` (`event/repository/view.py`, read-only queries, no transactions of its
  own) behind `ViewUOW`, and four services: `FeedService` (`/v2/me/context`, `/v2/feed`,
  `/v2/feed/cards`, `/v2/feed/pending`), `EventPageService` (`/v2/events/{id}`),
  `CollectiveViewService` (`/v2/collectives/{id}/roster|events|attendance-matrix`, leader and
  superusers only through `verify_collective_principal`) and `AttendanceChangeService`
  (`PATCH /v2/attendances/{id}`). `viewer_context`/`roster_of` (`service/viewer.py`) and `read_window`
  (`service/window.py`) are shared by them.
- **Windows are keyset-paged, not offset-paged.** `direction=around|past|future` with an `anchor` day or
  an opaque `cursor` (`date|id`, base64) of the previous answer; `limit` is per side, `has_more_*` is
  exact (`limit + 1` rows are read), a change between two requests neither repeats nor skips an
  event. The order is `(date, id)`; events without a date are not in a window. List parameters
  are repeated keys (`status=a&status=b`): the frontend sets `axios.defaults.paramsSerializer =
  { indexes: null }`, so the generated client needs no per-call option.
- **The v1 lists of people are scoped to the caller's collectives.** `GET /event/v1/members` and `/attendances`
  (and `/{id}` of both) take `CollectiveScopeDep` (`event/dependency/scope.py`): the collectives the caller leads or
  belongs to as an active member, everything for a superuser, nothing for a caller without a person. `search` by name
  would otherwise tell any signed-in user who sits in which collective. A service method that reads these takes
  `scope=` as a required keyword; a router that already checks the collective (`/me/collectives/{id}/…`) passes a
  scope of that one collective. `rpc.event.shared-collective-subjects` (`service/visibility.py`) is the stricter question `profile` asks: active people only.
- **Visibility is decided on the server.** Everybody sees `active` events; any other status only the
  leaders of the collectives taking part (and superusers); a template is never in a window and only
  a leader opens its page. The places of a collective (names, marks, comments, roles) go to its
  leader, its members and superusers; counters are `null` for anyone else.
- **An unmarked place is `is_attended: null` in v2 reads and nowhere else.** The column is `NOT NULL`
  (`false` by default), so every v1 schema and DTO, the admin endpoints, the EDA events and the filters
  see `true` or `false`. `shown`/`shown_attendance` (`service/attendance_stats.py`) turn the stored
  value into `null` for a place that was never edited and is not verified (`MARKED` in `ViewRepo` is
  the same rule in SQL), and every v2 answer that carries a place goes through them. The client never
  works it out (no `edited_at` check): "not marked" is exactly `is_attended == null`. A new place is
  declared with `POST /v2/attendances`, whose answer already has that shape; the v1 `me` endpoint
  answers with the stored value.
- **The checklist («Чек-лист») is one request**: `GET /event/v3/me/todo` (`service/todo.py`) lists items with a stable
  `id` and a `kind` (`attendance`, `consent`, `fill_fields`, `onboarding`) and one payload per kind; `event` asks
  `profile` once per call (`rpc.profile.consent-todo`), and a source that does not answer goes to
  `unavailable` instead of failing the list. A new kind is a `TodoKind` value, its payload, its source
  in `TodoService` and, in the frontend, an entry of `utils/todoKinds.ts` and a renderer in
  `components/layout/TodoModal.vue` (`stores/todo.ts` holds the list; `TodoAlert` is the icon button with the count: in the home header on a phone, else fixed on the centre line of the toolbar, `--app-toolbar-h`, whose title keeps `--padding-end` free for it). The «Профиль» tab and the desktop avatar open `/profile`; there is no side menu.
  `member.activated_at` moves only when a membership becomes active again (trigger `member_activation`).
- `GET /v2/me/context` is the whole picture of an account at start: collectives it leads or belongs to,
  with names, `is_verified`, the membership and its roles. The frontend asks once per minute and
  account (`principal.fetchCollectives`, `force` to skip the cache) and never fetches a collective by id
  or `/me/members` any more.
- A card (`EventCard`) carries the place, the time (first and last stage), the caller's own places and
  the counters of their collectives. `PATCH /v2/attendances/{id}` answers with the changed place and the
  counters of its participation, the frontend patches its store (`applyAttendanceChange`) and
  loads nothing. The member of the place may mark and comment until it is verified; the leader of the
  collective and superusers may set anything, `is_verified` included.
- **What the live updates of 0.5.1/0.5.2 (SSE or long polling) can rely on, and what they cannot:**
  rows have stable ids and every response of a mutation has the shape of the aggregate it changes, so
  a push can carry the same `AttendanceChanged` or only "event X changed" and the client re-reads
  `GET /v2/feed/cards?id=...` (a batch, any number of cards, one request). `EventCard.updated_at`
  (`max(event.edited_at ?? created_at, the latest change of a place of its participations)`) is the
  version to compare two copies by (`eventCalendar.upsertCards`). It does **not** move when a place is
  deleted or a member leaves: a push needs a tombstone (`deleted`, id) for those, and polling by
  `edited_at` alone would miss them. The in-memory broker lives in one process (`--workers 1`); a
  second worker needs Redis pub/sub or Kafka for the fan-out.

## Collective confirmation

- A collective is confirmed by the administration, and **event owns that flag** (`collective.is_verified`,
  the projection of org that event enforces: a leader of an unconfirmed collective cannot create events,
  `403 COLLECTIVE_NOT_VERIFIED`; a superuser can). org knows nothing of it: a new collective starts
  unconfirmed and the flag is never sent in an organization event, so a rename in org cannot reset it.
- `GET /event/v1/collectives` (superusers; filters `is_verified`, `search` by name, `principal_id[__in]`,
  `id[__in]`, order `name|is_verified`) and `PATCH /event/v1/collectives/{id}` with `{is_verified}`. The
  admin page of collectives lists org's rows and asks `id__in` of event for the flags (two requests); its
  `Подтверждён` filter first takes the ids from event, then asks org for them. The field is hidden in the
  creation form: event learns of a new collective from the organization event, a moment after it.

## Collective profile

- `GET /event/v2/collectives/{id}/profile?date_from&date_to` is the member profile of a whole roster
  (`service/collective_profile.py`, the same period rules and `COUNTED_STATUSES` as
  `service/member_profile.py`; rows come from `AttendanceRepo.collective_history`, mapped by the shared
  `attendance_stats.to_item` and rolled up per day, event, month, type and member). Access is the
  leader, the active members and superusers (`403 NOT_COLLECTIVE_MEMBER`); `can_manage` is the leader
  and superusers. A place is a declared attendance row of the collective's participation, so an event
  nobody was declared to does not appear. The member list holds the active members and, for the leader and
  superusers only, the former ones who have rows in the period. `rate` of the summary and of a member is `attended / past` (unmarked
  count in `past`), while the UI colours a day by `attended / (attended + absent)`.
  The page reads it through v5 (`/v5/collectives/{id}/profile` and its paged `/profile/members`).

## Onboarding and live updates (ADR 0008)

- **A person joins a collective by agreement of both sides** (`service/onboarding.py`, `/event/v3/collectives`,
  `/event/v3/onboardings`): the candidate asks (`POST /collectives/{id}/onboarding`) or the leader of a confirmed
  collective invites a person with an account (`POST /collectives/{id}/invites`, `rpc.profile.person-accounts`), the
  other side accepts or declines, the opener may withdraw, both write. `onboarding` is the state (one open per pair,
  partial unique index), `onboarding_entry` the append-only feed of messages and decisions without foreign keys. The
  statuses are a closed machine (`enum/onboarding.py`: `requested`, `invited` open; `accepted`, `declined`,
  `withdrawn`, `expired`, `cancelled` final); expiry is lazy (`OnboardingRepo.expire_due` before every use). The
  acceptance makes the member with `ON CONFLICT DO NOTHING`, so a repeat makes none. A superuser reads every
  onboarding and adds members directly; leaders never do (`POST /event/v1/me/collectives/{id}/members` is
  superuser-only). Leader, member and former member cannot start one; the side that was refused waits
  `ONBOARDING_COOLDOWN_DAYS`, the other may open again at once. A closed intake, a person who blocks invitations and
  a person without an account are one `ONBOARDING_UNAVAILABLE`: the reason is never told. Limits are `ONBOARDING_*`
  settings counted in the database. A new code path that changes an onboarding writes its entry in the same
  transaction and calls `_Changes` so both sides hear of it. The candidate's request or acceptance may carry `consent`
  (the UI requires it when the collective has a policy, `GET /profile/v3/collectives/{id}/policy`, open to any verified
  user): it is kept on that decision's `onboarding_entry` (`consent`, `user_id`, `user_agent`) and, once the member is made, handed to profile over
  `rpc.profile.onboarding-consent`, which records a consent to the version in force when it was given
  (`consent_on_joining`, after `activated_at`, so `standing` counts it). A lost call only leaves a consent item in the checklist.
- The leader's contacts reach a candidate only through the visibility policy:
  `GET /profile/v3/persons/{id}/contacts` (the kinds `PersonalDataPolicy` allows the caller).
- **Live updates are "what changed", never the data** (`core/utils/live.py`, `api/v3/router/stream.py`). A service
  publishes after its commit with `live.publish(person_ids, LiveEvent(topic, id, deleted))`; topics are `todo` and
  `onboarding`, a `deleted` event is a tombstone. The stream `GET /event/v3/me/stream?ticket=` is opened with a
  one-time ticket (`POST /event/v3/me/stream/ticket`), sends a heartbeat and ends after `LIVE_STREAM_MAX_SECONDS`.
  `LIVE_HUB=memory` is one process (the monolith, one worker); several workers or `profile` reaching the streams of
  `event` need `LIVE_HUB=redis`. A publish never fails a request. The client (`stores/live.ts`) reconnects with a new
  ticket and falls back to polling; after any break it reads everything again. Traefik's `readTimeout` on `websecure`
  must stay above the stream's lifetime and no `buffering`/`compress` middleware may sit on `event` or `aef`.

## Collective settings (API v4)

- **A collective's settings are one document** (`collective_settings.data`, `dto/collective_settings.py`: `parse`
  over `defaults()`, `dump`, `merge_patch`): `reminders` (attendance, consent, fill_fields), `status_rules` (at most
  10) and `member_sort`. `GET/PATCH /event/v4/collectives/{id}/settings`: the leader and superusers write, active
  members read; a PATCH is a JSON merge patch (a list replaces) under a row lock, checked by `check_fragment`
  (422 `COLLECTIVE_SETTINGS_INVALID`). A new section is a key in `SECTIONS`, its parse and dump, and its schema in v4.
- **Presets** (`collective_settings_preset`, `/event/v4/presets`, `service/preset.py`) are parts of the document,
  public to everyone, the caller's own first. Applying one is the same merge patch, so what it leaves out stays. A
  leader may keep `COLLECTIVE_PRESETS_PER_USER`, counted only when one is made; a superuser's are unlimited and
  `is_official`; only a superuser changes `is_official` of any preset afterwards (`PATCH`, 403
  `PRESET_OFFICIAL_ADMIN_ONLY` for anyone else) and deletes anyone's. `GET /event/v4/settings-catalog` serves the
  `defaults` too, so a preset can be made without a collective (the admin page «Пресеты»). The author is the person who made it (`author_person_id`); the client shows the name only as far
  as its audience allows (`POST /profile/v2/persons/names`), else «Руководитель коллектива»; `author_label` is an
  optional signature next to it. The list filters by `search`, `mine`, `official` and `section` (a preset that holds
  every section named) on the server; the client applies a preset or saves the settings through a preview of the
  changed fields (`utils/settingsDiff.ts`), each of which can be left out.
- **Every saved change is in the history** (`collective_settings_change_log`, append-only, no FK so it outlives the
  collective): `_apply` writes the document before and after, the author (`author_person_id`, `by_superuser`) and
  the preset applied, if any, in the transaction of the change; a save that changes nothing writes nothing.
  `GET /event/v4/collectives/{id}/settings/history` (leader and superusers) pages it newest first by `revision`
  (`before`, `next_cursor`); the client diffs `before`/`after` with `utils/settingsDiff.ts`.
- **A condition of a status rule is one entry of `CONDITIONS`** (`service/status_conditions.py`: a label, a check over
  `EventFacts` and the facts it needs, each loaded once per collective and only when a rule needs it).
  `GET /event/v4/settings-catalog` serves the labels, so a new condition needs no change of the client.
- **Reminders and status rules run in `CollectiveAutomationWorker`** (`worker/automation.py`, every
  `AUTOMATION_POLL_SECONDS`, started by `EventContextManager`, which the monolith also runs). Each tick claims due
  collectives (`reminders_due_at`, `statuses_due_at`) with `FOR UPDATE SKIP LOCKED`, moves the due time and commits
  before the work, so several processes never take the same collective. Every reminder is a row of the append-only
  `collective_reminder_log`: the interval of a rule (per person and target) and the bell's cooldown
  (`REMINDER_MANUAL_COOLDOWN_MINUTES`, 429 `REMINDER_COOLDOWN` with `Retry-After`) are counted there. Consent and
  fill-fields come from `profile` over `rpc.profile.collective-pending`, outside any transaction. Notifications
  are `collective.reminder` in notify's matrix.
- **A status rule moves an event once** (`event_status_transition_log`, append-only, deduped by event and the pair
  of statuses) through `EventService._update` and `_publish_activation`, so the announcements of a manual change
  follow. The rules of an event are its organizer's when that is a collective, else those of the collective that
  joined it first; an event without stages counts from midnight of its date in `DISPLAY_TIMEZONE`.
- **The order of members** is the collective's `member_sort`, applied on the server:
  `GET /event/v4/collectives/{id}/roster` (`RosterRepo.ordered`) sorts in SQL and pages by keyset (`limit`, `cursor`,
  `search` over names and role names, `member_id`). A row is a member, or a member and a role when `duplicates` is
  `each`; the cursor carries a fingerprint of the order, so a cursor of a changed order is 422
  `ROSTER_CURSOR_INVALID` and the client starts over. `joined_at` is the first joining (`created_at`), or the last
  return (`activated_at`) when `reset_on_return` is on.

## Member pages (API v5)

- **No screen reads a collective's whole member list in one answer** (the unpaged v2 `roster`, `attendance-matrix`,
  `profile` and `/v2/events/{id}` stay for older clients). v5 pages by member with the same keyset as the v4 roster,
  all through `read_roster` (`service/roster.py`) over `RosterRepo.ordered`: `order=collective` is `member_sort`,
  `name` and `roles` (+ `role_order`) are a reader's own order (`personal_spec`), sorted in SQL like the collective's;
  former members always come last. Filters are in the repository too: `search`, `is_active` (omitted is both),
  `role_id` (a member holding one of them, or none at all), `member_id`, `not_declared_to` / `declared_to` (a place
  in a participation). The client never sorts or filters a page.
- `GET /v5/collectives/{id}/roster` (leader, active members, superusers) carries `roles` of the collective with
  every page. `GET /v5/collectives/{id}/attendance-matrix` (leader, superusers) is the v2 event window crossed
  with a page of members (`member_limit`, `member_cursor`): `attendances` are only those of the page. More members
  for the loaded events are asked with the range of their dates (no day limit in v5, 500 events at most); more
  events for the loaded members with the event cursor and the member pages from the start.
- `GET /v5/collectives/{id}/profile` is the v2 profile without `members` and with `member_total`;
  `/profile/members` pages its members with their counts (`RosterPeriodDTO`: the counts are SQL over the same
  period and `COUNTED_STATUSES`, a former member without a place in the period is left out; `order=rate` is
  `attended / past`, best first, then the most places, as an integer key so the cursor stays exact).
- `GET /v5/events/{id}` is the event page without places: per participation `attended_count`, `total_count`,
  `unmarked_count`, `unverified_count` and the caller's `my_attendance`. The places come from
  `GET /v5/participations/{id}/attendances` (leader, members of the collective, superusers; an event the caller
  may not see is a 404) in the roster's order; members to add are the v5 roster with `not_declared_to`.
