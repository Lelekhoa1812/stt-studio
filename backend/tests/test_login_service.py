"""The optional start-at-login service: install, status and uninstall in a temporary HOME.

The script runs from a copy in a made-up repository with its own fake environment and tools. Nothing here loads or
starts a launch agent: a fake launchctl is first on PATH and leaves a marker file if it is ever run.
"""
import os
import plistlib
import shlex
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "login-service.sh"

pytestmark = pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("bash") or not shutil.which("plutil"),
                                reason="the login service needs macOS, bash and plutil")


def executable(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)
    return path


@pytest.fixture()
def ctx(tmp_path):
    repo = tmp_path / "My Code & <Stuff>" / "stt-studio"
    (repo / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, repo / "scripts" / "login-service.sh")
    python = executable(repo / "backend" / ".venv" / "bin" / "python", f'exec {shlex.quote(sys.executable)} "$@"')
    executable(repo / "backend" / ".venv" / "bin" / "uvicorn", "exit 0")
    (repo / "frontend" / "dist" / "assets").mkdir(parents=True)
    (repo / "frontend" / "dist" / "index.html").write_text("<html></html>")
    tools = tmp_path / "Tools & Things"
    executable(tools / "ffmpeg", "exit 0")
    executable(tools / "ffprobe", "exit 0")
    marker = tmp_path / "launchctl-was-called"
    executable(tools / "launchctl", f"touch {shlex.quote(str(marker))}")
    home = tmp_path / "home dir"
    home.mkdir()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    env = {"HOME": str(home), "PATH": f"{tools}:/usr/bin:/bin", "STT_STUDIO_PORT": str(port)}
    yield SimpleNamespace(repo=repo, python=python, tools=tools, home=home, port=port, env=env,
                          plist=home / "Library" / "LaunchAgents" / "com.sttstudio.server.plist",
                          logs=home / "Library" / "Logs" / "stt-studio")
    assert not marker.exists(), "the script called launchctl"


def run(ctx, *args):
    return subprocess.run(["bash", str(ctx.repo / "scripts" / "login-service.sh"), *args], env=ctx.env,
                          capture_output=True, text=True, timeout=60)


def install(ctx):
    result = run(ctx, "install")
    assert result.returncode == 0, result.stderr
    return result


def listen(port):
    holder = socket.socket()
    holder.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    holder.bind(("127.0.0.1", port))
    holder.listen(8)
    return holder


def test_help_and_unknown_commands(ctx):
    assert "install | uninstall | status" in run(ctx, "--help").stdout
    for args in ((), ("start",), ("install", "extra")):
        assert run(ctx, *args).returncode == 2
    assert not ctx.plist.exists()


def test_install_writes_a_valid_agent_without_secrets(ctx):
    (ctx.repo / ".env").write_text("HF_TOKEN=hf_from_file\n")
    ctx.env["NVIDIA_NIM_API_KEY_1"] = "nvapi-from-shell"
    result = install(ctx)
    subprocess.run(["plutil", "-lint", str(ctx.plist)], check=True, capture_output=True)
    text = ctx.plist.read_text()
    assert "hf_from_file" not in text and "nvapi-from-shell" not in text + result.stdout
    assert "NVIDIA_NIM_API_KEY_1 is set in this shell" in result.stdout
    data = plistlib.loads(ctx.plist.read_bytes())
    assert data["Label"] == "com.sttstudio.server"
    assert data["WorkingDirectory"] == str(ctx.repo)
    assert data["ProgramArguments"][-2:] == [str(ctx.python), str(ctx.port)]
    assert data["EnvironmentVariables"] == {"PATH": f"{ctx.tools}:/usr/bin:/bin:/usr/sbin:/sbin"}
    assert data["RunAtLoad"] is True and data["KeepAlive"] == {"Crashed": True}
    assert data["StandardErrorPath"] == str(ctx.logs / "server.log") and ctx.logs.is_dir()
    assert str(ctx.plist) in result.stdout and "scripts/login-service.sh uninstall" in result.stdout
    assert f"launchctl bootstrap gui/{os.getuid()} " in result.stdout


def test_the_agent_command_runs_uvicorn_and_stands_down_when_the_port_is_taken(ctx):
    install(ctx)
    data = plistlib.loads(ctx.plist.read_bytes())
    called = ctx.home / "python-args"
    executable(ctx.python, f'printf "%s\\n" "$@" > {shlex.quote(str(called))}')

    def start():
        return subprocess.run(data["ProgramArguments"], cwd=data["WorkingDirectory"],
                              env=data["EnvironmentVariables"], capture_output=True, text=True, timeout=60)

    with listen(ctx.port):
        result = start()
    assert result.returncode == 0 and "already in use" in result.stderr and not called.exists()
    assert start().returncode == 0
    assert called.read_text().split() == ["-m", "uvicorn", "backend.app:app", "--host", "127.0.0.1", "--port",
                                          str(ctx.port), "--timeout-graceful-shutdown", "5"]


def test_install_twice_even_while_the_service_answers(ctx):
    install(ctx)
    before = ctx.plist.read_bytes()
    with listen(ctx.port):
        install(ctx)
    assert ctx.plist.read_bytes() == before
    assert [path.name for path in ctx.plist.parent.iterdir()] == [ctx.plist.name]


@pytest.mark.parametrize("missing, said", [("backend/.venv/bin/uvicorn", "start.sh once"),
                                           ("frontend/dist/index.html", "start.sh once"),
                                           ("ffprobe", "ffprobe was not found")])
def test_install_refuses_a_missing_prerequisite(ctx, missing, said):
    (ctx.tools / missing if missing == "ffprobe" else ctx.repo / missing).unlink()
    result = run(ctx, "install")
    assert result.returncode != 0 and said in result.stderr
    assert not ctx.plist.exists()


def test_install_refuses_a_busy_or_invalid_port_and_another_system(ctx):
    with listen(ctx.port):
        assert "already in use" in run(ctx, "install").stderr
    for port in ("0", "70000", "80; true"):
        ctx.env["STT_STUDIO_PORT"] = port
        assert "port number" in run(ctx, "install").stderr, port
    executable(ctx.tools / "uname", "echo Linux")
    assert "only macOS" in run(ctx, "install").stderr
    assert not ctx.plist.exists()


def test_status_and_uninstall(ctx):
    assert "Not installed" in run(ctx, "status").stdout
    assert "Nothing to remove" in run(ctx, "uninstall").stdout
    install(ctx)
    (ctx.logs / "server.log").write_text("".join(f"entry {n:02d}\n" for n in range(1, 26)))
    with listen(ctx.port):
        status = run(ctx, "status").stdout
    assert f"Port {ctx.port} on 127.0.0.1: something is answering" in status
    assert "entry 06" in status and "entry 05" not in status
    removed = run(ctx, "uninstall")
    assert removed.returncode == 0 and not ctx.plist.exists()
    assert f"launchctl bootout gui/{os.getuid()}/com.sttstudio.server" in removed.stdout


def test_a_file_this_script_did_not_write_is_left_alone(ctx):
    ctx.plist.parent.mkdir(parents=True)
    ctx.plist.write_bytes(plistlib.dumps({"Label": "com.sttstudio.server"}))
    before = ctx.plist.read_bytes()
    for command in ("install", "uninstall", "status"):
        assert run(ctx, command).returncode != 0, command
    assert ctx.plist.read_bytes() == before
