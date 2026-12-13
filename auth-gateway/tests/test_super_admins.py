"""Only a SuperAdmin decides about SuperAdmins, and one always stays."""

from types import SimpleNamespace

import httpx
import pytest
from supabase_auth import SyncGoTrueClient
from supabase_auth.errors import AuthApiError

from app.dal import database
from app.features.bootstrap.seed_admin import seed_initial_admin_if_needed
from tests.conftest import ANN, BOB, BOSS


def role_of(real, who: str) -> str | None:
    rows = real.pool.rows("auth_gateway.platform_role_assignments")
    return next((row["role"] for row in rows if row["user_id"] == who), None)


def change(real, actor: str, how: str, who: str):
    """``how``: a role to give, in either of the two ways, or what to take away."""
    rows = real.pool.rows("auth_gateway.platform_role_assignments")
    assignment = next((row["id"] for row in rows if row["user_id"] == who), "")
    if how == "delete the role":
        return real.by(actor, "DELETE", f"/admin/platform-roles/{assignment}")
    if how == "delete the person":
        return real.by(actor, "DELETE", f"/admin/users/{who}")
    if how.startswith("patch "):
        return real.by(actor, "PATCH", f"/admin/platform-roles/{assignment}", role=how.removeprefix("patch "))
    return real.by(actor, "POST", "/admin/platform-roles", user_id=who, role=how)


TAKEN = ["Admin", "patch Viewer", "delete the role", "delete the person"]


@pytest.mark.parametrize("who", [BOB, ANN, BOSS], ids=["without a role", "a Viewer", "themselves"])
@pytest.mark.parametrize("how", ["SuperAdmin", "patch SuperAdmin"])
async def test_an_admin_appoints_none(real, who, how):
    if who == BOB and how.startswith("patch"):
        real.has_role(BOB, "Builder")
    before = role_of(real, who)
    answer = await change(real, BOSS, how, who)
    assert answer.status_code == 403 and "SuperAdmin" in answer.json()["detail"]
    assert role_of(real, who) == before


@pytest.mark.parametrize("how", [*TAKEN, "SuperAdmin"])
async def test_an_admin_changes_and_removes_none(real, how):
    real.has_role(ANN, "SuperAdmin")
    real.has_role(BOB, "SuperAdmin")
    assert (await change(real, BOSS, how, ANN)).status_code == 403
    assert role_of(real, ANN) == "SuperAdmin" and len(real.pool.rows("auth.users")) == 3


@pytest.mark.parametrize("path", ["reset-mfa", "reset-password"])
async def test_an_admin_resets_nothing_of_one(real, path):
    real.has_role(ANN, "SuperAdmin")
    assert (await real.by(BOSS, "POST", f"/admin/users/{ANN}/{path}")).status_code == 403
    assert (await real.by(ANN, "POST", f"/admin/users/{BOSS}/{path}")).status_code == 200


@pytest.mark.parametrize("how", TAKEN)
async def test_one_changes_another_but_the_last_one_stays(real, how):
    real.has_role(ANN, "SuperAdmin")
    real.has_role(BOB, "SuperAdmin")
    assert (await change(real, ANN, how, BOB)).is_success
    assert role_of(real, BOB) != "SuperAdmin"
    answer = await change(real, ANN, how, ANN)
    assert answer.status_code == 409 and "last SuperAdmin" in answer.json()["detail"]
    assert role_of(real, ANN) == "SuperAdmin"


async def test_one_appoints_another(real):
    real.has_role(ANN, "SuperAdmin")
    assert (await change(real, ANN, "SuperAdmin", BOB)).status_code == 200 and role_of(real, BOB) == "SuperAdmin"
    assert (await change(real, ANN, "SuperAdmin", ANN)).status_code == 200, "nothing changes"


async def test_an_admin_still_decides_about_everybody_else(real):
    for how in ("Admin", "patch Builder", "delete the role", "delete the person"):
        assert (await change(real, BOSS, how, BOB)).is_success


@pytest.mark.parametrize("status", [None, 502, 500, 403], ids=["no answer", "502", "500", "403"])
async def test_who_could_not_be_deleted_keeps_their_role(real, monkeypatch, status):
    """With the client of Supabase itself, which has another error for a server that is down."""
    def answer(request: httpx.Request) -> httpx.Response:
        if status is None:
            raise httpx.ConnectError("refused at postgresql://secret")
        return httpx.Response(status, json={"msg": "down at postgresql://secret"})

    client = SyncGoTrueClient(url="https://x.example", http_client=httpx.Client(transport=httpx.MockTransport(answer)))
    real.has_role(ANN, "SuperAdmin")
    monkeypatch.setattr(database._supabase.auth.admin, "delete_user", client.admin.delete_user)
    answered = await change(real, ANN, "delete the person", BOSS)
    assert (answered.status_code, answered.json()) == (500, {"detail": "Failed to delete user"})
    assert role_of(real, BOSS) == "Admin"


async def test_an_assignment_that_does_not_exist(real):
    for method, body in (("PATCH", {"role": "Viewer"}), ("DELETE", {})):
        assert (await real.by(BOSS, method, f"/admin/platform-roles/{BOB}", **body)).status_code == 404


async def test_an_installation_that_lost_its_last_one_gets_the_first_one_again(real, monkeypatch):
    """Until now an Admin could remove it. Nobody could appoint another one any more."""
    from app.config import get_settings

    def exists(user):
        raise AuthApiError("User already registered", 422, None)

    monkeypatch.setattr(get_settings(), "seed_admin_email", "bob@example.com")
    monkeypatch.setattr(get_settings(), "seed_admin_password", "my-own-password")
    monkeypatch.setattr(database._supabase.auth, "admin", SimpleNamespace(create_user=exists))
    await seed_initial_admin_if_needed()
    assert role_of(real, BOB) == "SuperAdmin" and role_of(real, BOSS) == "Admin"
