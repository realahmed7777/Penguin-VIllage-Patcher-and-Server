#!/usr/bin/env python3
from __future__ import annotations
import runpy
from pathlib import Path
runpy.run_path(str(Path(__file__).resolve().parent / "penguin_quick_offline_gui.py"), run_name="__main__")
