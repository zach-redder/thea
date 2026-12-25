# 0022: Running and health data come from Garmin, not Strava

**Status:** accepted, 2026-12-25

## Context

Zach wants THEA to know their running progress, steps and health. Runs are on both
Garmin Connect and Strava.

## Decision

Read Garmin Connect through its **Personal API**: a key Zach creates, read-only,
for their own data, no approval needed.

- **Strava is out.** Its [API policy](https://www.strava.com/legal/api_policy)
  (June 2026, section 5.3) bans using its data in "the operation of any AI
  Application", including putting it in a context window, with no exception for
  personal use. It also needs a subscription and has no sleep or daily health.
- **Garmin allows it.** Its [FAQ](https://developer.garmin.com/gc-developer-program/personal/personal-faq/)
  names personal insights and training recommendations as intended uses, and
  leaves it to the owner to know how an outside AI service treats the data.
- **No unofficial library.** Those sign in with the account password and broke
  when Garmin changed its login in March 2026.

## Consequences

- Two tools, `workouts` and `watch_health`, read live. A collector copies daily
  numbers into `stats.metrics` every hour (a month back after each start), so the
  Stats page and `get_stats` have them. A day the watch wasn't worn is a gap.
- What a tool returns goes to Claude, like everything else THEA reads. GPS
  tracks and start coordinates are never read out.
- The key lasts a year at most, then needs replacing in `.env`. The tool says so
  when Garmin refuses it.
- Field names come from Garmin's published spec. Garmin says they may change, and
  its rate limits aren't published.
