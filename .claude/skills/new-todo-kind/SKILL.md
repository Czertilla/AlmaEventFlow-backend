---
name: new-todo-kind
description: Add an item kind to the checklist («Чек-лист», GET /event/v3/me/todo) on the backend and in the frontend. Use when a new kind of pending action has to appear in the user's checklist.
---

# New checklist kind

Rules: «The checklist» in `src/event/AGENTS.md`.

1. A `TodoKind` value and its payload schema and DTO.
2. Its source in `TodoService` (`event/service/todo.py`). A source in another service is asked once
   per call over RPC; one that does not answer goes to `unavailable`, it never fails the list.
3. Every item has a stable `id`; publish `live.publish(person_ids, LiveEvent("todo", id, deleted))`
   after the commit that changes it.
4. Frontend: an entry in `utils/todoKinds.ts` and a renderer in `components/layout/TodoModal.vue`
   (`stores/todo.ts` holds the list). The checklist fills a field in place, it never sends the person to
   a form.
5. Reminders for the kind (`collective_settings.reminders`) are a section of the settings document:
   `SECTIONS`, parse, dump and the v4 schema.
6. API test, contract snapshot of the new version, `npx vitest run`.
