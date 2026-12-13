"""Every page opens without an error, fits on the screens it is made for, and its main control can be used."""

import re
from collections.abc import Iterator

import pymupdf
import pytest
from playwright.sync_api import Page, expect

from app import Api, tag
from outside import call, model_says, text, transfers
from people import KNOWN, someone
from stack import BUILDER, CHAT, wait_until

ON_A_PHONE = [(360, 740), (390, 844), (768, 1024), (844, 390), (1280, 800)]
AT_A_DESK = [(1024, 768), (1280, 800), (1920, 1080)]

# (path, what the page shows, its main control)
BUILDER_PAGES = [
    ("/observability", "Observability", "Update"),
    ("/observability/workflows/{workflow}", "Workflow Details", "Memories"),
    ("/workflows", "Workflows", "New Workflow"),
    ("/workflows/{workflow}", "{name}", "Execute"),
    ("/workflows/{workflow}/nodes/{node}", "Clerk", "Save Changes"),
    ("/agents", "Agents", "Create Agent"),
    ("/agents/{agent}", "{agent_name}", "Save Changes"),
    ("/agents/planner", "Agent Planner", "New Chat"),
    ("/job-positions", "Job Positions", "Create Job Position"),
    ("/job-positions/{position}", "Position", "Save"),
    ("/approvals", "Approvals", "Refresh"),
    ("/documentation", "Documentation", "Reasoning Strategies"),
    ("/llm-compare", "LLM Compare", "Clear"),
    ("/llm-configs", "LLM Configurations", "New Config"),
    ("/llm-vendors", "LLM Vendors", "New Vendor"),
    ("/office", "MyCompany Office", "Add"),
    ("/prompts", "Prompts", "New Prompt"),
    ("/rag", "Knowledge Graphs", "New Knowledge Graph"),
    ("/roles", "Roles Management", "Operational Roles"),
    ("/settings", "Settings", "Save SOUL Description"),
    ("/simulator", "Simulator V2", None),
    ("/tools", "Tools", "New Tool"),
]
CHAT_PAGES = [
    ("/", "Welcome back", "Message"),
    ("/position/{position}", "Hi ", "Message"),
    ("/deep-agent", None, "Message"),
    ("/threads", "Threads", "Search the threads"),
    ("/approvals", "Approvals", None),
    ("/settings", "Profile", "Edit"),
]
SIGNED_OUT = [
    ("/signin", "Sign In", "Sign in"),
    ("/signup", "Create Account", "Sign up"),
    ("/forgot-password", "Forgot Password", "Send"),
    ("/reset-password", "Invalid Reset Link", None),
]

# Requests that are known to be refused. docs/testing/rules-e2e.md says why.
KNOWN_REFUSALS = {
    "/api/office/status/stream": "401",  # the live states of the office have never worked with a sign-in
    "/admin/users-with-roles": "501",  # the sign-in of a local stack has no list of users
}

OUT_OF_REACH = """() => {
  const width = document.documentElement.clientWidth, faults = [];
  if (document.documentElement.scrollWidth > width + 1)
    faults.push(`the page scrolls sideways: ${document.documentElement.scrollWidth} > ${width}`);
  const scrolls = (e) => { for (let p = e.parentElement; p; p = p.parentElement)
    if (/auto|scroll/.test(getComputedStyle(p).overflowX) && p.scrollWidth > p.clientWidth) return true; return false; };
  for (const e of document.querySelectorAll('button, a[href], input, textarea, select, [role=tab]')) {
    const box = e.getBoundingClientRect();
    if (!e.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true }) || !box.width || box.right <= 0) continue;
    if ((box.right > width + 1 || box.left < -1) && !scrolls(e) && !e.closest('.react-flow'))
      faults.push(`cut off at ${Math.round(box.left)}-${Math.round(box.right)}: ${e.ariaLabel || e.innerText || e.placeholder}`);
  }
  return faults;
}"""


@pytest.fixture(scope="module")
def made(workshop) -> dict[str, str]:
    """One of everything that has a page of its own. The workflow has run once."""
    word, name, agent_name = tag(), f"Pages {tag()}", f"Agent {tag()}"
    model_says(word, text("Done."))
    workflow, agent = workshop.workflow(name), workshop.agent(agent_name)
    workshop.api.start(workflow, word).finished()
    nodes = workshop.api.get(f"/workflows/{workflow}")["nodes"]
    return {
        "workflow": workflow, "name": name, "agent": agent, "agent_name": agent_name,
        "node": next(n["id"] for n in nodes if n["node_type"] == "agent"),
        "position": workshop.position(workflows=[workflow]),
    }


@pytest.fixture
def complaints() -> Iterator[list[str]]:
    """What the page wrote into the console of the browser as an error. Nothing may be left at the end."""
    said: list[str] = []
    yield said
    assert not said, f"Errors in the console: {said}"


