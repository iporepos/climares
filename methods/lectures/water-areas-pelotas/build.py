"""
build.py
--------
Builds this lecture, figures and PDF, into the local (git-ignored) outputs folder.

Run::

    python build.py --config build.local.toml [--lang en|pt] [--only figures|pdf]

The data and the drawing are in figures.py, the text pages in deck.<lang>.tex, the texts of the
figures in i18n.toml.
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import figures  # noqa: E402
import lecture  # noqa: E402

if __name__ == "__main__":
    lecture.build(HERE, figures, __doc__)
