# ASMP v0 design

## Modules

- `asmp/discover.py` — read-only macOS `diskutil` plist parser. Classifies
  protected Apple partitions vs user-carvable partitions vs contiguous
  free-space regions.
- `asmp/allocator.py` — dynamic allocation planner. Given available
  contiguous free bytes and a requested Windows unallocated reserve,
  computes exact partition sizes (accounting for macOS's automatic
  128 MiB `Apple_Boot` companion carve-out on foreign Linux partitions),
  rejects impossible layouts, and generates a `registry.v1.json` document
  conforming to `apple-silicon-multios/interfaces/registry.v1.schema.json`.

## Verified hardware lessons encoded

- `diskutil` carves a 128 MiB `Apple_Boot` companion *out of* each
  foreign-type partition request. ASMP accounts for this explicitly when
  calculating usable partition sizes.
- Never pre-create a `%noformat%` `Apple_APFS` stub partition — macOS's
  APFS driver type-binds empty `Apple_APFS` partitions into a deadlock.
  Always create+format the APFS stub atomically into genuine free space.
