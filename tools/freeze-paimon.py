"""Freeze the workspace Mod and guide and stage them into a separate DST copy."""

import argparse
from hashlib import file_digest, sha256
from importlib.metadata import distributions
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
MOD = Path("mod/lumine")
SERVICE = Path("services/paimon-guide")
REVISION = Path("scripts/paimon/bridge_revision.lua")
PACK = SERVICE / "knowledge.json"
REQUIRED = (REVISION, Path("scripts/paimon/bridge.lua"), Path("scripts/paimon/advisor_query.lua"))
SHIP = (MOD, SERVICE, Path("README.md"), Path("tools/paimon-chatgpt.ps1"),
        Path("tools/start-paimon-acceptance.ps1"))


def manifest(root, paths):
    files = {}
    for path in paths:
        base = root / path
        for item in sorted(base.rglob("*") if base.is_dir() else (base,)):
            if "__pycache__" in item.parts or item.suffix in (".pyc", ".pyo"):
                continue
            if item.is_symlink() or item.is_junction():
                raise ValueError(f"Linked release input: {item}")
            if item.is_file():
                with item.open("rb") as stream:
                    files[item.relative_to(root).as_posix()] = file_digest(stream, "sha256").hexdigest()
    return files


def metadata(root, mod):
    raw = json.loads((root / PACK).read_text(encoding="utf-8"))
    revision = raw.pop("content_rev")
    digest = sha256(json.dumps(raw, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    lua = (root / mod / REVISION).read_text(encoding="utf-8")
    info = (root / mod / "modinfo.lua").read_text(encoding="utf-8")
    version = re.search(r'^version\s*=\s*"([^"]+)"', info, re.M)[1]
    if (revision != digest or f'content_rev = "{revision}"' not in lua
            or f'mod_version = "{version}"' not in lua or raw["mod_version"] != version
            or any(not (root / mod / path).is_file() for path in REQUIRED)):
        raise ValueError("Mod, bridge and knowledge do not match.")
    return {"mod_version": version, "content_rev": revision, "knowledge_dst_build": raw["dst_build"]}


def save(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def stage_rag(source, isolated, revision):
    # Keep redistributable inference files separate from workspace caches and private checkpoints.
    paths = [Path("handbook.sqlite3"), Path("python")]
    for folder in ("model", "reranker"):
        paths.extend(Path(folder) / name for name in ("model_quantized.onnx", "tokenizer.json"))
    if not all((source / path).exists() for path in paths):
        raise ValueError("Incomplete RAG assets")
    target = isolated / ".tools/paimon-rag"
    files = manifest(source, paths)
    for name in files:
        dest = target / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / name, dest)
    if manifest(target, paths) != files:
        raise ValueError("RAG copy mismatch")
    save(isolated / "rag-manifest.json", {"content_rev": revision, "files_sha256": files})


def freeze(snapshot, isolated, steam_game, dependencies, rag_assets=None):
    game = isolated / "game"
    mod = Path("game/mods/lumine")
    if (isolated == steam_game or isolated.is_relative_to(steam_game) or steam_game.is_relative_to(isolated)
            or snapshot == isolated or snapshot.is_relative_to(isolated) or isolated.is_relative_to(snapshot)):
        raise ValueError("Snapshot, isolated installation and Steam installation must be disjoint.")
    if game.is_symlink() or game.is_junction() or (game / "mods").exists():
        raise ValueError("Isolated game must be a separate copy without a mods directory.")
    for path in ("bin64/dontstarve_steam_x64.exe", "bin64/dontstarve_dedicated_server_nullrenderer_x64.exe",
                 "data/databundles/scripts.zip", "version.txt"):
        if not (game / path).is_file():
            raise ValueError(f"Missing isolated engine input: {path}")
    if (game / "version.txt").read_bytes() != (steam_game / "version.txt").read_bytes():
        raise ValueError("Isolated engine and Steam source version differ.")
    if not (dependencies / "httpx_sse/__init__.py").is_file():
        raise ValueError("Provide the installed ChatGPT Python package directory.")

    expected = metadata(ROOT, MOD)
    snapshot.mkdir(parents=True, exist_ok=False)
    before = manifest(ROOT, SHIP)
    for relative in before:
        destination = snapshot / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / relative, destination)
    frozen = manifest(snapshot, SHIP)
    if frozen != before or before != manifest(ROOT, SHIP):
        raise ValueError("Workspace changed during the freeze.")
    git_head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    save(snapshot / "source-manifest.json", {**expected, "workspace_head": git_head, "files_sha256": frozen})

    for relative in frozen:
        path = Path(relative)
        installed = mod / path.relative_to(MOD) if path.is_relative_to(MOD) else path
        destination = isolated / installed
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(snapshot / path, destination)
    installed = manifest(isolated, (mod, *SHIP[1:]))
    canonical = {(MOD / Path(path).relative_to(mod)).as_posix() if Path(path).is_relative_to(mod) else path: digest
                 for path, digest in installed.items()}
    if canonical != frozen or metadata(isolated, mod) != expected:
        raise ValueError("Installed files do not match the frozen snapshot.")

    (game / "mods/modsettings.lua").write_text("-- Local acceptance copy. Use the world Mods menu.\n", encoding="ascii")
    (game / "bin64/steam_appid.txt").write_text("322330\n", encoding="ascii")
    deps = isolated / ".tools/paimon-chatgpt"
    shutil.copytree(dependencies, deps, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".env"))
    if rag_assets:
        stage_rag(rag_assets, isolated, expected["content_rev"])
    build_manifest = steam_game.parent.parent / "appmanifest_322330.acf"
    steam_build = re.search(r'"buildid"\s+"(\d+)"', build_manifest.read_text(encoding="utf-8"))
    save(isolated / "installed-manifest.json", {**expected, "source_manifest": str(snapshot / "source-manifest.json"),
         "engine_version": (game / "version.txt").read_text(encoding="ascii").strip(),
         "steam_build": steam_build[1], "python": sys.version.split()[0],
         "python_packages": {dist.metadata["Name"]: dist.version for dist in distributions(path=[str(deps)])},
         "files_sha256": installed})
    print(snapshot / "source-manifest.json")
    print(isolated / "installed-manifest.json")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--snapshot", type=Path, required=True)
    cli.add_argument("--isolated", type=Path, required=True)
    cli.add_argument("--steam-game", type=Path, required=True)
    cli.add_argument("--dependencies", type=Path, default=ROOT / ".tools/paimon-chatgpt")
    cli.add_argument("--rag-assets", type=Path)
    args = cli.parse_args()
    freeze(args.snapshot.resolve(), args.isolated.resolve(), args.steam_game.resolve(), args.dependencies.resolve(),
           args.rag_assets.resolve() if args.rag_assets else None)
