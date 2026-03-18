# Scheduled Jobs

Human-readable definitions. Machine-readable schedule lives in `cron/schedule.md`.

## Daily Summary (07:00 local time)
Review `tasks/active.md` and `memory/summaries/` then send the user a morning briefing:
- What's on the agenda today
- Any overdue tasks
- A relevant insight or lesson from memory

## Weekly Reflection (Sunday 09:00 local time)
Review `reflection/lessons.md` and recently completed tasks, then:
- Update `planning/weekly_plan.md` for the coming week
- Summarize key wins and learnings from the past week
- Send the user a brief Sunday briefing

## Adding New Jobs
To add a cron job:
1. Add a human-readable description here in CRON.md
2. Add a machine-readable entry to `cron/schedule.md` (YAML format)
3. The scheduler will pick it up automatically on next reload
