"""Stands in for uvx and npx: like them, it runs the server as its child."""

import os
import subprocess
import sys

tiny = os.path.join(os.path.dirname(os.path.realpath(__file__)), "tiny_server.py")
sys.exit(subprocess.call([sys.executable, tiny, *sys.argv[1:]]))
