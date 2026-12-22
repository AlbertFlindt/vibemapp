"""``python -m vibemapp``."""

from __future__ import annotations

import sys

from . import _preload  # noqa: F401  (gtk4-layer-shell must load before GTK)
from . import cli

if cli.wants(sys.argv[1:]):     # answered by the running app; GTK isn't needed
    sys.exit(cli.run(sys.argv[1:]))

from .main import main  # noqa: E402

sys.exit(main(sys.argv))
