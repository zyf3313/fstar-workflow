"""fstar workflow core."""
import sys as _sys
from pathlib import Path as _Path

__version__ = "0.1.0"

# The host integrations package (package restructure design §6) sits beside
# src/ at the package root, OUTSIDE the fstar package. Environments that
# only put src/ on sys.path (PYTHONPATH=src in tests, the packaged
# bootstrap) still need to import it, so the package root — computed from
# this file's location, never from cwd — is added here once. The bootstrap
# adds the same root for the packaged layout; this makes the two agree.
_ROOT = _Path(__file__).resolve().parents[2]
if str(_ROOT) not in _sys.path:
    _sys.path.append(str(_ROOT))
