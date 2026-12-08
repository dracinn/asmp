# STATE — aligned with apple-silicon-multios master plan
Updated: 2026-12-08

## Role
Storage authority: physical disk/free-space discovery, dynamic layout, allocation (decision D3). Python tool with tests.

## Current state
- executor/discover/allocator present; pycache noise now gitignored

## Deployed / live
Not yet wired into installer flow.

## Pending
- integration with ESP pipeline (layout registry consumption)
- registry.v1 schema implementation status unchecked

## Cross-repo rules
- Interface contracts live in `apple-silicon-multios/interfaces/` — implement, don't redefine.
- Build orchestration lives in `evox-build-infra` — don't fork pipeline logic into this repo.
- Nothing is released unless pinned in `evox-m1-manifest/pins/`.
