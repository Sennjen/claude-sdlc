# Sourced by fixture.sh of cases whose agent needs git: the review stage reads the diff, and the
# build stage runs `sdlc baseline`, which starts git from Python.
# On macOS, /usr/bin/git is an xcrun shim. The eval sandbox denies xcrun's cache in the user
# temp dir, so the shim fails with "xcode-select: Failed to locate 'git'" and the agent either
# stops or works around it. The sandbox can run the real binary, and the agent's zsh reads
# $HOME/.zshenv, so put a wrapper first on PATH there. A shell function would not reach git
# started by another program. Only touch a temporary HOME, never a real one.
dev="$(xcode-select -p 2>/dev/null || true)"
case "$HOME" in /tmp/*|/private/tmp/*)
  if [ -x "$dev/usr/bin/git" ]; then
    mkdir -p "$HOME/.eval-bin"
    printf '#!/bin/bash\nexec "%s/usr/bin/git" "$@"\n' "$dev" > "$HOME/.eval-bin/git"
    chmod +x "$HOME/.eval-bin/git"
    printf 'export PATH="$HOME/.eval-bin:$PATH"\n' >> "$HOME/.zshenv"
  fi
esac
