"""Test bootstrap: expose the repo root as the importable `cat_feeder_monitor` package.

The repository root IS the component directory (flat layout, as installed
under custom_components/). The package name contains underscores, which a
git checkout directory may not, so we alias the root for test imports.
"""

import os
import sys
import types

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_pkg = sys.modules.get("cat_feeder_monitor")
if _pkg is None or not getattr(_pkg, "__path__", None):
    _pkg = types.ModuleType("cat_feeder_monitor")
    _pkg.__path__ = [ROOT]
    sys.modules["cat_feeder_monitor"] = _pkg
