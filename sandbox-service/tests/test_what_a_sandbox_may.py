"""Code of a model runs locked in, for a limited time, and one conversation never sees the files of another."""

import asyncio
import json
import os
import signal
import subprocess
import threading
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
from docker.errors import APIError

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

def processes_of_commands() -> list[str]:
    found = []
    for process in Path("/proc").glob("[0-9]*"):
        try:
            if f"{module.RUN_VARIABLE}=".encode() in (process / "environ").read_bytes():
                found.append((process / "cmdline").read_text())
        except OSError:
            pass  # of somebody else, or gone
    return found


@pytest.mark.parametrize("command", [
    "sleep 8", "sleep 8 | cat", "trap '' TERM; sleep 8", "sleep 8 & sleep 8", "setsid sleep 8 & wait", "sleep 8 & exit 0",
])
async def test_a_command_that_ran_out_of_time_is_ended_with_all_it_started(manager, command):
    result = await manager.exec_command(SESSION_ID, command, timeout=0.3)
    assert result["timed_out"] and result["exit_code"] != 0 and result["stderr"] == "Command timed out after 0.3s"
    assert processes_of_commands() == [] and manager.active_session_count == 1


async def test_another_command_at_the_same_time_goes_on(manager):
    other = asyncio.create_task(manager.exec_command(SESSION_ID, "sleep 1; echo done"))
    assert (await manager.exec_command(SESSION_ID, "sleep 8", timeout=0.3))["timed_out"]
    assert (await other)["stdout"] == "done\n"


async def test_commands_that_never_end_do_not_block_each_other(manager):
    """There are fewer threads than commands, and each command holds one until it is ended."""
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(2))
    async with asyncio.timeout(5):
        results = await asyncio.gather(*(manager.exec_command(SESSION_ID, "sleep 8", timeout=0.3) for _ in range(4)))
    assert all(result["timed_out"] for result in results) and processes_of_commands() == []
    assert (await manager.exec_command(SESSION_ID, "echo ok"))["stdout"] == "ok\n"


async def test_a_command_that_cannot_be_ended_takes_its_sandbox_with_it(manager, monkeypatch):
    stopped, go_on = [], threading.Event()
    monkeypatch.setattr(module, "END_TRIES", 1)
    monkeypatch.setattr(manager, "_docker_exec", lambda *_args: go_on.wait(8))  # the attempt to end it hangs too
    monkeypatch.setattr(manager, "_stop_container", lambda container: (stopped.append(container), go_on.set()))
    result = await manager.exec_command(SESSION_ID, "a fork bomb", timeout=0)
    assert result["timed_out"] and "removed" in result["stderr"]
    assert stopped == ["container-1"] and manager.active_session_count == 0


async def test_what_was_ended_leaves_nothing_behind(manager, fake_docker):
    """The first process of a container gets the orphans, and has to clear them away. They count for ``pids_limit``."""
    await manager.create_session()

    def orphan():
        if os.fork() == 0:
            os._exit(0)

    first = subprocess.Popen(fake_docker.started[0]["command"], preexec_fn=orphan, start_new_session=True)
    try:
        await asyncio.sleep(0.3)
        states = subprocess.run(["ps", "-o", "stat=", "--ppid", str(first.pid)], capture_output=True, text=True).stdout
        assert first.poll() is None and "Z" not in states
    finally:
        os.killpg(first.pid, signal.SIGKILL)
        first.wait()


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


@pytest.mark.parametrize("command,kept,size", [
    (f"head -c {module.MAX_OUTPUT_CHARS} /dev/zero | tr '\\0' x", "x", None),
    (f"head -c {module.MAX_OUTPUT_CHARS + 1} /dev/zero | tr '\\0' x", "x", module.MAX_OUTPUT_CHARS + 1),
    ("yes Ω | head -c 3000000", "Ω", 3_000_000),
])
@pytest.mark.parametrize("output", ["stdout", "stderr"])
async def test_a_long_output_is_cut_and_says_so(manager, command, kept, size, output):
    result = await manager.exec_command(SESSION_ID, f"({command}) {'>&2' if output == 'stderr' else ''}; exit 3")
    text = result[output]
    assert text.startswith(kept) and len(text) == module.MAX_OUTPUT_CHARS and result["exit_code"] == 3
    assert result["truncated"] is bool(size)
    assert text.endswith(f"[Cut here: this is only the beginning of {size} bytes]") is bool(size)


async def test_an_endless_output_does_not_fill_the_memory_of_the_service(manager):
    tracemalloc.start()
    try:
        result = await manager.exec_command(SESSION_ID, "yes", timeout=1)
        assert result["timed_out"] and tracemalloc.get_traced_memory()[1] < 20_000_000
    finally:
        tracemalloc.stop()


async def test_a_file_that_is_cut_says_so_too(manager):
    await manager.write_file(SESSION_ID, "a.txt", "x" * 200_000)
    assert (await manager.read_file(SESSION_ID, "a.txt")).endswith("[Cut here: this is only the beginning of 200000 bytes]")


# -- files -------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("size", [0, 1, 2, 3, 49151, 49152, 49153, 200_001])
async def test_a_file_comes_back_as_it_was(manager, size):
    """It is written in parts of 65536 characters of Base64, so of 49152 bytes."""
    data = bytes(number % 256 for number in range(size))
    assert await manager.write_file_binary(SESSION_ID, "dir/a.bin", data) == size
    assert await manager.read_file_binary(SESSION_ID, "dir/a.bin") == data


