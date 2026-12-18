"""Opt-in dependency setup for a fresh Windows source checkout. Does not start the service."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / ".tools"
GUIDE = ROOT / "services/paimon-guide"
RAG = TOOLS / "paimon-rag"
CONSTRAINTS = ROOT / "tools/paimon-constraints.txt"


def install(target, *requirements):
    # Never merge pip --target installs or replace another checkout's dependency tree.
    files = [CONSTRAINTS, *requirements]
    if GUIDE / "requirements-chatgpt.txt" in files:
        files.append(GUIDE / "requirements-model.txt")
    signature = hashlib.sha256(b"\0".join(path.read_bytes() for path in files)).hexdigest()
    stamp = TOOLS / (".setup-" + target.parent.name + "-" + target.name)
    if target.is_symlink() or target.is_junction():
        raise SystemExit(f"Refusing linked target: {target}")
    if target.exists() and any(target.iterdir()):
        if stamp.is_file() and stamp.read_text(encoding="ascii") == signature:
            print("Reusing", target)
            return
        raise SystemExit(f"Existing dependencies in {target}. Use a clean checkout or manage this directory manually.")
    stamp.unlink(missing_ok=True)
    command = [sys.executable, "-I", "-m", "pip", "install", "--disable-pip-version-check",
               "--no-cache-dir", "--target", str(target), "-c", str(CONSTRAINTS)]
    for path in requirements:
        command.extend(["-r", str(path)])
    subprocess.run(command, cwd=ROOT, check=True)
    stamp.write_text(signature, encoding="ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service", action="store_true", help="Install the HTTP, graph and MCP dependencies")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--rag", action="store_true", help="Install CPU retrieval, download models and build the index")
    group.add_argument("--rebuild", action="store_true", help="Rebuild the index using existing local resources")
    args = parser.parse_args()
    if not (args.service or args.rag or args.rebuild):
        parser.error("choose --service, --rag or --rebuild")
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or sys.maxsize <= 2**32:
        parser.error("use Windows and 64-bit Python 3.12")
    if args.rag and not shutil.which("curl.exe"):
        parser.error("curl.exe is needed for --rag")
    if TOOLS.is_symlink() or TOOLS.is_junction() or (
            (args.rag or args.rebuild) and (RAG.is_symlink() or RAG.is_junction())):
        parser.error("setup requires local directories in a fresh checkout")
    if args.service:
        install(TOOLS / "paimon-mcp", ROOT / "services/paimon-mcp/requirements.txt")
        install(TOOLS / "paimon-chatgpt", GUIDE / "requirements-chatgpt.txt",
                ROOT / "services/paimon-agent/requirements.txt")
    if args.rag:
        install(RAG / "python", GUIDE / "requirements-rag.txt")
    if args.rag or args.rebuild:
        # The game MCP server always reads this directory, even when the HTTP reader has an override.
        command = [sys.executable, "-E", "-S", "-B", "-X", "utf8", str(GUIDE / "handbook_rag.py")]
        if args.rag:
            command.append("--download")
        subprocess.run([*command, "--build"], cwd=ROOT, check=True,
                       env=dict(os.environ, PAIMON_RAG_DIR=str(RAG)))


if __name__ == "__main__":
    main()
