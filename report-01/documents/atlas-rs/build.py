"""
build.py
--------
Builds the Atlas Águas document of the 30 largest cities of Rio Grande do Sul, maps and PDF, into the
local (git-ignored) outputs folder.

Run::

    python build.py --config build.local.toml [--only figures|pdf]

The cities are in cities.toml, the text in report.tex; everything else is shared (../atlas/).
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "atlas"))
import atlas  # noqa: E402

if __name__ == "__main__":
    atlas.build(HERE, __doc__)
