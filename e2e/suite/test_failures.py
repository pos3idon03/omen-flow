"""What goes wrong on the server is told, repeats nothing and is over soon: nobody waits hours for a run that is gone."""

import json
import re
import uuid

import pytest
from playwright.sync_api import Page, expect

from app import Api, tag
from outside import call, has_rights, model_says, records, release, text, transfers
from people import Person, someone
from stack import CHAT, compose, inside, sql, wait_until
from test_planning_goes_on import Planning, approve, choice_of, stop

SLOW = 60_000


def worker_dies() -> None:
    """As when the memory runs out: it can tell nobody."""
    compose("kill", "workflow-worker")
    compose("up", "--detach", "--no-deps", "--no-recreate", "--wait", "workflow-worker")


@pytest.fixture
def planning(workshop, screen):
    return Planning(workshop, screen)


def ask_agent(api: Api, agent: str, words: str, **more) -> dict:
    return api.post(f"/agents/{agent}/chat/start", {"message": words, "request_id": str(uuid.uuid4()), **more})


# -- The worker dies ------------------------------------------------------------


def test_a_plan_that_was_made_by_a_killed_worker_does_not_stay_at_work(planning):
    worker_dies()
    expect(stop(planning.page)).to_have_count(0, timeout=SLOW)
    planning.page.reload()
    expect(planning.page.get_by_role("textbox", name="Message")).to_be_enabled(timeout=SLOW)
    expect(stop(planning.page)).to_have_count(0)
    release(planning.word)


def test_a_plan_at_work_in_a_killed_worker_is_over_and_pays_once(planning):
    word, page = planning.word, planning.page
    model_says(f"{word}-1", call("send_money", to="Anna", amount=50, note=word), text(f"Paid {word}.", hold=f"{word}-end"))
    release(word)
    approve(page).click()
    wait_until(lambda: transfers(word), "the money was sent")
    worker_dies()
    expect(stop(page)).to_have_count(0, timeout=SLOW)
    release(f"{word}-end")
    page.reload()
    expect(page.get_by_role("textbox", name="Message")).to_be_enabled(timeout=SLOW)
    assert len(transfers(word)) == 1


def test_a_search_in_a_killed_worker_goes_on_or_is_over(workshop):
    word, api = tag(), Api(someone("Builder"))
    workflow = workshop.workflow(f"Payer {word}")
    workshop.workflow(f"Other {word}")  # one alone is not chosen
    model_says(word, choice_of(workflow, word), kind="route")
    chat = api.post("/chat/conversations", {"title": word, "mode": "auto"})["id"]
    api.post("/chat/route/start", {"message": f"Pay {word}", "conversation_id": chat, "request_id": str(uuid.uuid4())})
    wait_until(lambda: records("model", "route", word), "the workflow is being chosen")
    worker_dies()
    release(word)
    [row] = wait_until(
        lambda: [r for r in api.get(f"/chat/conversations/{chat}/messages")["messages"] if r["message_type"] != "pending"],
        "the search is over",
    )
    assert row["query"] == f"Pay {word}"


# -- Redis ------------------------------------------------------------------------


def test_after_a_moment_without_redis_the_worker_takes_new_work_while_another_run_is_at_work(workshop):
    word, agent, api = tag(), workshop.agent(f"Clerk {tag()}"), Api(someone("Builder"))
    model_says(f"long {word}", text("At last.", hold=word))
    model_says(f"short {word}", text(f"Here I am {word}."))
    ask_agent(api, agent, f"long {word}")
    wait_until(lambda: records("model", "agent", f"long {word}"), "the long run is at work")
    compose("restart", "redis")
    wait_until(lambda: "PONG" in inside("redis", "redis-cli", "ping", check=False), "Redis is back")

    other = Api(someone("Builder"))
    chat = other.post("/chat/conversations", {"title": word, "mode": "manual"})["id"]
    ask_agent(other, agent, f"short {word}", conversation_id=chat)
    wait_until(
        lambda: [r for r in other.get(f"/chat/conversations/{chat}/messages")["messages"] if word in (r["response"] or "")],
        "new work is done while the long run goes on",
    )
    release(word)


# -- Refused while nobody looks -----------------------------------------------------


