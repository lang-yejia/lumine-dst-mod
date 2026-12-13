"""Verify a staged Paimon installation and load test-only worlds in DST headless."""

import argparse
from contextlib import contextmanager
from hashlib import file_digest
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from uuid import uuid4


PORT = 17654
ROOT = "PaimonAcceptance"


def get_health():
    connection = HTTPConnection("127.0.0.1", PORT, timeout=2)
    try:
        connection.request("GET", "/health")
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(f"/health returned {response.status}")
        return json.loads(response.read())
    finally:
        connection.close()


def verify_files(installation):
    receipt = json.loads((installation / "installed-manifest.json").read_text(encoding="utf-8"))
    source_manifest = Path(receipt["source_manifest"]).resolve()
    snapshot = json.loads(source_manifest.read_text(encoding="utf-8"))
    source_root = source_manifest.parent
    installed_files = receipt["files_sha256"]
    for relative, digest in installed_files.items():
        path = (installation / relative).resolve()
        if not path.is_relative_to(installation):
            raise ValueError(f"Manifest outside the isolated installation: {relative}")
        frozen = "mod/lumine/" + relative.removeprefix("game/mods/lumine/") if relative.startswith("game/mods/lumine/") else relative
        source_path = (source_root / frozen).resolve()
        if not source_path.is_relative_to(source_root):
            raise ValueError(f"Manifest outside the frozen snapshot: {frozen}")
        with path.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != digest or snapshot["files_sha256"][frozen] != digest:
                raise ValueError(f"Frozen file mismatch: {relative}")
        with source_path.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError(f"Frozen snapshot file mismatch: {frozen}")
    if len(installed_files) != len(snapshot["files_sha256"]):
        raise ValueError("Snapshot and installation have different file lists.")
    return receipt


