"""Replay the advisor screen in Lua 5.1 using installed DST font metrics."""

import argparse
from io import BytesIO
import json
from pathlib import Path
import sys
from xml.etree import ElementTree
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / ".tools/journey-lua"))
from lupa.lua51 import LuaRuntime


def advances(bundle):
    glyphs = {}
    with ZipFile(bundle) as archive:
        for font in ("fallback_full_packed", "fallback", "bellefair50"):
            with ZipFile(BytesIO(archive.read(f"fonts/{font}.zip"))) as face:
                metrics = ElementTree.fromstring(face.read("font.fnt"))
            size = int(metrics.find("info").attrib["size"])
            glyphs.update({int(char.attrib["id"]): int(char.attrib["xadvance"]) / size
                           for char in metrics.findall("./chars/char")})
    return glyphs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dst-root", required=True, type=Path)
    args = parser.parse_args()
    glyphs = advances(args.dst_root / "data/databundles/fonts.zip")
    lua = LuaRuntime(unpack_returned_tuples=True)
    mod = ROOT / "mod/lumine"
    if not mod.is_dir():
        mod = ROOT / "game/mods/lumine"

    def module(name):
        relative = Path(*name.replace(".", "/").split("/")).with_suffix(".lua")
        path = mod / "scripts" / relative
        return path.read_text(encoding="utf-8") if path.is_file() else None

    lua.globals().ReadLua = module
    lua.globals().MeasureDST = lambda line, size: sum(glyphs.get(ord(char), 1) for char in line) * size
    fixture = ROOT / "tests/paimon_advisor_layout.lua"
    report = lua.execute(fixture.read_text(encoding="utf-8"), name="@" + str(fixture))
    print(json.dumps({key: value for key, value in report.items()}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
