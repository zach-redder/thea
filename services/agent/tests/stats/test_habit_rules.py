"""Streaks and due days: pure functions, no database. 2026-12-24 is a Thursday."""

from datetime import date, timedelta

import pytest

from thea_agent.stats.aggregators import habit_stats, parse_frequency

TODAY = date(2026, 12, 24)


def days_ago(*offsets: int, status: str = "done") -> dict[date, str]:
    return {TODAY - timedelta(days=n): status for n in offsets}


@pytest.mark.parametrize(
    ("text", "days", "per_week"),
    [
        ("daily", 7, None),
        ("Every day", 7, None),
        ("weekdays", 5, None),
        ("weekends", 2, None),
        ("weekly", None, 1),
        ("3 times a week", None, 3),
        ("3x a week", None, 3),
        ("Mon, Wed, Friday", 3, None),
        ("when I feel like it", None, None),
        ("9 times a week", None, None),
        (None, None, None),
    ],
)
def test_frequencies(text: str | None, days: int | None, per_week: int | None) -> None:
    schedule = parse_frequency(text)
    assert (len(schedule.weekdays) if schedule.weekdays else None, schedule.per_week) == (days, per_week)


def test_today_still_open_does_not_break_a_daily_streak() -> None:
    stats = habit_stats(parse_frequency("daily"), days_ago(1, 2, 3), TODAY)
    assert (stats.streak, stats.best, stats.unit, stats.due, stats.today) == (3, 3, "day", True, None)
    assert habit_stats(parse_frequency("daily"), days_ago(0, 1, 2, 3), TODAY).streak == 4


def test_a_gap_breaks_it_and_the_best_is_kept() -> None:
    stats = habit_stats(parse_frequency("daily"), days_ago(1, 3, 4, 5), TODAY)
    assert (stats.streak, stats.best) == (1, 3)


def test_skipping_is_an_excuse_and_missing_is_not() -> None:
    excused = {**days_ago(0, 2), **days_ago(1, status="skipped")}
    assert habit_stats(parse_frequency("daily"), excused, TODAY).streak == 2
    missed = {**days_ago(0, 2), **days_ago(1, status="missed")}
    assert habit_stats(parse_frequency("daily"), missed, TODAY).streak == 1


def test_weekday_habits_ignore_the_weekend() -> None:
    # Thu 24, Wed 23, Tue 22, Mon 21, Fri 18
    stats = habit_stats(parse_frequency("weekdays"), days_ago(0, 1, 2, 3, 6), TODAY)
    assert stats.streak == 5
    assert not habit_stats(parse_frequency("weekends"), {}, TODAY).due


def test_weekly_targets_count_weeks_and_this_week_is_still_open() -> None:
    # The two full weeks before this one have three each; this week (from Mon 21) has one so far.
    logs = days_ago(1, 4, 6, 8, 11, 13, 15)
    stats = habit_stats(parse_frequency("3 times a week"), logs, TODAY)
    assert (stats.streak, stats.unit, stats.due) == (2, "week", True)
    met = habit_stats(parse_frequency("3 times a week"), {**logs, **days_ago(2, 3)}, TODAY)
    assert (met.streak, met.due) == (3, False)


def test_a_weekly_habit_done_today_still_shows_today() -> None:
    assert habit_stats(parse_frequency("weekly"), days_ago(0), TODAY).due


def test_no_schedule_means_never_due_and_no_streak() -> None:
    stats = habit_stats(parse_frequency("whenever"), days_ago(0, 1), TODAY)
    assert (stats.due, stats.streak, stats.done_30) == (False, 0, 2)


def test_recent_days_are_oldest_first_and_end_today() -> None:
    recent = habit_stats(parse_frequency("weekdays"), days_ago(1), TODAY).recent
    assert len(recent) == 14 and recent[-1].day == TODAY
    assert (recent[-2].status, recent[-1].status) == ("done", None)
    assert [r.due for r in recent[-7:]] == [True, False, False, True, True, True, True]
