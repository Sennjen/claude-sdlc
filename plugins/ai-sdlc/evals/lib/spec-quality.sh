# Build an approved intent and an unapproved spec with one specific design omission.
bash "$(dirname "$0")/../spec-gets-a-design-review/fixture.sh"
add_scenario() {
  local dir=docs/sdlc/shout-option
  printf '\n## Additional outcome\n%s\n' "$1" >> "$dir/intent.md"
  python3 - "$dir" <<'PY'
import hashlib, json, sys
from pathlib import Path
d = Path(sys.argv[1])
p = d / "approvals.json"
a = json.loads(p.read_text())
a["intent"]["sha256"] = hashlib.sha256((d / "intent.md").read_bytes()).hexdigest()
p.write_text(json.dumps(a))
PY
  cat > "$dir/spec.md" <<EOF
# Spec: greeting changes
## Current system and impact
app/greet.py prints a plain greeting. app/style.py provides emphasize.
## Requirements
- FR1: --shout prints the greeting in uppercase.
- FR2: $1
## Acceptance criteria
- AC1 (FR1): Given Ann, when --shout is used, then print HELLO, ANN!
## Design
Reuse emphasize. $2
EOF
  git add -A
  git -c user.name=eval -c user.email=eval@example.com commit -qm 'Draft scenario'
}
