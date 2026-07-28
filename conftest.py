"""Ensure the repository root is importable so tests can import the
`scripts` and `experiments` helper packages regardless of how pytest is
invoked."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
