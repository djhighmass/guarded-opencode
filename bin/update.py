#!/usr/bin/env python3
"""Placeholder. `guarded update` is now bin/update.sh (no Python needed).

This file exists only because guarded 0.1.x's own updater refuses a release that has no bin/update.py, so removing it would stop 0.1.x installs
from updating. It is never run by guarded 0.2.0 or later. Delete it in the first release after every 0.1.x install has had time to update (planned: 0.3.0).
"""
import sys
sys.exit("guarded update: this file is no longer used. Run:  guarded update")
