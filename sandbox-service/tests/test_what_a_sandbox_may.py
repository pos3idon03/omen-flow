"""Code of a model runs locked in, for a limited time, and one conversation never sees the files of another."""

import json
import threading
from pathlib import Path

import pytest

from app.services import container_manager as module
from app.services.container_manager import ContainerManager
from tests.conftest import SESSION_ID


# -- how it is locked in -----------------------------------------------------------------------------------------------------------------

async def test_a_container_has_no_rights_and_no_way_out(manager, fake_docker):
    await manager.create_session()
    [started] = fake_docker.started
    assert started["cap_drop"] == ["ALL"] and started["read_only"] is True and started["user"] == "sandbox"
    assert started["network_mode"] == module.SANDBOX_NETWORK and started["pids_limit"] > 0 and started["mem_limit"]
    assert 0 < started["nano_cpus"] <= 1e9
    assert not {"volumes", "mounts", "privileged", "environment", "ports", "devices", "pid_mode"} & set(started)


async def test_it_cannot_gain_rights(manager, fake_docker):
    await manager.create_session()
    no_new, seccomp = fake_docker.started[0]["security_opt"]
    assert no_new == "no-new-privileges"
    assert json.loads(seccomp.removeprefix("seccomp="))["defaultAction"] == "SCMP_ACT_ERRNO"


def test_the_profile_is_where_the_service_looks():
    """Without the file it starts sandboxes with the default of Docker, and says nothing."""
    assert Path(module.SECCOMP_PROFILE_PATH).is_file()


async def test_each_conversation_has_its_own(manager, fake_docker):
    first, second = await manager.create_session(), await manager.create_session()
    assert first != second and len({started["name"] for started in fake_docker.started}) == 2


# -- limits ------------------------------------------------------------------------------------------------------------------------------

async def test_a_command_that_never_ends_is_given_up(manager, monkeypatch):
    go_on = threading.Event()
    monkeypatch.setattr(manager, "_docker_exec", lambda *_args: go_on.wait(5))
    result = await manager.exec_command(SESSION_ID, "sleep infinity", timeout=0)
    go_on.set()
    assert result["timed_out"] and result["exit_code"] != 0 and "timed out" in result["stderr"]


@pytest.mark.parametrize("command", ["echo \0", "x" * (ContainerManager._MAX_COMMAND_LENGTH + 1)])
async def test_a_command_that_cannot_be_is_not_run(manager, monkeypatch, command):
    ran = []
    monkeypatch.setattr(manager, "_docker_exec", lambda *args: ran.append(args))
    with pytest.raises(ValueError):
        await manager.exec_command(SESSION_ID, command)
    assert ran == []


async def test_the_longest_command_is_run(manager):
    command = "echo ok #"
    command += "x" * (ContainerManager._MAX_COMMAND_LENGTH - len(command))
    assert (await manager.exec_command(SESSION_ID, command))["stdout"] == "ok\n"


async def test_both_outputs_and_the_code_come_back(manager):
    result = await manager.exec_command(SESSION_ID, "echo Ω😀; echo no >&2; exit 3")
    assert (result["stdout"], result["stderr"], result["exit_code"], result["timed_out"]) == ("Ω😀\n", "no\n", 3, False)


# -- files -------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("size", [0, 1, 2, 3, 49151, 49152, 49153, 200_001])
async def test_a_file_comes_back_as_it_was(manager, size):
    """It is written in parts of 65536 characters of Base64, so of 49152 bytes."""
    data = bytes(number % 256 for number in range(size))
    assert await manager.write_file_binary(SESSION_ID, "dir/a.bin", data) == size
    assert await manager.read_file_binary(SESSION_ID, "dir/a.bin") == data


async def test_a_shorter_file_replaces_the_whole_longer_one(manager):
    await manager.write_file(SESSION_ID, "a.txt", "long " * 50_000)
    await manager.write_file(SESSION_ID, "a.txt", "short")
    assert await manager.read_file(SESSION_ID, "a.txt") == "short"


# -- the end -----------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("idle,stays", [(module.SESSION_TTL_SECONDS - 5, True), (module.SESSION_TTL_SECONDS + 1, False)])
async def test_an_unused_sandbox_is_removed_after_its_time(manager, idle, stays):
    manager._sessions[SESSION_ID].last_used -= idle
    assert await manager.cleanup_expired() == (0 if stays else 1)
    assert manager.active_session_count == (1 if stays else 0)


async def test_use_keeps_it(manager):
    manager._sessions[SESSION_ID].last_used -= module.SESSION_TTL_SECONDS + 1
    await manager.exec_command(SESSION_ID, "true")
    assert await manager.cleanup_expired() == 0


async def test_one_that_is_gone_is_no_longer_there(manager):
    await manager.destroy_session(SESSION_ID)
    for use in (manager.exec_command(SESSION_ID, "ls"), manager.read_file_binary(SESSION_ID, "a")):
        with pytest.raises(KeyError):
            await use


async def test_the_end_of_the_service_stops_all(manager, monkeypatch):
    stopped = []
    monkeypatch.setattr(manager, "_stop_container", stopped.append)
    await manager.shutdown()
    assert stopped == ["container-1"] and manager.active_session_count == 0