@pytest.mark.parametrize("more", [0, 1])
async def test_a_file_that_is_too_large_is_refused_and_never_cut(manager, workspace, monkeypatch, more):
    monkeypatch.setattr(module, "MAX_FILE_BYTES", 1024 ** 2)
    (workspace / "a.bin").write_bytes(b"x" * (1024 ** 2 + more))
    if more:
        with pytest.raises(module.FileTooLargeError, match="more than 1 MB"):
            await manager.read_file_binary(SESSION_ID, "a.bin")
    else:
        assert len(await manager.read_file_binary(SESSION_ID, "a.bin")) == 1024 ** 2


@pytest.fixture
async def pipe(workspace):
    """A named pipe: whoever opens it waits for somebody at its other end."""
    path = workspace / "a.bin"
    os.mkfifo(path)
    yield path
    other_end = os.open(path, os.O_RDWR | os.O_NONBLOCK)  # lets go whoever still waits, else the tests never end
    await asyncio.sleep(0.1)
    os.close(other_end)


@pytest.mark.parametrize("reader", ["read_file", "read_file_binary"])
@pytest.mark.parametrize("name", ["a.bin", "link", "dir"])
async def test_only_a_file_is_read(manager, workspace, pipe, name, reader):
    """Code in the sandbox could hold a thread of the service with each pipe that it has read."""
    (workspace / "link").symlink_to(pipe)
    (workspace / "dir").mkdir()
    async with asyncio.timeout(3):
        with pytest.raises(FileNotFoundError):
            await getattr(manager, reader)(SESSION_ID, name)


async def test_reading_a_file_ends_after_its_time(manager, workspace, tmp_path, monkeypatch):
    """Code in the sandbox can also stop the program that reads."""
    (program := tmp_path / "head").write_text("#!/bin/sh\nexec sleep 8\n")
    program.chmod(0o755)
    (workspace / "a.bin").write_text("x")
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setattr(module, "FILE_SECONDS", 0.3, raising=False)
    async with asyncio.timeout(5):
        with pytest.raises(module.OutOfTimeError):
            await manager.read_file_binary(SESSION_ID, "a.bin")
    assert processes_of_commands() == [] and manager.active_session_count == 1


async def test_writing_to_a_pipe_ends_after_its_time(manager, pipe, monkeypatch):
    monkeypatch.setattr(module, "FILE_SECONDS", 0.3, raising=False)
    async with asyncio.timeout(5):
        with pytest.raises(module.OutOfTimeError):
            await manager.write_file(SESSION_ID, "a.bin", "x")
    assert processes_of_commands() == []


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


async def test_one_that_cannot_be_stopped_is_told_in_the_log(manager, fake_docker, monkeypatch, caplog):
    def fails(timeout):
        raise APIError("the daemon is busy")

    monkeypatch.setattr(fake_docker._container, "stop", fails, raising=False)
    await manager.destroy_session(SESSION_ID)
    assert "container-1" in caplog.text and "the daemon is busy" in caplog.text


# -- what an earlier process left --------------------------------------------------------------------------------------------------------

@pytest.fixture
def left(fake_docker):
    """Containers on this computer. Only the first two are of this installation, ``omen``."""
    fake_docker.labels = {
        "ours": {"sandbox.session": "a", "sandbox.installation": "omen"},
        "ours too": {"sandbox.session": "b", "sandbox.installation": "omen", "com.docker.compose.project": "x"},
        "of another installation": {"sandbox.session": "c", "sandbox.installation": "omen-e2e"},
        "from before there was a name": {"sandbox.session": "d"},
        "no sandbox": {"sandbox.installation": "omen"},
        "of somebody else": {"com.docker.compose.project": "omen"},
        "without labels": {},
    }
    return fake_docker.labels


async def test_at_the_start_only_its_own_are_removed(manager, left, monkeypatch):
    monkeypatch.setattr(module, "SANDBOX_INSTALLATION", "omen")
    others = [name for name in left if not name.startswith("ours")]
    assert await manager.remove_leftovers() == 2 and list(left) == others


async def test_without_a_name_none_is_removed(manager, left, monkeypatch):
    monkeypatch.setattr(module, "SANDBOX_INSTALLATION", "")
    before = list(left)
    assert await manager.remove_leftovers() == 0 and list(left) == before


@pytest.mark.parametrize("name,labels", [("omen", {"sandbox.installation": "omen"}), ("", {})])
async def test_a_sandbox_carries_the_name_of_its_installation(manager, fake_docker, monkeypatch, name, labels):
    monkeypatch.setattr(module, "SANDBOX_INSTALLATION", name)
    session_id = await manager.create_session()
    assert fake_docker.started[0]["labels"] == {"sandbox.session": session_id, **labels}


async def test_one_that_cannot_be_removed_holds_up_no_other(manager, fake_docker, monkeypatch):
    def remove(force):
        raise APIError("is being removed already")

    removed = []
    monkeypatch.setattr(module, "SANDBOX_INSTALLATION", "omen")
    monkeypatch.setattr(fake_docker.containers, "list", lambda **_: [
        SimpleNamespace(remove=remove), SimpleNamespace(remove=lambda force: removed.append(force)),
    ])
    assert await manager.remove_leftovers() == 1 and removed == [True]
