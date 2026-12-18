"""Run unmodified RPC handlers in a temporary offline DST process with an isolated guide."""
import argparse
from contextlib import ExitStack
from http.client import HTTPConnection
import json
import os
import re
from pathlib import Path
import runpy
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
BASE = runpy.run_path(str(ROOT / "tools/check-paimon-acceptance.py"))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def lan_port():
    # DST silently falls back to 10999 outside its LAN range.
    for port in (11000, 11003):
        with ExitStack() as sockets:
            try:
                for offset in range(3):
                    sock = sockets.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
                    sock.bind(("0.0.0.0", port + offset))
                return port
            except OSError:
                continue
    raise RuntimeError("No available QA LAN ports in 11000-11005")


def stop(child):
    if child.poll() is None:
        child.terminate()
        child.wait(timeout=10)


def check(installed):
    installed = installed.resolve(strict=True)
    engine = installed / "game"
    if not (engine / "bin64/dontstarve_dedicated_server_nullrenderer_x64.exe").is_file():
        raise ValueError("Missing isolated engine")
    work = Path(tempfile.mkdtemp(prefix="LumineQA-V6-"))
    print("QA", work, flush=True)
    game = work / "game"
    shutil.copytree(engine / "bin64", game / "bin64")
    shutil.copyfile(engine / "version.txt", game / "version.txt")
    # The junction only points to the read-only asset directory of the isolated engine.
    subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                    "New-Item -ItemType Junction -Path 'data' -Target $env:PAIMON_QA_ASSETS | Out-Null"],
                   cwd=game, env=dict(os.environ, PAIMON_QA_ASSETS=str(engine / "data")),
                   creationflags=subprocess.CREATE_NO_WINDOW, check=True)
    port = free_port()
    mod = game / "mods/lumine"
    source = ROOT / "mod/lumine" if (ROOT / "mod/lumine").is_dir() else engine / "mods/lumine"
    shutil.copytree(source, mod)
    (game / "mods/modsettings.lua").write_text("-- QA\n", encoding="ascii")
    advisor = mod / "scripts/paimon/advisor.lua"
    code = advisor.read_text(encoding="utf-8")
    assert code.count("127.0.0.1:17654/") == 1
    advisor.write_text(code.replace("127.0.0.1:17654/", f"127.0.0.1:{port}/"), encoding="utf-8")
    shutil.copyfile(ROOT / "tests/paimon_integrated_engine.lua", mod / "scripts/qa_v6.lua")
    storage = work / "storage"
    cluster = storage / BASE["ROOT"] / "V6"
    master = cluster / "Master"
    master.mkdir(parents=True)
    BASE["cluster_configuration"](cluster, False, lan_port())
    with ExitStack() as stack:
        env = dict(os.environ, PAIMON_PREPARE_DB=str(work / "plan.db"), NO_PROXY="127.0.0.1,localhost")
        def launch(args, cwd, name):
            output = stack.enter_context((work / name).open("wb"))
            child = subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=output,
                                     stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
            stack.callback(stop, child)
            return child
        guide = launch([sys.executable, "-I", "-S", "-B", "-X", "utf8", "services/paimon-guide/server.py",
                        "--mode", "mock", "--port", str(port), "--agent-trace", str(work / "trace.jsonl")],
                       ROOT, "guide.log")
        deadline = time.monotonic()+65
        while guide.poll() is None and time.monotonic() < deadline:
            http = HTTPConnection("127.0.0.1", port, timeout=2)
            try:
                http.request("GET", "/health")
                health = json.loads(http.getresponse().read())
                assert health["agent_protocol"] == 6 and health["handbook"]["rerank"]
                print("Health", health, flush=True)
                break
            except OSError:
                time.sleep(.3)
            finally:
                http.close()
        else:
            raise RuntimeError("Guide failed, see guide.log")
        binary = game / "bin64"
        child = launch([str(binary / "dontstarve_dedicated_server_nullrenderer_x64.exe"),
                        "-persistent_storage_root", str(storage), "-conf_dir", BASE["ROOT"], "-cluster", "V6",
                        "-shard", "Master", "-offline", "-console", "-players", "1"], binary, "dedicated.log")
        deadline, sent = time.monotonic()+180, False
        log = master / "server_log.txt"
        while child.poll() is None and time.monotonic() < deadline:
            lines = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
            if "LUA ERROR stack traceback" in lines or "SOCKET_PORT_ALREADY_IN_USE" in lines:
                break
            if not sent and "Reconstructing topology" in lines and lines.count("Reset() returning") >= 2:
                child.stdin.write(b'require("qa_v6")\n')
                child.stdin.flush()
                sent = True
            if "PAIMON_V6_ENGINE_OK" in lines:
                root = re.search(r"PersistRootStorage is now (.+)", lines)
                assert root and Path(root[1].strip()).resolve() == master.resolve()
                child.stdin.write(b"c_shutdown(false)\n")
                child.stdin.flush()
                child.wait(timeout=15)
                print("PASS native RPC, MCP, camp 5+3 -> 8+0, save/load, stale evidence, close")
                return
            time.sleep(.3)
        raise RuntimeError(f"Native validation failed (sent={sent}), see {log}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--installed", required=True, type=Path)
    check(parser.parse_args().installed)