def test_who_lost_the_right_while_the_message_waited_reads_why_nothing_was_done(workshop, screen):
    word = tag()
    workflow = workshop.workflow(f"Payer {word}", skills=[workshop.bank])
    model_says(word, call("send_money", to="Anna", amount=50, note=word), text(f"Paid {word}."))
    person = someone("Viewer", workflows=(workflow,))
    api = Api(person)
    chat = api.post("/chat/conversations", {"title": f"Pay {word}", "mode": "manual"})["id"]
    compose("stop", "workflow-worker")
    try:
        api.start(workflow, f"Pay {word}", conversation_id=chat, request_id=str(uuid.uuid4()))
        has_rights(Person(person.name, "Viewer", id=person.id))  # without the workflow
    finally:
        compose("start", "workflow-worker")
    wait_until(
        lambda: api.get(f"/chat/conversations/{chat}/messages")["messages"][0]["message_type"] == "withdrawn",
        "the worker refuses",
    )
    page: Page = screen(person, CHAT, f"/threads/{chat}")
    expect(page.get_by_text(f"Pay {word}").last).to_be_visible(timeout=SLOW)
    expect(page.get_by_text(re.compile("Not started"))).to_be_visible(timeout=SLOW)
    assert transfers(word) == []


# -- Plans ----------------------------------------------------------------------------


def test_a_deleted_plan_works_no_more(workshop):
    word, api = tag(), Api(someone("Builder"))
    agents = [workshop.agent(f"{name} {word}", skills=[workshop.bank]) for name in ("Reader", "Payer")]
    steps = [
        {"step_number": n, "agent_id": agent, "agent_name": f"Step {n}", "description": "Works", "expected_input": f"{word}-{n}"}
        for n, agent in enumerate(agents, 1)
    ]
    plan = {"type": "plan", "reasoning": "Two steps", "steps": steps}
    model_says(word, text(json.dumps(plan)), kind="plan")
    model_says(f"{word}-1", text("Read.", hold=word))
    model_says(f"{word}-2", call("send_money", to="Anna", amount=50, note=word), text("Paid."))
    talk = api.post("/deep-agent/conversations", {"title": word})["id"]
    api.post("/deep-agent/plan/start", {"intent": f"Pay for {word}", "conversation_id": talk, "request_id": str(uuid.uuid4())})

    def made() -> dict | None:
        rows = api.get(f"/deep-agent/conversations/{talk}")["messages"]
        return next((json.loads(r["content"]) for r in rows if r["message_type"] == "plan"), None)

    api.post("/deep-agent/runs/start", {
        "plan": wait_until(made, "the plan is made"), "conversation_id": talk, "original_intent": f"Pay for {word}",
        "request_id": str(uuid.uuid4()),
    })
    wait_until(lambda: records("model", "agent", f"{word}-1"), "the first step works")
    api.delete(f"/deep-agent/conversations/{talk}")
    release(word)

    later = tag()  # somebody else's work that begins and ends after it shows that the worker had the time
    model_says(later, text(f"Done {later}."))
    other = Api(someone("Builder"))
    chat = other.post("/chat/conversations", {"title": later, "mode": "manual"})["id"]
    ask_agent(other, agents[0], later, conversation_id=chat)
    wait_until(lambda: other.get(f"/chat/conversations/{chat}/messages")["messages"][0]["response"], "other work is done")
    assert records("model", "agent", f"{word}-2") == [] and transfers(word) == []


def test_a_new_plan_without_a_connection_still_stops_the_old_one(planning):
    page = planning.page
    page.context.set_offline(True)
    page.get_by_role("button", name="New", exact=True).click()
    page.context.set_offline(False)
    release(planning.word)
    talks = Api(planning.person)

    def over() -> bool:
        [talk] = [t for t in talks.get("/deep-agent/conversations")["conversations"] if planning.word in t["title"]]
        return not talks.get(f"/deep-agent/conversations/{talk['id']}")["running_run_id"]

    wait_until(over, "the plan that was left is stopped")
    expect(approve(page)).to_have_count(0)


# -- A page that is out of date -----------------------------------------------------------


def test_a_proposal_whose_run_was_stopped_is_not_run_again_by_an_old_page(workshop, screen):
    word, person = tag(), someone("Builder")
    api = Api(person)
    workflow = workshop.workflow(f"Payer {word}", skills=[workshop.bank])
    workshop.workflow(f"Other {word}")  # one alone is not chosen
    model_says(word, choice_of(workflow, word), kind="route")
    model_says(word, call("send_money", to="Anna", amount=50, note=word), text(f"Paid {word}.", hold=f"{word}-end"))
    release(word)
    chat = api.post("/chat/conversations", {"title": f"Pay {word}", "mode": "auto"})["id"]
    api.post("/chat/route/start", {"message": f"Pay {word}", "conversation_id": chat, "request_id": str(uuid.uuid4())})
    one, old = (screen(person, CHAT, f"/threads/{chat}") for _ in range(2))
    for page in (one, old):
        expect(page.get_by_role("button", name="Yes")).to_be_visible(timeout=SLOW)
    old.context.set_offline(True)

    one.get_by_role("button", name="Yes").click()
    wait_until(lambda: transfers(word), "the money was sent")
    stop(one).click()
    expect(stop(one)).to_have_count(0, timeout=SLOW)

    def row() -> dict:
        return api.get(f"/chat/conversations/{chat}/messages")["messages"][0]

    wait_until(lambda: row()["message_type"] != "pending", "the run is over")
    again = api("POST", "/runs/start", {
        "workflow_id": workflow, "message": f"Pay {word}", "conversation_id": chat, "message_id": row()["id"],
        "request_id": str(uuid.uuid4()),
    }, expect=409)
    assert "run_id" not in again
    old.context.set_offline(False)
    old.reload()
    expect(old.get_by_role("button", name="Yes")).to_have_count(0, timeout=SLOW)
    release(f"{word}-end")
    assert len(transfers(word)) == 1


