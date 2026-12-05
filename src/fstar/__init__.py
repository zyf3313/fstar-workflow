"""fstar workflow core."""
import sys as _sys
from pathlib import Path as _Path

__version__ = "0.15.0-dev.9"
# S15 sets the release version; --version reads this.
CLI_VERSION = __version__

# Package layout version (restructure design §4.1, P-004/A-004).
# layout 1 = the pre-restructure flat package (top-level fstar.<module>
# modules, skills/agents under resources/).
# layout 2 = core/skills/agents/install/plugins subpackages + integrations/
# beside src/.
# Change rule: whenever the package-assets source-path set or the top-level
# structure of src/fstar/ changes, this number MUST be bumped and a layout
# migration added under src/fstar/install/.
PACKAGE_LAYOUT_VERSION = 2

# The host integrations package (package restructure design §6) sits beside
# src/ at the package root, OUTSIDE the fstar package. Environments that
# only put src/ on sys.path (PYTHONPATH=src in tests, the packaged
# bootstrap) still need to import it, so the package root — computed from
# this file's location, never from cwd — is added here once. The bootstrap
# adds the same root for the packaged layout; this makes the two agree.
_ROOT = _Path(__file__).resolve().parents[2]
if str(_ROOT) not in _sys.path:
    _sys.path.append(str(_ROOT))
