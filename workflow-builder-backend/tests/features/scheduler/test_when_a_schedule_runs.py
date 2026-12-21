"""When a schedule runs: never before its start or after its end, at the same time of day for good, and in UTC."""

from datetime import UTC, datetime, timedelta

import pytest
from croniter import croniter

from app.features.scheduler import scheduler, scheduler_loop

WF = "00000000-0000-0000-0000-0000000000f1"
START = "2090-01-30T12:00:00Z"  # far away, so that the present time plays no part


@pytest.fixture
def save(client, fake_db):
    fake_db.seed("workflows", {"id": WF, "name": "Report"})

    async def put(interval: str = "1d", start_at: str = START, **more):
        return await client.put(
            f"/workflows/{WF}/schedule", json={"interval_preset": interval, "start_at": start_at, **more},
        )

    return put


@pytest.fixture
def due(fake_db, fake_redis):
    """Let a schedule be due since ``ago``, and look once. Returns its row and the jobs."""
    async def look(interval: str, ago: timedelta, **more) -> tuple[dict, list]:
        at = (datetime.now(UTC) - ago).isoformat()
        fake_db.seed("workflow_schedules", {
            "id": "s-1", "workflow_id": WF, "enabled": True, "interval_preset": interval, "cron_expression": None,
            "prompt": "Report", "next_run_at": at, "end_at": None, "created_by": None, **more,
        })
        await scheduler_loop.run_cycle()
        return fake_db.rows("workflow_schedules")[0], fake_redis.jobs

    return look


def first(response) -> datetime:
    assert response.status_code == 200, response.text
    return datetime.fromisoformat(response.json()["next_run_at"])


# -- the first time --------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("interval,expected", [
    ("1m", "2090-01-30T12:01:00Z"), ("15m", "2090-01-30T12:15:00Z"), ("12h", "2090-01-31T00:00:00Z"),
    ("1d", "2090-01-31T12:00:00Z"), ("2w", "2090-02-13T12:00:00Z"),
    ("1M", "2090-02-28T12:00:00Z"),  # there is no 30 February
    ("1y", "2091-01-30T12:00:00Z"),
])
async def test_the_ready_intervals(save, interval, expected):
    assert first(await save(interval)) == datetime.fromisoformat(expected)


async def test_a_leap_day_a_year_later(save):
    assert first(await save("1y", "2088-02-29T00:00:00Z")) == datetime(2089, 2, 28, tzinfo=UTC)


@pytest.mark.parametrize("start_at", [
    "2090-01-01T12:00:00Z", "2090-01-01T14:00:00+02:00", "2090-01-01T07:00:00-05:00", "2090-01-01T12:00:00",
])
@pytest.mark.parametrize("cron,expected", [
    ("0 13 * * *", datetime(2090, 1, 1, 13, tzinfo=UTC)), ("0 12 * * *", datetime(2090, 1, 2, 12, tzinfo=UTC)),
])
async def test_the_same_moment_in_any_time_zone_is_the_same_schedule(save, start_at, cron, expected):
    """The times of a cron expression are UTC, also for a start that was given in another zone."""
    assert first(await save("custom", start_at, cron_expression=cron)) == expected


async def test_no_run_comes_before_the_start(save):
    """23:30 in New York is 04:30 UTC of the next day: midnight of that day is over."""
    at = first(await save("custom", "2090-01-01T23:30:00-05:00", cron_expression="0 0 * * *"))
    assert at == datetime(2090, 1, 3, tzinfo=UTC)


@pytest.mark.parametrize("day,hour", [("2090-03-25", 9), ("2090-03-27", 9), ("2090-10-28", 9), ("2090-10-30", 9)])
async def test_summer_time_moves_no_run(save, day, hour):
    """Around the two nights when Europe changes its clocks: a run neither doubles nor is left out."""
    times = croniter("0 9 * * *", datetime.fromisoformat(f"{day}T10:00:00+00:00"))
    expected = [times.get_next(datetime) for _ in range(3)]
    at, found = datetime.fromisoformat(f"{day}T10:00:00+00:00"), []
    for _ in range(3):
        at = scheduler.compute_next_run("custom", "0 9 * * *", at)
        found.append(at)
    assert found == expected and {t.hour for t in found} == {hour} and len({t.date() for t in found}) == 3


