# Org service

Read with the root `AGENTS.md`, which holds the cross-service conventions. This file is what is particular to `org`.

## Services

- `org`'s collective, faculty, university and organization services share `OrgEntityService`
  (`org/service/base.py`); a subclass only names its model, DTO, filter, not-found exception and
  UoW repository. Fire-and-forget `asyncio` tasks go through `core.utils.tasks.track`, or the loop
  may garbage-collect them.

## Org

- University, faculty and collective are joined-table children of `organization` and are written
  through ORM instances (`OrgEntityService`). A delete goes through the parent row
  (`SQLAlchemyRepository.delete_entity`): a Core `DELETE` of the subtype leaves the `organization` row
  typed `university` behind, an «university» with no row in `university` that cannot take a faculty
  (migration `c4e1b7a92d35` gave such orphans their rows back).
- A faculty or a collective points only at a `university` row: any other id is 404
  `UNIVERSITY_NOT_FOUND`, not a foreign key error (`UniversityLinkedService`). A university that still
  has faculties is not deleted, by the typed endpoint or by `DELETE /organizations/{id}`: 409
  `UNIVERSITY_HAS_FACULTIES` (the `ON DELETE CASCADE` of `faculty.university_id` would remove the
  `faculty` rows and leave their organizations behind). `POST /organizations` makes a plain
  organization whatever `type` it is sent. The admin pickers list universities and faculties through
  their own endpoints, never by `organization.type`.
