"""Unit tests for deterministic Python Temporal Engine."""

import json
from datetime import datetime
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest

from app.intelligence.llm import LLMClient
from app.intelligence.temporal import TemporalEngine


@pytest.fixture
def ref_now() -> datetime:
    """Fixed reference datetime in UTC+5:30 (India Standard Time)."""
    tz = ZoneInfo("Asia/Kolkata")
    # Saturday, Oct 3, 2026 at 14:30:00 (2:30 PM)
    return datetime(2026, 10, 3, 14, 30, 0, tzinfo=tz)


def test_in_two_minutes(ref_now: datetime) -> None:
    expr = "in two minutes"
    target, display, conf = TemporalEngine.resolve_expression(expr, ref_now)
    assert target is not None
    assert (target - ref_now).total_seconds() == 120
    assert display == "In 2 minutes"
    assert conf == "exact"


def test_in_five_minutes_digits(ref_now: datetime) -> None:
    expr = "in 5 minutes"
    target, display, conf = TemporalEngine.resolve_expression(expr, ref_now)
    assert target is not None
    assert (target - ref_now).total_seconds() == 300
    assert display == "In 5 minutes"
    assert conf == "exact"


def test_tonight_by_10(ref_now: datetime) -> None:
    expr = "tonight by 10"
    target, display, conf = TemporalEngine.resolve_expression(expr, ref_now)
    assert target is not None
    assert target.hour == 22
    assert target.minute == 0
    assert target.date() == ref_now.date()
    assert "Tonight @" in display
    assert conf == "exact"


def test_tomorrow_morning(ref_now: datetime) -> None:
    expr = "tomorrow morning"
    target, display, conf = TemporalEngine.resolve_expression(expr, ref_now)
    assert target is not None
    assert target.hour == 9
    assert target.minute == 0
    assert target.day == ref_now.day + 1
    assert "Tomorrow morning @" in display
    assert conf == "inferred"


def test_3rd_january(ref_now: datetime) -> None:
    expr = "3rd January"
    target, display, conf = TemporalEngine.resolve_expression(expr, ref_now)
    assert target is not None
    assert target.month == 1
    assert target.day == 3
    # Oct 2026 -> next Jan 3 is 2027
    assert target.year == 2027
    assert target.hour == 23
    assert target.minute == 59
    assert "Jan 3 @" in display


def test_next_friday(ref_now: datetime) -> None:
    expr = "next Friday"
    target, display, conf = TemporalEngine.resolve_expression(expr, ref_now)
    assert target is not None
    assert target.weekday() == 4  # Friday
    assert target > ref_now


def test_vague_weekend_clarification(ref_now: datetime) -> None:
    clarify_at, options = TemporalEngine.resolve_vague_window("this_weekend", ref_now)
    assert clarify_at is not None
    assert "Saturday 9:00 AM" in options
    assert "Sunday 9:00 AM" in options
    assert "No rush" in options


def test_vague_week_clarification(ref_now: datetime) -> None:
    clarify_at, options = TemporalEngine.resolve_vague_window("this_week", ref_now)
    assert clarify_at is not None
    assert any("9:00 AM" in opt for opt in options)
    assert "No rush" in options


def test_vague_later_today_clarification(ref_now: datetime) -> None:
    clarify_at, options = TemporalEngine.resolve_vague_window("later_today", ref_now)
    assert clarify_at is not None
    assert clarify_at > ref_now
    assert "No rush" in options


def test_validate_and_refine_reminder(ref_now: datetime) -> None:
    target, display, conf = TemporalEngine.validate_and_refine_reminder(
        task="Finish report",
        target_timestamp_str=None,
        raw_expr="tonight by 10",
        ref_now=ref_now,
    )
    assert target is not None
    assert target.hour == 22
    assert "Tonight @" in display


def test_cross_midnight_in_three_hours() -> None:
    tz = ZoneInfo("Asia/Kolkata")
    # 11:00 PM on Oct 3, 2026
    late_now = datetime(2026, 10, 3, 23, 0, 0, tzinfo=tz)
    target, display, conf = TemporalEngine.resolve_expression("in 3 hours", late_now)
    assert target is not None
    assert target.day == 4
    assert target.hour == 2
    assert target.minute == 0
    assert "Tomorrow morning @" in display
    assert conf == "exact"


