# End-to-end tests

They start the whole app with Docker Compose, use it like a person in a browser, over the API and from the bots, and
remove it again. Nothing leaves the computer: the model, Slack, Telegram, an MCP server of somebody else and the file
storage are stand-ins (`fakes/`). Which test proves which rule: [docs/testing/rules-e2e.md](../docs/testing/rules-e2e.md).

## Run them

Needed: Docker with Compose 2.24 or newer, Python 3.12 (or `uv`), and 2 GB of memory for the running app.

```sh
e2e/run.sh                          # everything
e2e/run.sh -k approval              # some; what comes after the options goes to pytest
e2e/run.sh suite/test_runs.py       # one file
e2e/run.sh --commit HEAD            # build from a commit, not from the working tree
e2e/run.sh --keep -k telegram       # leave the app running
e2e/run.sh --down                   # remove what --keep left
```

The app runs as the Compose project `omen-e2e`, beside a copy that you may be using: its own volumes, ports only on
127.0.0.1 (builder 24000, chat 24001, stand-ins 24002, to change with `E2E_BUILDER_PORT`, `E2E_CHAT_PORT` and
`E2E_FAKES_PORT`). No `.env` file is read. The images stay, so that the next run is fast.

After a failure, `e2e/artifacts/` has a screenshot of each page and the log of each service.

While the app runs after `--keep`, one test takes seconds:

```sh
cd e2e && .venv/bin/pytest suite/test_runs.py -k reload --headed
e2e/compose.sh logs workflow-worker
```

## Add one

- `suite/app.py` makes workflows, agents, positions and reviewers (`workshop`) and starts runs (`Api.start`).
  `screen(person, CHAT)` opens a signed-in browser. `suite/bots.py` is Telegram and Slack.
- Tell the model what to do: `model_says(word, call("send_money", to="Anna", amount=50, note=word), text("Paid."))` is
  for every conversation with this word in it. Take a new `tag()` as the word, then no test disturbs another.
- Look at what happened outside, not only at what the app says: `transfers(word)` is the money that was really sent.
- Never sleep. `expect(...)` and `wait_until(...)` wait for a state, with a limit.
- Break the rule once and see the test fail. Add a line to `docs/testing/rules-e2e.md`.

## Not covered

- A real model: whether it chooses well, and the differences between vendors.
- The real Slack and Telegram, and the sign-in through a real Supabase. So a sign-in that
  ends with a new password, second factor or role is tested only in `auth-gateway/tests/`: the made-up people have none to change.
- A proxy with HTTPS in front of the app, and the deployments in `deploy/` and `deployment/`.
- Links to download a file that an agent made: the app does not have them yet.
- A worker that is killed (`kill -9`) instead of restarted: the person is told only after the longest time of a job.
- What an app of its own tests: see `docs/testing/` and the `tests/` folder of each service.
