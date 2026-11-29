# Telegram bot

Read with the root `AGENTS.md`, which holds the cross-service conventions. This file is what is particular to `bot`.

## Telegram bot

- Handlers live in `bot/tg/api/router/{command,callback,chat_member,message}`; `load_common` picks
  up every package's `router` and sorts them by `Router.name`. The private-chat catch-all is
  `message/fallback.py`, so it has to stay the last message router.
- **Every answer depends on who is asking.** `ActorDep` (`bot/tg/dependency/actor.py`) resolves an
  `ActorDTO`: `unlinked`, `linked` (nothing attached yet), `member` or `leader`, plus
  `is_superuser`. `roles_known` is `False` when `event` did not answer — then never say the person
  has no collectives. A new flow must cover all four states and a group message from an anonymous
  admin or a bot, where `data["user"]` is `None`. `aiogram3_di` hands a dependency only the
  parameters that have **no default**, so a provider cannot take `user: TGUser | None = None`.
- `UserUpdateMiddleware` registers every human who interacts, not only those who sent `/start`
  (a person tapping a button in a group has never opened the bot). The username hint is private
  chat only, once a week, after the real answer.
- Texts are `res/locales/HTML.<lang>.yml`; `bot/enum/locales.py` is generated from the English
  file with `python scripts/generate_locales.py`, never edited by hand. Quote the keys `yes`, `no`,
  `on`, `off` (YAML turns them into booleans). Do not use `lang`, `key` or `markup` as a phrase
  placeholder: they collide with the parameters of `Localization.get`.
  `tests/bot/test_bot_locales.py` guards key parity, placeholders, Telegram limits and HTML tags.
- Callback payloads are aiogram `CallbackData` classes (`bot/tg/enum/callbacks.py`, at most 64
  bytes). Never name a `StrEnum` member like a `str` method (`replace`, `format`, …). Answer
  callbacks through the injected `CallbackAnswer`; `CallbackAnswerMiddleware` closes every one, so a
  hand-written `callback.answer()` is a double answer.
- Telegram shows only the most specific command scope, so each scope's list must be complete.
  Group chats use `all_group_chats` / `all_chat_administrators`; a private chat gets its own
  `BotCommandScopeChat` per role from `CommandMenuService.refresh(actor)`.
- A collective has one official chat and a chat belongs to one collective (both columns are
  unique). `CollectiveChatService.setup` requires the bot and the caller to be admins of the chat
  and the caller to lead the collective; settings (announcements on/off, silent, pin, update-notice
  detail, language) belong to the binding. An edited announcement is followed by a one-line
  "updated" reply by default; with `detailed_updates` the reply names the event and lists the
  changes (`build_update_notice`).
- The location line of an announcement is a link (`links.map_url`, Yandex Maps): the pin when the
  request has both `location_lat` and `location_lon`, else a search for the text. The URL is built
  from the clipped label, so it shrinks with the fit steps.
- Time in announcements is a `<tg-time>` entity (each reader sees their own zone); delivery falls
  back to plain text and to link-less buttons when Telegram rejects either. Ephemeral replies
  (`reply_to_sender`) are for hints and refusals only and fall back to an ordinary reply.
- **The text inside `<tg-time>` is a fallback the bot formats itself**, so it must not depend on the
  host zone: `core/utils/tz.py` (`as_aware`, `localize`) reads a naive datetime as UTC and shows it in
  the stage's `timezone`, else in `DISPLAY_TIMEZONE` (IANA name, unset = the value's own zone). The
  `unix` attribute comes from `as_aware(...).timestamp()`, never from a naive `.timestamp()`. The
  event service's text notifications go through the same helper; set `DISPLAY_TIMEZONE` for `bot` and
  `event` (or `aef`) when users live in one zone.
- An announcement is a **rich message** (Bot API 10.1, `sendRichMessage`; `build_announcement_rich`
  → `TelegramDeliveryItem.rich_html`): a stage is one `▫️ time <b>name</b>` line (the same
  `announcement.stage_line` phrase as the text fallback, time first so the ranges start at one
  place), the lines of a day are one `<p>` joined by `<br>`, and when the stages start on different
  days (grouped in the stage's own `timezone`) each day gets `<hr/>` and an `<h5>` with a
  `<tg-time format="wD">` instead of a date glued to every time; the one exception is a stage that
  ends on another day, whose end carries its date. There is no table: Telegram gives a table's
  columns no width control (no `width`, `<col>`), so the name started mid-message. Rich HTML accepts
  only the tags of the Bot API's "rich message formatting options" (a line break is `<br>`, text
  newlines mean nothing), so its structure lives in code and the locale files keep the legacy HTML
  that `ALLOWED_TAGS` in `test_bot_locales.py` checks.
  `build_announcement_text` stays the fallback: `TelegramDeliveryService` sends or edits it when
  Telegram rejects the rich one (`_rich_rejected`), which is also how an announcement posted as
  plain text before keeps being edited. Rich limits: 32768 characters, 500 blocks, 20 table columns.
- Bot tests drive the real dispatcher: the `tg` fixture (`tests/bot/conftest.py`) with
  `tests/support/telegram.py`'s recording session. It fails a test whose handler raised, even
  though the error middleware swallowed it.
