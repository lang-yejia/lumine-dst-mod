"""Build or verify the independent Windows MCP or agent distribution. Never stage game data."""
import argparse
from hashlib import file_digest
from importlib.metadata import distributions
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "mcp-manifest.json"
AGENT_MANIFEST = "agent-manifest.json"
AGENT = Path("services/paimon-agent")
GRAPH = Path(".tools/paimon-chatgpt")
RAG = Path(".tools/paimon-rag")
SDK = Path(".tools/paimon-mcp")
GUIDE = Path("services/paimon-guide")
MCP = Path("services/paimon-mcp")


def inputs(agent=False):
    yield Path("tools/freeze-paimon-mcp.py")
    yield Path("tests/paimon_mcp.py")
    for name in ("README.md", "requirements.txt", "server.py", "client.py"):
        yield MCP / name
    for name in ("knowledge.py", "knowledge.json", "handbook_rag.py", "requirements-rag.txt"):
        yield GUIDE / name
    if agent:
        yield Path("tests/paimon_agent.py")
        yield Path("tests/paimon_memory.py")
        for name in ("README.md", "requirements.txt", "cli.py", "runtime.py", "evidence.py", "memory.py", "SKILL.md"):
            yield AGENT / name
        for name in ("chatgpt_model.py", "chatgpt_login.py"):
            yield GUIDE / name
        # Only installed distribution records. Never walk account, log or checkpoint directories.
        base = (ROOT / GRAPH).resolve(strict=True)
        shared = {d.name for d in distributions(path=[str(ROOT / SDK)])}
        for dist in distributions(path=[str(base)]):
            if dist.name in shared:
                continue
            for f in dist.files or ():
                if ".." in f.parts or f.is_absolute() or "__pycache__" in f.parts or f.suffix in (".pyc", ".pyo"):
                    continue
                src = base / f
                if not src.resolve(strict=True).is_relative_to(base) or src.is_symlink():
                    raise ValueError("Unexpected agent dependency")
                yield GRAPH / f
    yield RAG / "handbook.sqlite3"
    for model in ("model", "reranker"):
        for name in ("model_quantized.onnx", "tokenizer.json"):
            yield RAG / model / name
    for relative in (SDK, RAG / "python"):
        base = (ROOT / relative).resolve(strict=True)
        for path in sorted(base.rglob("*")):
            sub = path.relative_to(base)
            if sub.parts[0] in ("bin", "Scripts") or "__pycache__" in sub.parts or path.suffix in (".pyc", ".pyo"):
                continue
            if path.is_symlink() or path.is_junction() or path.name == ".env" or path.suffix in (".key", ".db", ".sqlite3"):
                raise ValueError(f"Unexpected dependency input {sub}")
            if path.is_file():
                yield relative / sub


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def build(target, agent=False):
    if target.is_relative_to(ROOT) or any(target.is_relative_to((ROOT / folder).resolve()) for folder in (SDK, RAG, GRAPH)):
        raise ValueError("Use a new directory outside the project and dependency trees.")
    folders = ([GRAPH] if agent else []) + [RAG / "python", SDK]
    versions = {d.name: d.version for folder in folders
                for d in distributions(path=[str(ROOT / folder)])}
    if agent and not {"langgraph", "langchain-core", "filelock"} <= versions.keys():
        raise ValueError("Missing agent dependencies")
    for name in ("mcp", "pydantic", "sqlite-vec", "onnxruntime", "tokenizers", "numpy"):
        if name not in versions:
            raise ValueError(f"Missing package: {name}")
    kb = json.loads((ROOT / GUIDE / "knowledge.json").read_text(encoding="utf-8"))
    files = {path.as_posix(): digest(ROOT / path) for path in inputs(agent)}
    target.mkdir(parents=True, exist_ok=False)
    for name in files:
        dest = target / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, dest)
    report = dict(mod_version=kb["mod_version"], content_rev=kb["content_rev"],
                  dependencies=versions, files_sha256=files)
    (target / (AGENT_MANIFEST if agent else MANIFEST)).write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def verify(target):
    manifest = AGENT_MANIFEST if (target / AGENT_MANIFEST).exists() else MANIFEST
    report = json.loads((target / manifest).read_text(encoding="utf-8"))
    remaining = dict(report["files_sha256"])
    for item in target.rglob("*"):
        if item.is_symlink() or item.is_junction():
            raise ValueError(f"Linked package file: {item}")
        if item.is_file() and item != target / manifest:
            if remaining.pop(item.relative_to(target).as_posix(), None) != digest(item):
                raise ValueError(f"Unexpected or changed file: {item}")
    if remaining:
        raise ValueError(f"Missing file: {next(iter(remaining))}")
    print(f"Verified {len(report['files_sha256'])} files, revision {report['content_rev']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent", action="store_true", help="Include the bounded LangGraph CLI and model adapter.")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--output", type=Path)
    action.add_argument("--verify", type=Path)
    options = parser.parse_args()
    if options.output:
        build(options.output.resolve(), options.agent)
    verify((options.output or options.verify).resolve())
