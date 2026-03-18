# Heartbeat Checklist

Interval: every 30 minutes
Active hours: 08:00–22:00 (local time)

## On each cycle, check:
- [ ] `tasks/active.md` — any stale or overdue tasks?
- [ ] `memory/daily/{today}.md` — has today's log been started?
- [ ] `cron/schedule.md` — any jobs due in the next 30 min?
- [ ] `memory/summaries/key_lessons.md` — anything to surface to the user?

## Response rules:
- If nothing needs attention → respond `HEARTBEAT_OK` (silent, no message sent)
- If something needs attention → compose a brief, friendly message to the user
- Always update `state/current_state.json` after each cycle with:
  - `last_heartbeat`: ISO timestamp
  - `heartbeat_result`: "ok" or "action_taken"
  - `notes`: brief summary of what was checked / acted on
