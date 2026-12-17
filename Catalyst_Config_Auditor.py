#!/usr/bin/env python3
"""Backward-compatible launcher and import alias to the packaged implementation."""
from pathlib import Path
import sys

_SRC = Path(__file__).resolve().parent / 'src'
if _SRC.is_dir():
    sys.path.insert(0, str(_SRC))
from catalyst_config_auditor import cli as _implementation

if __name__ == '__main__':
    raise SystemExit(_implementation.main())
else:
    sys.modules[__name__] = _implementation
