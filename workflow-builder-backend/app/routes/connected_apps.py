"""Connected apps: admins turn them on, and each person connects an account of their own."""

from fastapi import APIRouter, Depends, HTTPException, Query

from app.dtos.connected_app_dto import (
    ActionsResponse,
    AppAccountsResponse,
    AppsOverviewResponse,
    AvailableAppsResponse,
    ConnectResponse,
    FinishRequest,
    FinishResponse,
    LogsRequest,
    ScopesBody,
    TurnOnRequest,
)
from app.features.auth import AuthContext
from app.features.auth.dependencies import get_auth_context, require_admin_dep
from app.features.tools.connected_apps import composio, flow
from app.utils.errors import WorkflowBuilderError

router = APIRouter()


def _with_key() -> None:
    if not composio.available():
        raise HTTPException(status_code=404, detail="Connected apps are not set up on this installation.")


def _refusal(e: WorkflowBuilderError) -> HTTPException:
    return HTTPException(status_code=e.status_code, detail=e.message)


_KEY = [Depends(_with_key)]
_ADMIN = [Depends(require_admin_dep), *_KEY]


@router.get("", response_model=AppsOverviewResponse, dependencies=[Depends(require_admin_dep)])
async def list_apps():
    """Every app that can be turned on, and what an admin has said and still has to do."""
    return await flow.overview() if composio.available() else AppsOverviewResponse(available=False)


# Static paths first: they must not be read as an app.
@router.put("/logs", status_code=204, dependencies=_ADMIN)
async def say_logs(request: LogsRequest, ctx: AuthContext = Depends(get_auth_context)):
    """Keep whether Composio keeps logs, as this admin says. Nothing changes at Composio."""
    await flow.say_logs(request.logs, ctx.username or ctx.user_id or "")


@router.get("/available", response_model=AvailableAppsResponse, dependencies=_ADMIN)
async def list_available(search: str = Query("", max_length=100)):
    """The apps of Composio's list that an admin can add."""
    try:
        return await flow.available(search)
    except WorkflowBuilderError as e:
        raise _refusal(e)


@router.get("/accounts", response_model=AppAccountsResponse)
async def list_accounts(ctx: AuthContext = Depends(get_auth_context)):
    """The apps that are on, and whether the current user has connected an account to each."""
    if not composio.available():
        return AppAccountsResponse()
    return await flow.accounts_of(ctx.user_id or "", is_admin=ctx.can_manage_roles())


@router.post("/finish", response_model=FinishResponse, dependencies=_KEY)
async def finish(request: FinishRequest, ctx: AuthContext = Depends(get_auth_context)):
    """What Composio gave the callback page: the account is connected if the same person began the sign-in."""
    try:
        return await flow.finish(request.session_uri, ctx.user_id or "", failed=request.failed)
    except WorkflowBuilderError as e:
        raise _refusal(e)


@router.put("/{toolkit}", status_code=204, dependencies=_ADMIN)
async def turn_on(toolkit: str, request: TurnOnRequest):
    """Turn an app on with these actions, or change its actions. An app of Composio's list is added."""
    try:
        await flow.turn_on(toolkit, request.actions, request.scopes)
    except WorkflowBuilderError as e:
        raise _refusal(e)


@router.delete("/{toolkit}", status_code=204, dependencies=_ADMIN)
async def turn_off(toolkit: str):
    """Turn an app off. The access to every account that people have connected to it ends."""
    try:
        await flow.turn_off(toolkit)
    except WorkflowBuilderError as e:
        raise _refusal(e)


@router.get("/{toolkit}/actions", response_model=ActionsResponse, dependencies=_ADMIN)
async def list_actions(toolkit: str):
    """What agents could do in an app of Composio's list, as Composio says now, and what is chosen."""
    try:
        return await flow.actions_of(toolkit)
    except WorkflowBuilderError as e:
        raise _refusal(e)


@router.get("/{toolkit}/scopes", response_model=ScopesBody, dependencies=_ADMIN)
async def list_scopes(toolkit: str):
    """What the sign-in to an app that is on asks for."""
    try:
        return await flow.scopes_of(toolkit)
    except WorkflowBuilderError as e:
        raise _refusal(e)


@router.put("/{toolkit}/scopes", status_code=204, dependencies=_ADMIN)
async def change_scopes(toolkit: str, request: ScopesBody):
    """Let the sign-in to an app ask for these rights from now on. Accounts that are connected keep theirs."""
    try:
        await flow.change_scopes(toolkit, request.scopes)
    except WorkflowBuilderError as e:
        raise _refusal(e)


@router.post("/{toolkit}/connect", response_model=ConnectResponse, dependencies=_KEY)
async def connect(toolkit: str, ctx: AuthContext = Depends(get_auth_context)):
    """Where the browser signs in, to connect the current user's account to this app."""
    try:
        url = await flow.start(toolkit, ctx.user_id or "", is_admin=ctx.can_manage_roles())
    except WorkflowBuilderError as e:
        raise _refusal(e)
    return ConnectResponse(authorization_url=url)


@router.delete("/{toolkit}/connection", status_code=204, dependencies=_KEY)
async def disconnect(toolkit: str, ctx: AuthContext = Depends(get_auth_context)):
    """End the access to the current user's account. At the app itself it ends within minutes."""
    try:
        await flow.disconnect(toolkit, ctx.user_id or "")
    except WorkflowBuilderError as e:
        raise _refusal(e)
