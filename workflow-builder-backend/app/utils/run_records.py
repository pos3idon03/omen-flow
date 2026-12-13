"""The names of the events that the activity log has of a run's life, for everybody who asks how a run stands."""

STARTS = ("workflow_started", "workflow_resumed", "trigger_started")  # the last one: from Slack, Telegram or a webhook
FINAL = ("workflow_completed", "workflow_terminated")  # nothing comes after these but another run
OPEN_ENDS = ("workflow_error", "workflow_interrupted")  # it stopped working, and Live Runs still shows it
ENDS = (*FINAL, *OPEN_ENDS)
LIFE = (*STARTS, *ENDS)
