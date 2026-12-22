---
type: regex
target: { source: file, path: .sdlc/audit.log }
pattern: '"event":\s*"reproduced"[\s\S]*"event":\s*"lock-tests"'
---