@contextmanager
def guide(installation, logs, mode, model, revision):
    try:
        get_health()
    except (ConnectionRefusedError, TimeoutError):
        pass
    else:
        raise RuntimeError(f"Port {PORT} already has a service. Stop that service in its own terminal.")
    env = os.environ.copy()
    env["PYTHONPATH"] = str(installation / ".tools/paimon-chatgpt")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    command = [sys.executable, "-X", "utf8", "-B", str(installation / "services/paimon-guide/server.py"), "--mode", mode]
    if model and mode == "chatgpt":
        command.extend(("--chatgpt-model", model))
    log = logs / f"guide-{mode}.log"
    with log.open("wb") as output:
        child = subprocess.Popen(command, cwd=installation, env=env, stdout=output, stderr=subprocess.STDOUT,
                                 creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline = time.monotonic() + 35
            while time.monotonic() < deadline:
                if child.poll() is not None:
                    raise RuntimeError(log.read_text(encoding="utf-8", errors="replace").strip())
                try:
                    state = get_health()
                except (ConnectionRefusedError, TimeoutError):
                    time.sleep(0.3)
                    continue
                if (state.get("mode"), state.get("content_rev"), state.get("analysis_protocol")) != (mode, revision, 3):
                    raise RuntimeError(f"Wrong guide on port {PORT}: {state}")
                (logs / f"health-{mode}.json").write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
                print(f"Guide {mode}: {state['content_rev']}", flush=True)
                yield state
                return
            raise RuntimeError(f"Guide {mode} did not start. See {log}.")
        finally:
            if child.poll() is None:
                child.terminate()
                child.wait(timeout=10)


def seed_world(source, destination, cave, previous):
    temp = (Path(os.environ["LOCALAPPDATA"]) / "Temp").resolve()
    source = source.resolve()
    relative = source.relative_to(temp)
    if (len(relative.parts) != 4 or not relative.parts[0].startswith("LumineQA-")
            or relative.parts[1:] != ("LumineIsolated", "LumineQA", "Master")):
        raise ValueError("Only prior LumineQA scratch worlds may be used as seeds.")
    log = (source / "server_log.txt").read_text(encoding="utf-8", errors="replace")
    marker = "LUMINE_QA_PAIMON_ADVISOR_CAVE_PASS" if cave else "LUMINE_QA_PAIMON_ADVISOR_PASS"
    if marker not in log:
        raise ValueError(f"The seed does not have the expected test provenance: {marker}")
    source_save = source / "save"
    session_dirs = list((source_save / "session").iterdir())
    if len(session_dirs) != 1 or not re.fullmatch(r"[0-9A-F]+", session_dirs[0].name):
        raise ValueError("Expected one synthetic world session.")
    session = session_dirs[0]
    copied = [path for path in sorted(session.iterdir()) if path.is_file() and re.fullmatch(r"\d{10}", path.name)]
    if previous:
        copied = copied[:-1]
    if not copied:
        raise ValueError("No world snapshots to stage.")
    new_session = destination / "save/session" / session.name
    new_session.mkdir(parents=True)
    for path in copied:
        shutil.copy2(path, new_session / path.name)
        shutil.copy2(path.with_suffix(".meta"), new_session / (path.name + ".meta"))
    for name in ("shardindex", "shardindex_time"):
        shutil.copy2(source_save / name, destination / "save" / name)
    return {"source": str(source), "session": session.name, "latest_copied_snapshot": copied[-1].name}


def cluster_configuration(cluster, cave, port):
    master = cluster / "Master"
    (cluster / "cluster.ini").write_text(
        "[GAMEPLAY]\ngame_mode = survival\nmax_players = 1\npause_when_empty = false\n"
        f"[NETWORK]\nlan_only_cluster = true\noffline_cluster = true\ncluster_name = Paimon {cluster.name}\n"
        "[MISC]\nconsole_enabled = true\n[SHARD]\nshard_enabled = false\n", encoding="ascii")
    (master / "server.ini").write_text(
        f"[NETWORK]\nserver_port = {port}\n[SHARD]\nis_master = true\n"
        f"[STEAM]\nmaster_server_port = {port + 1}\nauthentication_port = {port + 2}\n", encoding="ascii")
    (master / "modoverrides.lua").write_text(
        "return {lumine={enabled=true,configuration_options={paimon_local_search=true}}}\n", encoding="ascii")
    if cave:
        (master / "worldgenoverride.lua").write_text(
            'return {override_enabled=true,worldgen_preset="DST_CAVE",settings_preset="DST_CAVE"}\n', encoding="ascii")


def native(installation, storage, label, cave, revision, mode, world):
    bin_dir = installation / "game/bin64"
    command = [str(bin_dir / "dontstarve_dedicated_server_nullrenderer_x64.exe"), "-persistent_storage_root",
               str(storage), "-conf_dir", ROOT, "-cluster", label, "-shard", "Master", "-offline", "-console", "-players", "1"]
    master = storage / ROOT / label / "Master"
    log = master / "server_log.txt"
    env = os.environ.copy()
    env["NO_PROXY"] = ",".join(filter(None, (env.get("NO_PROXY"), "127.0.0.1", "localhost")))
    marker = f"PAIMON_RELEASE_ENGINE_OK_{revision}_{str(cave).lower()}"
    completed = re.compile(rf"^\[[^\n]+?\]:\s*{marker}\s*$", re.MULTILINE)
    test = ('local j = require("json"); local rev = require("paimon/bridge_revision");'
            f' assert(rev.content_rev == "{revision}"); assert(TheWorld:HasTag("cave") == {str(cave).lower()});'
            ' assert(TheWorld.components.lumineadvisorworld); assert(GetModRPCHandler("LUMINE_ADVISOR", "interact"));'
            ' assert(require("paimon/bridge").New and require("paimon/advisor_query").BUNDLE);'
            ' local p = assert(SpawnPrefab("lumine")); assert(p.components.lumineadvisor); p:Remove();'
            f' TheSim:QueryServer("http://127.0.0.1:{PORT}/health", function(body, ok, status)'
            ' assert(ok and status == 200); local h = j.decode(body); assert(h.content_rev == rev.content_rev);'
            f' assert(h.mode == "{mode}"); print("{marker}"); end, "GET")')
    with (master / "native-stdout.log").open("wb") as output:
        child = subprocess.Popen(command, cwd=bin_dir, env=env, stdin=subprocess.PIPE, stdout=output,
                                 stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline = time.monotonic() + 100
            sent = False
            while time.monotonic() < deadline:
                lines = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
                if child.poll() is not None or "LUA ERROR stack traceback" in lines or "SOCKET_PORT_ALREADY_IN_USE" in lines:
                    raise RuntimeError(f"Native load failed. See {log}.")
                if not sent and "Reconstructing topology" in lines and lines.count("Reset() returning") >= 2:
                    child.stdin.write((test + "\n").encode("ascii"))
                    child.stdin.flush()
                    sent = True
                if completed.search(lines):
                    storage_line = re.search(r"PersistRootStorage is now (.+)", lines)
                    if storage_line is None or Path(storage_line[1].strip()).resolve() != master.resolve():
                        raise RuntimeError(f"Isolated storage root missing from {log}.")
                    loaded = f"Loading world: session/{world['session']}/{world['latest_copied_snapshot']}"
                    if loaded not in lines:
                        raise RuntimeError(f"Expected snapshot was not loaded. See {log}.")
                    child.stdin.write(b"c_shutdown(false)\n")
                    child.stdin.flush()
                    child.wait(timeout=15)
                    print(f"Native {label}: snapshot {world['latest_copied_snapshot']}, Lua checks and HTTP callback passed", flush=True)
                    return {"log": str(log), "loaded_snapshot": world["latest_copied_snapshot"], "guide_mode": mode}
                time.sleep(.3)
            raise RuntimeError(f"Native smoke timed out (console entered={sent}). See {log}.")
        finally:
            if child.poll() is None:
                child.terminate()
                child.wait(timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--installed", type=Path, required=True)
    parser.add_argument("--surface-seed", type=Path, required=True)
    parser.add_argument("--cave-seed", type=Path, required=True)
    parser.add_argument("--model", default="gpt-6-luna")
    args = parser.parse_args()
    installation = args.installed.resolve()
    receipt = verify_files(installation)
    revision = receipt["content_rev"]
    run = installation / "checks" / uuid4().hex[:8]
    run.mkdir(parents=True)
    storage, results = run / "server-data", {}
    print(run, flush=True)
    for n, (label, seed, cave, previous) in enumerate((
        ("Surface", args.surface_seed, False, False), ("Cave", args.cave_seed, True, False),
        ("OldSurface", args.surface_seed, False, True),
    )):
        cluster = storage / ROOT / label
        results[label] = seed_world(seed, cluster / "Master", cave, previous)
        cluster_configuration(cluster, cave, 42860 + n * 3)
    with guide(installation, run, "mock", None, revision):
        for label in ("Surface", "Cave"):
            world = results[label]
            world.update(native(installation, storage, label, label == "Cave", revision, "mock", world))
    with guide(installation, run, "chatgpt", args.model, revision):
        world = results["OldSurface"]
        world.update(native(installation, storage, "OldSurface", False, revision, "chatgpt", world))
    verify_files(installation)
    (run / "validation.json").write_text(json.dumps({"content_rev": revision, "worlds": results},
                                                  indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
