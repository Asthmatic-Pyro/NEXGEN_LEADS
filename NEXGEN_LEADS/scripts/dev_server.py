#!/usr/bin/env python
"""Run the dev server. Use this for full route support (Setup page) on Windows.
With --reload, uvicorn's reloader can miss some routes on Windows; this script
runs without reload. For file watching, use an external tool or run with
--reload when you don't need the Setup page."""
import os
import sys

# Ensure project root is on path
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PORT", "8000"))
    uvicorn.run(
        "backend.main:app",
        host="0.0.0.0",
        port=port,
        reload=False,
    )
