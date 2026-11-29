---
name: release
description: Cut a release of AlmaEventFlow - bump the version in the backend and the frontend, write the in-app changelog («Что нового»), commit in the right order. Use when asked to release, bump the version or write release notes.
---

# Release

## Where the version lives

The backend carries `X.Y.Z-beta`, the frontend plain `X.Y.Z`.

- Backend: `pyproject.toml` `version` and the `alma-event-flow` entry of `uv.lock` (stored normalised,
  `X.Y.ZbN`). It feeds `Settings.VERSION` and the OpenAPI `info.version`.
- Frontend (submodule, branch `main`): `package.json`, both `version` fields of `package-lock.json`,
  `api_schema/openapi.json` `info.version` and the `OpenAPI spec version` header of
  `src/api/generated/almaEventFlow.ts` (both in the backend's `-beta` form; the settings page shows it).
- Before editing only the version string of the schema, dump the monolith OpenAPI with a throwaway
  script (`tests/contract/_openapi.PINNED_ENV` + `aef.app.app.app.openapi()`) and diff paths, params and
  schemas against `api_schema/openapi.json`. When they differ, run `npm run generate` against a running
  backend; when merging by hand, put new paths next to their service's paths and keep
  `components.schemas` sorted.

## Changelog (`frontend/public/changelog/`)

The in-app changelog is written for the **users of the app** (students, collective leaders, people
working in the admin panel), not for developers or operators. It is shown after every update, so it
reads like news.

- **What goes in:** what changes for the person using the app - a new feature, a changed behaviour, a
  fixed bug. A change the user cannot see gets no line, however big (refactors, tests, unnoticed
  speed-ups, clean-ups).
- **How it is written:** plain Russian, what the person can do now or no longer suffers from, in the
  words of the screen. Never: endpoint paths, HTTP codes, environment variables, migrations,
  deploy/Docker steps, names of services and libraries (Photon, Kafka, Traefik, Orval, ...), API
  versions, schema fields, ids. Say «профиль», not «подробная информация».
- **Where the technical side goes:** the commit message and the hand-over message to the maintainer
  (a migration to run, a new setting, an API change, a known limitation). No "Сервер и API" or
  "Развёртывание" sections.
- **Structure:** sections by what the user sees (`Мероприятия`, `Telegram-бот`, `Административная
  панель`, `Исправления`, ...); a release covers everything user-visible since the previous one. Take
  the user's requests and `git diff <last submodule bump>..HEAD` of the screens; check every "added"
  claim against the previous release.
- **Format** (the parser reads only this): `<version>.md` with `## <version> — <date>`, `### section`,
  `- item` and `**bold**`; no backticks, links or nested lists; the newest entry first in `index.json`.
  The dev server opens the entry by itself once `package.json` changes: a free check.

## Commits

Feature work first, then: frontend `chore(release): bump version to X.Y.Z` and
`docs(changelog): add the X.Y.Z release notes`; backend `chore(release): bump version to X.Y.Z-beta`
and `chore(frontend): bump submodule to X.Y.Z`. Push nothing without the owner's word: the submodule
pointer names frontend commits that exist only locally until then.
