"""Test bootstrap: expose the component as the importable `cat_feeder_monitor` package.

The component lives under ``custom_components/cat_feeder_monitor`` (the
layout HACS installs). Putting the ``custom_components`` directory on
sys.path makes ``import cat_feeder_monitor`` resolve to that real package.
"""

import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
CUSTOM_COMPONENTS = os.path.join(ROOT, "custom_components")
if CUSTOM_COMPONENTS not in sys.path:
    sys.path.insert(0, CUSTOM_COMPONENTS)
