"""Assemble the v6 release in an isolated engine-only staging directory, or verify it offline."""
import argparse
import json
from pathlib import Path
import runpy
import shutil

ROOT = Path(__file__).resolve().parents[1]
BASE = runpy.run_path(str(ROOT / "tools/freeze-paimon.py"))
DEPS = runpy.run_path(str(ROOT / "tools/freeze-paimon-mcp.py"))
REPORT = "installed-manifest.json"
MOD = Path("game/mods/lumine")
ENGINE = {"bin", "bin64", "data", "version.txt"}


def sources():
    paths = set(DEPS["inputs"](True))
    for directory in ("mod/lumine", "services/paimon-guide", ".tools/journey-lua"):
        for path in (ROOT / directory).rglob("*"):
            if "__pycache__" in path.parts or path.suffix in (".pyc", ".pyo"):
                continue
            if path.is_symlink() or path.is_junction():
                raise ValueError(path)
            if not path.is_file():
                continue
            if directory.startswith("services") and (path.suffix not in (".md", ".txt", ".py", ".json")
                    or path.name.startswith(("eval_", "test_"))):
                continue
            paths.add(path.relative_to(ROOT))
    for path in ("tools/start-paimon-acceptance.ps1", "tools/freeze-paimon-integrated.py",
                 "tools/freeze-paimon.py", "tools/test-paimon-layout.py", "tests/paimon_advisor_layout.lua",
                 "tests/paimon_integrated.py", "tests/paimon_integrated_engine.lua",
                 "tests/paimon_advisor_engine.lua", "tools/check-paimon-acceptance.py",
                 "tools/check-paimon-integrated.py"):
        paths.add(Path(path))
    for path in sorted(paths):
        if not (ROOT / path).is_file() or path.is_absolute() or ".." in path.parts:
            raise ValueError(path)
        yield path, MOD / path.relative_to(BASE["MOD"]) if path.is_relative_to(BASE["MOD"]) else path
    yield Path("services/paimon-guide/INTEGRATED.md"), Path("启动.md")


def build(root):
    game = root / "game"
    if (root.is_relative_to(ROOT) or root.name != "0.48.0-integrated-phase6"
            or set(root.iterdir()) != {game} or game.is_junction() or game.is_symlink()
            or {p.name for p in game.iterdir()} != ENGINE):
        raise ValueError("Expected a new isolated v6 folder with only a separate engine copy")
    version = BASE["metadata"](ROOT, BASE["MOD"])
    files = list(sources())
    hashes = BASE["manifest"](root, [Path("game")])
    for source, target in files:
        dest = root / target
        dest.parent.mkdir(parents=True, exist_ok=True)
        hashes[target.as_posix()] = DEPS["digest"](ROOT / source)
        shutil.copyfile(ROOT / source, dest)
    settings = "game/mods/modsettings.lua"
    (root / settings).write_text("-- Local QA. Enable Lumine via the world Mods menu.\n", encoding="ascii")
    hashes[settings] = DEPS["digest"](root / settings)
    BASE["save"](root / REPORT, dict(**version, agent_protocol=6,
                 engine=(game / "version.txt").read_text().strip(), files_sha256=hashes))


def verify(root):
    report = json.loads((root / REPORT).read_text(encoding="utf-8"))
    meta = BASE["metadata"](root, MOD)
    if report["agent_protocol"] != 6 or any(report[k] != v for k, v in meta.items()):
        raise ValueError("Protocol or content revision mismatch")
    for name, digest in report["files_sha256"].items():
        path = root / name
        if not path.resolve(strict=True).is_relative_to(root) or DEPS["digest"](path) != digest:
            raise ValueError(f"Invalid file {name}")
    print(f"Verified {len(report['files_sha256'])} SHA-256 hashes. DST {report['engine']}", meta)


if __name__ == "__main__":
    options = argparse.ArgumentParser(description=__doc__)
    mode = options.add_mutually_exclusive_group(required=True)
    mode.add_argument("--output", type=Path)
    mode.add_argument("--verify", type=Path)
    args = options.parse_args()
    destination = (args.output or args.verify).resolve(strict=True)
    if args.output:
        build(destination)
    verify(destination)