def listen(page: Page, complaints: list[str]) -> None:
    def heard(message) -> None:
        address = message.location.get("url", "")
        known = any(address.endswith(end) and code in message.text for end, code in KNOWN_REFUSALS.items())
        if message.type == "error" and not known:
            complaints.append(f"{message.text} ({address})")

    page.on("console", heard)


def look_at(page: Page, sizes: list[tuple[int, int]], heading: str | None, control: str | None) -> None:
    if heading:
        expect(page.get_by_role("heading", name=heading).first).to_be_visible()
    for width, height in sizes:
        page.set_viewport_size({"width": width, "height": height})
        faults: list[str] = []

        def fits() -> bool:
            faults[:] = page.evaluate(OUT_OF_REACH)
            return not faults

        try:
            wait_until(fits, "everything fits", limit=3)  # a menu may still be moving to its new place
        except AssertionError:
            raise AssertionError(f"{page.url} at {width}x{height}: {faults}") from None
        if control:
            named = re.compile(f"^{re.escape(control)}")
            found = page.get_by_role("button", name=named)
            for role in ("textbox", "searchbox", "tab"):
                found = found.or_(page.get_by_role(role, name=named))
            found.locator("visible=true").first.click(trial=True)  # it can be scrolled to, is not covered and not disabled


@pytest.mark.parametrize(("path", "heading", "control"), BUILDER_PAGES, ids=[p[0] for p in BUILDER_PAGES])
def test_a_page_of_the_builder(made, screen, complaints, path, heading, control):
    page = screen(KNOWN["root"], BUILDER)
    listen(page, complaints)
    page.goto(path.format(**made))
    look_at(page, AT_A_DESK, heading.format(**made), control)


@pytest.mark.parametrize(("path", "heading", "control"), CHAT_PAGES, ids=[p[0] for p in CHAT_PAGES])
def test_a_page_of_the_chat(made, screen, complaints, path, heading, control):
    page = screen(KNOWN["root"], CHAT, has_touch=True)
    listen(page, complaints)
    page.goto(path.format(**made))
    look_at(page, ON_A_PHONE, heading, control)


@pytest.mark.parametrize(("path", "heading", "control"), SIGNED_OUT, ids=[p[0] for p in SIGNED_OUT])
def test_a_page_before_the_sign_in(screen, complaints, path, heading, control):
    for site, sizes in ((BUILDER, AT_A_DESK), (CHAT, ON_A_PHONE)):
        page = screen(None, site)
        listen(page, complaints)
        page.goto(path)
        look_at(page, sizes, heading, control)


@pytest.mark.parametrize("size", [(360, 740), (844, 390)], ids=["upright", "on its side"])
def test_a_long_action_can_be_read_and_decided_on_a_phone(workshop, user, as_user, screen, size):
    """The buttons are below the action. They must be in reach, and the end of the action too."""
    end, reviewer = tag(), someone("Viewer")
    note = "every word of this counts " * 80 + end
    model_says(end, call("send_money", to="Anna", amount=50, note=note), text("Paid."))
    workflow = workshop.workflow(skills=[workshop.bank], guard=workshop.reviewers(reviewer))
    run = as_user.start(workflow, f"Pay for {end}")
    run.approval(Api(reviewer))

    page = screen(reviewer, CHAT, "/approvals", size=size, has_touch=True, is_mobile=True)
    page.get_by_role("button", name="Open", exact=True).click()
    dialog = page.get_by_role("dialog")
    last_words = dialog.get_by_text(end).last
    last_words.scroll_into_view_if_needed()
    expect(last_words).to_be_in_viewport()
    assert page.evaluate(OUT_OF_REACH) == []
    dialog.get_by_role("button", name="Approve").click()
    wait_until(lambda: transfers(end), "the money is sent after the approval")


def test_the_office_stays_drawn_when_it_is_loaded_again(workshop, screen):
    """On a slow computer it became black, because a frame was drawn while the pictures were being replaced."""
    department = workshop.admin.post("/departments", {"name": f"Sales {tag()}", "color": "#cc3344"})["id"]
    for _ in range(2):
        workshop.admin.post("/job-positions", {"name": f"Seller {tag()}", "department_id": department})
    page = screen(KNOWN["root"], BUILDER, "/office")
    page.context.new_cdp_session(page).send("Emulation.setCPUThrottlingRate", {"rate": 6})

    def floor() -> float:
        """How much of the picture is wooden floor."""
        picture = pymupdf.Pixmap(page.locator("canvas").first.screenshot())
        pixels = [picture.pixel(x, y)[:3] for x in range(0, picture.width, 8) for y in range(0, picture.height, 8)]
        return sum(r > 150 and r > b + 40 for r, _, b in pixels) / len(pixels)

    wait_until(lambda: floor() > 0.2, "the office is drawn", limit=30)
    for _ in range(8):
        with page.expect_response("**/office/job-positions"):
            page.get_by_role("button", name="Refresh").click()
    page.get_by_role("button", name="Fit View").click()
    wait_until(lambda: floor() > 0.2, "the office is still drawn after Refresh", limit=10)
    workshop.admin.delete(f"/departments/{department}")
