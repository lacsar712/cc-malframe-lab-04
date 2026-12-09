# -*- coding: utf-8 -*-
"""pytest 引导：把 backend 目录放到 sys.path（本仓服务采用扁平导入）。"""
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
