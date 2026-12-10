import sys
from pathlib import Path

# The modules live at the repo root, not in a package.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