# -- Many workflows ---------------------------------------------------------------------


@pytest.fixture
def many(workshop):
    """A thousand more workflows that can be chosen in a chat."""
    word = tag()
    one = workshop.workflow(f"Many {word}")
    copy = "(jsonb_populate_record(x, jsonb_build_object('id', {id}, {more}))).*"
    ids = f"md5('{word}' || n)::uuid"
    sql(
        f"insert into workflows select {copy.format(id=ids, more=f"'name', 'Many {word} ' || n")} "
        f"from workflows x, generate_series(1, 1000) n where x.id = '{one}';"
        f"insert into nodes select {copy.format(id='gen_random_uuid()', more=f"'workflow_id', {ids}")} "
        f"from nodes x, generate_series(1, 1000) n where x.workflow_id = '{one}' and x.node_type = 'trigger';"
    )
    yield
    sql(f"delete from nodes where workflow_id in (select id from workflows where name like 'Many {word} %');"
        f"delete from workflows where name like 'Many {word} %';")


def test_a_workflow_is_chosen_among_a_thousand(workshop, many):
    word, api = tag(), Api(someone("Builder"))
    workflow = workshop.workflow(f"Payer {word}")
    model_says(word, choice_of(workflow, word), kind="route")
    release(word)
    chat = api.post("/chat/conversations", {"title": word, "mode": "auto"})["id"]
    api.post("/chat/route/start", {"message": f"Pay {word}", "conversation_id": chat, "request_id": str(uuid.uuid4())})

    def over() -> dict | None:
        [row] = api.get(f"/chat/conversations/{chat}/messages")["messages"]
        return None if row["message_type"] == "pending" else row

    assert workflow in json.dumps(wait_until(over, "the search is over"))


# -- The model says nothing ---------------------------------------------------------------------------------------


def test_a_model_that_says_nothing_is_asked_again_and_the_next_step_gets_the_whole_result(workshop, screen):
    word, found = tag(), "A house costs 100 euros. " * 450  # 11,000 characters
    names = [f"Looker {word}", f"Writer {word}"]
    looker = workshop.api.post("/agents", {
        "name": names[0], "description": "Made by a test", "config": workshop.agent_config([], None, execution_mode="plan_execute"),
    })["id"]
    steps = [{"step_number": n, "agent_id": agent, "agent_name": name, "description": f"Part {n}", "expected_input": f"{word}-{n}"}
             for n, (agent, name) in enumerate(zip([looker, workshop.agent(names[1])], names), 1)]
    model_says(word, text(json.dumps({"type": "plan", "reasoning": "Two steps", "steps": steps})), kind="plan")
    model_says([f"{word}-1", "You are a planning agent"], call("PlanResult", steps=["Look"]))
    model_says([f"{word}-1", "Execute step 1: Look"], text("Some notes."))
    model_says([f"{word}-1", "All plan steps have been executed"], text("", times=1), text(f"{found}The end of {word}."))
    model_says(f"{word}-2", text(f"Written {word}."))
    page = screen(someone("Builder"), CHAT, "/")
    page.get_by_text("Complex tasks", exact=True).click()
    page.get_by_role("textbox", name="Message").fill(f"Do {word}")
    page.keyboard.press("Enter")
    approve(page).click(timeout=SLOW)
    expect(page.get_by_text(f"Written {word}.")).to_be_visible(timeout=SLOW)
    expect(page.get_by_text("All 2 steps completed.")).to_be_visible()
    [asked] = records("model", "agent", f"{word}-2")
    given = "".join(m["text"] for m in asked["messages"])
    assert f'Step 1 ("{names[0]}"), has run' in given and f'Step 2 ("{names[1]}"), yours' in given
    first = [m["text"] for asked in records("model", "agent", f"{word}-1") for m in asked["messages"]]
    assert any(f'Step 1 ("{names[0]}"), yours' in text and f'Step 2 ("{names[1]}"), comes later' in text for text in first)
    assert found.strip() in given and f"The end of {word}." in given, "The second step did not get all of the first one"