def test_next_monday_when_today_is_monday() -> None:
    tz = ZoneInfo("Asia/Kolkata")
    # Monday, Oct 5, 2026 at 10:00 AM
    monday_now = datetime(2026, 10, 5, 10, 0, 0, tzinfo=tz)
    assert monday_now.weekday() == 0
    target, display, conf = TemporalEngine.resolve_expression("next Monday", monday_now)
    assert target is not None
    assert target.weekday() == 0
    assert (target.date() - monday_now.date()).days == 7
    assert target.hour == 9
    assert conf == "inferred"


def test_vague_deadline_sometime_this_week(ref_now: datetime) -> None:
    target, _display, conf = TemporalEngine.resolve_expression("sometime this week", ref_now)
    assert target is None
    assert conf == "inferred"

    clarify_at, options = TemporalEngine.resolve_vague_window("this_week", ref_now)
    assert clarify_at > ref_now
    assert "No rush" in options
    assert len(options) >= 3


def test_tonight_by_10_after_10pm_rolls_to_next_day() -> None:
    tz = ZoneInfo("Asia/Kolkata")
    late_now = datetime(2026, 10, 3, 23, 0, 0, tzinfo=tz)
    target, display, conf = TemporalEngine.resolve_expression("tonight by 10", late_now)
    assert target is not None
    assert target.day == 4
    assert target.hour == 22
    assert "Tomorrow @" in display
    assert conf == "exact"


def test_half_an_hour_and_tomorrow_afternoon_hour(ref_now: datetime) -> None:
    target_half, display_half, conf_half = TemporalEngine.resolve_expression("in half an hour", ref_now)
    assert target_half is not None
    assert (target_half - ref_now).total_seconds() == 1800
    assert display_half == "In 30 minutes"
    assert conf_half == "exact"

    target_tmrw, display_tmrw, conf_tmrw = TemporalEngine.resolve_expression("tomorrow at 4", ref_now)
    assert target_tmrw is not None
    assert target_tmrw.day == ref_now.day + 1
    assert target_tmrw.hour == 16
    assert "Tomorrow @" in display_tmrw
    assert conf_tmrw == "exact"


@pytest.mark.asyncio
async def test_multi_task_extraction_from_single_voice_dump(ref_now: datetime) -> None:
    tz = ZoneInfo("Asia/Kolkata")
    voice_dump = (
        "Finish reading chapter 4 tonight by 10. Submit final report 3rd Jan. "
        "Remind me to drink water in two minutes. Pick up laundry sometime this weekend. "
        "Note that the server IP moved to 10.0.0.5 and also buy coffee beans."
    )
    mock_llm_payload = {
        "summary": "Reading, report deadline, hydration, weekend laundry, and notes.",
        "clean_notes": ["Server IP moved to 10.0.0.5"],
        "action_items": ["Buy coffee beans"],
        "scheduled_reminders": [
            {"task": "Read chapter 4", "raw_time_expression": "tonight by 10"},
            {"task": "Submit final report", "raw_time_expression": "3rd Jan"},
            {"task": "Drink water", "raw_time_expression": "in two minutes"},
        ],
        "vague_reminders": [
            {"task": "Pick up laundry", "window": "this_weekend", "options": []},
        ],
    }

    client = LLMClient()
    client.client.chat = AsyncMock(return_value={"message": {"content": json.dumps(mock_llm_payload)}})

    extracted, is_degraded = await client.extract_dump(voice_dump, tz, ref_now=ref_now)
    assert is_degraded is False
    assert extracted.clean_notes == ["Server IP moved to 10.0.0.5"]
    assert extracted.action_items == ["Buy coffee beans"]
    assert len(extracted.scheduled_reminders) == 3
    assert extracted.scheduled_reminders[0].display_time == "Tonight @ 10:00 PM"
    assert extracted.scheduled_reminders[1].display_time == "Jan 3 @ 11:59 PM"
    assert extracted.scheduled_reminders[2].display_time == "In 2 minutes"
    assert len(extracted.vague_reminders) == 1
    assert extracted.vague_reminders[0].options == ["Saturday 9:00 AM", "Sunday 9:00 AM", "No rush"]
