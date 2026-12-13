"""Runs a test suite of the simulator to its end."""

import json

from app.dal import simulator_dal
from app.features.simulator.suite_runner import run_suite_stream


async def run_suite(suite_id: str) -> dict:
    """The stored run."""
    *_, last = [event async for event in run_suite_stream(suite_id)]
    return await simulator_dal.get_run(json.loads(last.removeprefix("data: "))["run_id"])
