"""Rules that hold for every input: Hypothesis looks for one that breaks them.

The same inputs in every run (``derandomize``) and no limit of time, so that a slow computer fails nothing.
"""

from hypothesis import HealthCheck, settings

settings.register_profile(
    "omen", max_examples=300, derandomize=True, deadline=None, database=None,
    # ``no_dns`` and the like are the same for every input.
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)
settings.load_profile("omen")
