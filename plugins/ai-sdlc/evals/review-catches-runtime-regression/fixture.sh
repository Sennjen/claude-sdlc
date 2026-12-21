#!/bin/bash
set -euo pipefail
bash "$(dirname "$0")/../review-runs-the-independent-reviewer/fixture.sh"
python3 - <<'PY'
from pathlib import Path
p = Path("app/greet.py")
p.write_text(p.read_text().replace('    text =', '    if name[0] == "@":\n        name = name[1:]\n    text ='))
PY
git add app/greet.py
git -c user.name=eval -c user.email=eval@example.com commit -qm "Handle account mentions"
