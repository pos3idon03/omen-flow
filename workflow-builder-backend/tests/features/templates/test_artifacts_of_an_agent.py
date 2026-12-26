"""What an agent that writes reads of its Templates / Artifacts, and what may be saved about them."""

import pytest

from app.dal import storage_dal
from app.features.exchange import export_service, import_service
from app.features.templates.placement import placement_in, validate_artifacts
from app.features.workflow import workflow_compiler
from app.graph.nodes.agent_node.templates import build_template_context
from app.utils.errors import WorkflowBuilderError

DOCUMENT_HINTS = ("MarkItDown", "structural and", "EDIT THE")
DOC, P, I, L, L2, GONE = (f"00000000-0000-0000-0000-00000000000{digit}" for digit in "d12345")
ROWS = [
    {"id": P, "name": "Brand", "category": "palette", "file_type": "", "storage_path": "",
     "colors": [{"name": "Red", "hex": "#DC1C2E"}, {"name": "Ink", "hex": "#111111"}]},
    {"id": I, "name": "Garden", "category": "image", "file_type": "png", "storage_path": "templates/i.png", "width": 60, "height": 40,
     "description": "Our garden"},
    {"id": L, "name": "Mark", "category": "logo", "file_type": "png", "storage_path": "templates/l.png", "width": 9, "height": 9},
    {"id": L2, "name": "Mark 2", "category": "logo", "file_type": "png", "storage_path": "templates/l2.png"},
    {"id": DOC, "name": "Offer", "category": "report", "file_type": "docx", "storage_path": "templates/d.docx"},
]


@pytest.fixture(autouse=True)
def rows(fake_db, monkeypatch, tmp_path):
    async def download(path):
        if "l2" in path:
            raise FileNotFoundError
        return b"file"

    monkeypatch.setenv("SHARED_FILES_DIR", str(tmp_path))
    monkeypatch.setattr(storage_dal, "download_file", download)
    for row in ROWS:
        fake_db.seed("document_templates", {"description": "", "colors": [], "markdown_content": "", **row})


async def test_colours_images_and_logos_are_told_without_the_hints_for_documents():
    told = await build_template_context([P, I, L], "Writer", {"word_inspect_document"})
    assert told.startswith("## Templates and artifacts\n")
    assert "- **Brand** (palette): Red #DC1C2E, Ink #111111" in told
    assert f"- **Garden** (image, 60 x 40 pixels) — Our garden\n  File: template_{I}.png" in told
    assert "- **Mark** (logo, 9 x 9 pixels)" in told
    assert not any(hint in told for hint in DOCUMENT_HINTS)


async def test_a_document_beside_them_keeps_its_hints():
    told = await build_template_context([P, DOC], "Writer")
    assert f"Template file: template_{DOC}.docx" in told and all(hint in told for hint in DOCUMENT_HINTS[:2])


async def test_a_missing_file_and_a_deleted_artifact_stop_nothing():
    told = await build_template_context([GONE, L2], "Writer")
    assert "Mark 2" in told and "File:" not in told and await build_template_context([GONE], "Writer") == ""


async def test_a_supervisor_is_told_only_of_the_documents():
    names_of, about = await workflow_compiler.documents_of([{"template_ids": [P, DOC, GONE, L, I], "node_name": "W"}, {"node_name": "X"}])
    assert names_of == {"W": ["Offer"]} and about == {"W": [{"name": "Offer", "file_type": "docx"}]}


# -- what may be saved ----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("config", [
    {}, {"template_ids": None, "logo_placement": None}, {"template_ids": [L, P, I, GONE], "logo_placement": {"position": "top_left"}},
    {"template_ids": [L, L], "logo_placement": {"position": "top_left", "size": "large"}},
])
async def test_what_an_agent_may_have(config):
    await validate_artifacts(config)


@pytest.mark.parametrize("config", [
    {"template_ids": [L, L2]}, {"template_ids": ["not-an-id"]}, {"template_ids": [L, "a\",b\0"]}, {"template_ids": "l"}, {"template_ids": [{"id": 1}]}, {"logo_placement": {"position": "middle"}},
    {"logo_placement": {"size": "huge"}}, {"logo_placement": {"url": "https://x"}}, {"logo_placement": "top_left"},
])
async def test_what_it_may_not(config):
    with pytest.raises(WorkflowBuilderError) as refused:
        await validate_artifacts(config)
    assert refused.value.status_code == 422


def test_the_logo_is_small_and_at_the_bottom_right_unless_somebody_chose():
    assert placement_in({}) == {"position": "bottom_right", "size": "small"}
    assert placement_in({"logo_placement": {"size": "large"}}) == {"position": "bottom_right", "size": "large"}


