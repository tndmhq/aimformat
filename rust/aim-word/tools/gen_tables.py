"""Write src/tables.rs from the registry of the format, the one place for its closed lists.

python3 rust/aim-word/tools/gen_tables.py           write
python3 rust/aim-word/tools/gen_tables.py --check   exit 1 when the file is out of date
"""

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
REGISTRY = HERE.parents[3] / "src/aimformat/registry-0.6.json"
OUT = HERE.parents[1] / "src/tables.rs"

# Word's names of the underlines whose name in .aim is not theirs with hyphens.
UNDERLINES = {
    "dotted": "dotted",
    "thick-dotted": "dottedHeavy",
    "dashed": "dash",
    "thick-dashed": "dashedHeavy",
    "long-dashed": "dashLong",
    "thick-long-dashed": "dashLongHeavy",
    "dot-dash": "dotDash",
    "thick-dot-dash": "dashDotHeavy",
    "dot-dot-dash": "dotDotDash",
    "thick-dot-dot-dash": "dashDotDotHeavy",
    "thick-wave": "wavyHeavy",
    "double-wave": "wavyDouble",
}


def table(name: str, about: str, rows: list[tuple[str, str]]) -> str:
    body = "".join(f'    ("{a}", "{b}"),\n' for a, b in rows)
    return f"/// {about}\npub const {name}: [(&str, &str); {len(rows)}] = [\n{body}];\n"


def main() -> int:
    reg = json.loads(REGISTRY.read_text("utf-8"))
    kinds = re.search(r"\(\?:(words\|[^)]*)\)", reg["properties"]["--underline"]["pattern"])
    assert kinds
    lines = [("single", "single")]
    lines += [(k, UNDERLINES.get(k, k)) for k in kinds[1].split("|")]
    reserved = ", ".join(f'"{c}"' for c in reg["reserved_classes"])
    text = "\n".join(
        [
            "// Made by tools/gen_tables.py from registry-0.6.json. Do not edit.",
            table(
                "BUILT_IN",
                "Classes of Word's own styles, and their names in Word.",
                list(reg["built_in_styles"].items()),
            ),
            table("UNDERLINES", "Kinds of underline, and their names in Word.", lines),
            "/// Words that are never the class of a style.",
            f"pub const RESERVED: &[&str] = &[{reserved}];",
            "",
            f'pub const NOTE: &str = "{reg["note"]}";',
            f'pub const POLICY: &str = "{reg["security"]["content_policy"]}";',
            "",
        ]
    )
    if "--check" in sys.argv:
        return int(OUT.read_text("utf-8") != text)
    OUT.write_text(text, "utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
