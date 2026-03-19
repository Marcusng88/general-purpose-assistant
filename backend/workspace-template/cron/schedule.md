# Cron Schedule

Machine-readable schedule parsed by `backend/app/services/scheduler.py`.
Each entry is a YAML-like block. Do not change the key names.

- id: daily_summary
  cron: "0 7 * * *"
  tz: UTC
  prompt: "Run your daily summary job: review tasks/active.md and memory/summaries/, then send the user a morning briefing covering today's agenda, any overdue tasks, and a relevant insight from memory."

- id: weekly_reflection
  cron: "0 9 * * 0"
  tz: UTC
  prompt: "Run your weekly reflection: review reflection/lessons.md and tasks/completed.md, update planning/weekly_plan.md for the coming week, and send the user a brief Sunday briefing with key wins and learnings from the past week."