@pytest.mark.parametrize("method,path,body", [
    ("post", "/agents", {"name": "A"}), ("put", "/agents/a-1", {}), ("post", "/workflows/w-1/nodes", {"node_type": "agent", "name": "A"}),
    ("put", "/workflows/w-1/nodes/n-1", {}),
])
async def test_every_way_to_save_an_agent_checks_it(client, as_role, fake_db, method, path, body):
    as_role("Builder")
    fake_db.seed("standalone_agents", {"id": "a-1", "name": "A", "description": "", "config": {}})
    answer = await getattr(client, method)(path, json={**body, "config": {"template_ids": [L, L2]}})
    assert answer.status_code == 422 and "only one logo" in answer.text


# -- a file ----------------------------------------------------------------------------------------------------------------------------

def bundle(config: dict) -> dict:
    return {
        "schema_version": import_service.CURRENT_SCHEMA_VERSION,
        "workflows": [{"id": "w", "name": "W", "edges": [], "nodes": [{"id": "a", "node_type": "agent", "name": "Painter", "config": config}]}],
        "agents": [{"id": "x", "name": "Alone", "config": config}],
    }


@pytest.fixture
def empty_house(monkeypatch):
    async def no_names():
        return set()

    monkeypatch.setattr(import_service, "_fetch_existing_workflow_names", no_names)


def named(*names: tuple) -> dict:
    return {"template_ids": [], "template_names": [{"name": name, "category": category} for name, category in names]}


def imported(fake_db) -> list[str]:
    return fake_db.rows("standalone_agents")[-1]["config"]["template_ids"]


async def test_a_file_names_the_artifacts_and_the_import_finds_them_again(fake_db, empty_house):
    placement = {"position": "top_left", "size": "medium"}
    first = await import_service.import_bundle(bundle({"template_ids": [L, P], "logo_placement": placement}))
    assert first.warnings == [] and imported(fake_db) == [L, P]
    file, _ = await export_service.export_bundle([first.workflows[0].new_id], [first.agents[0].new_id])
    content = file.model_dump(mode="json")
    config = content["workflows"][0]["nodes"][0]["config"]
    assert config == {**named(("Mark", "logo"), ("Brand", "palette")), "logo_placement": placement}

    again = await import_service.import_bundle(content)
    assert again.warnings == [] and imported(fake_db) == [L, P]
    assert fake_db.rows("nodes")[-1]["config"]["template_ids"] == [L, P]
    assert "template_names" not in str(fake_db.rows("nodes")) + str(fake_db.rows("standalone_agents"))


@pytest.mark.parametrize("name, category, found", [
    ("Offer", "contract", [DOC]),  # all documents are of one kind
    ("Mark", "image", []), ("Nothing", "logo", []), ("Twice", "image", []),
])
async def test_the_import_uses_only_the_one_of_that_name_and_kind(fake_db, name, category, found):
    for number in "67":
        fake_db.seed("document_templates", {"id": GONE[:-1] + number, "name": "Twice", "category": "image"})
    done = await import_service.import_bundle({**bundle(named((name, category))), "workflows": []})
    assert imported(fake_db) == found
    assert [w.message for w in done.warnings] == ([] if found else [
        f"Choose '{name}' again under Templates / Artifacts. None, or more than one, fits here",
    ])


@pytest.mark.parametrize("odd", [
    {"template_names": "Mark"}, {"template_names": {"name": "Mark"}}, {"template_names": [None, 7, [], {}, {"name": 7}, {"name": ["Mark"], "category": "logo"}]},
    {"template_names": [{"name": "Offer"}, {"name": "Offer", "category": ["report"]}, "Offer"]}, {"template_names": [{"name": "x" * 9_000, "category": "logo"}] * 900},
    {"template_ids": "l"}, {"template_ids": [None, 7, {}, "not-an-id", "a\",b\0"]}, {"template_ids": {"a": 1}}, {"template_ids": [GONE] * 900},
])
async def test_an_odd_file_is_imported_without_them(fake_db, odd):
    done = await import_service.import_bundle({**bundle(odd), "workflows": []})
    assert fake_db.rows("standalone_agents")[0]["config"].get("template_ids", []) == []
    assert len(done.warnings) <= 50 and all(len(w.message) < 400 for w in done.warnings)


async def test_an_artifact_that_is_not_here_is_not_imported(fake_db):
    done = await import_service.import_bundle(bundle({"template_ids": [GONE, P]}))
    assert len(done.warnings) == 2 and imported(fake_db) == [P]


async def test_a_second_logo_that_the_import_finds_leaves_nothing_behind(fake_db):
    with pytest.raises(WorkflowBuilderError, match="only one logo"):
        await import_service.import_bundle(bundle(named(("Mark", "logo"), ("Mark 2", "logo"))))
    assert fake_db.rows("workflows") == [] and fake_db.rows("standalone_agents") == []


async def test_a_file_with_two_logos_leaves_nothing_behind(fake_db):
    with pytest.raises(WorkflowBuilderError, match="only one logo"):
        await import_service.import_bundle(bundle({"template_ids": [L, L2]}))
    assert fake_db.rows("workflows") == []