async def test_a_start_in_the_past_begins_now(save):
    before = datetime.now(UTC)
    at = first(await save("1h", "2020-01-01T00:00:00Z"))
    assert timedelta(hours=1) <= at - before < timedelta(hours=1, minutes=1)


# -- refused ---------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("body", [
    {"interval": "2d"}, {"interval": ""}, {"interval": "1D"}, {"interval": "custom"},
    *({"interval": "custom", "cron_expression": cron} for cron in (
        "", " ", "every day", "61 * * * *", "* * *", "0 0 31 2 *", "0 9 * * 1-5; rm", "\0", "😀" * 1000,
    )),
    {"end_at": START}, {"end_at": "2090-01-30T11:59:59Z"}, {"end_at": "2090-01-30T13:59:59+02:00"},
    {"end_at": "2090-01-30T11:00:00"},  # without a zone: UTC, as the start
    {"start_at": "tomorrow"}, {"start_at": ""}, {"start_at": None},
], ids=repr)
async def test_what_can_never_run_is_not_saved(save, fake_db, body):
    response = await save(**body)
    assert response.status_code == 422 and fake_db.rows("workflow_schedules") == []


# -- each further time -----------------------------------------------------------------------------------------------------------------------

async def test_every_day_stays_at_its_time(due):
    """The scheduler looks twice a minute, so it is always a little late. That must not add up."""
    ago = timedelta(seconds=25)
    row, jobs = await due("1d", ago)
    late = datetime.now(UTC) - ago + timedelta(days=1) - datetime.fromisoformat(row["next_run_at"])
    assert len(jobs) == 1 and abs(late) < timedelta(seconds=5)


@pytest.mark.parametrize("interval,step", [("1m", timedelta(minutes=1)), ("1h", timedelta(hours=1)), ("1d", timedelta(days=1))])
async def test_after_a_long_stop_one_run_makes_up_for_all(due, interval, step):
    row, jobs = await due(interval, 400 * step + timedelta(seconds=20))
    following = datetime.fromisoformat(row["next_run_at"]) - datetime.now(UTC)
    assert len(jobs) == 1 and timedelta() < following <= step and abs(step - timedelta(seconds=20) - following) < timedelta(seconds=5)
    await scheduler_loop.run_cycle()
    assert len(jobs) == 1


@pytest.mark.parametrize("interval", ["1M", "1y"])
async def test_after_years_too(due, interval):
    row, jobs = await due(interval, timedelta(days=1000))
    assert len(jobs) == 1 and datetime.fromisoformat(row["next_run_at"]) > datetime.now(UTC)


@pytest.mark.parametrize("until_end,runs", [(timedelta(), 0), (timedelta(seconds=-1), 0), (timedelta(minutes=1), 1)])
async def test_nothing_runs_from_the_end_on(due, until_end, runs):
    end = datetime.now(UTC) + until_end
    row, jobs = await due("1d", timedelta(seconds=5), end_at=end.isoformat())
    assert len(jobs) == runs and row["enabled"] is bool(runs)


async def test_one_broken_schedule_holds_up_no_other(fake_db, fake_redis, due):
    fake_db.seed("workflow_schedules", {
        "id": "broken", "workflow_id": WF, "enabled": True, "interval_preset": "custom", "cron_expression": "nonsense",
        "next_run_at": "2020-01-01T00:00:00+00:00", "end_at": None,
    })
    await due("1d", timedelta(seconds=5))
    assert len(fake_redis.jobs) == 1


async def test_one_that_is_not_due_or_switched_off_does_not_run(due, fake_redis):
    await due("1d", -timedelta(minutes=1))
    await due("1d", timedelta(minutes=1), id="s-2", enabled=False)
    assert fake_redis.jobs == []
