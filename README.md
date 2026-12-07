# ASMP — Apple Silicon Multi-OS Storage & Partition Manager

Storage authority for the bare-metal Apple Silicon multi-OS project
(decision D3 in `apple-silicon-multios`).

ASMP owns:
- physical disk and free-space discovery (read-only)
- dynamic storage allocation (never hardcoding Android userdata size)
- transactional partition planning and execution safety guards
- writing the Shared Environment Registry (`/asmp/registry.v1.json`)
  consumed by Ghidora

## Non-negotiable invariants

1. Apple system partitions (`Apple_APFS_ISC`, macOS container,
   `Apple_APFS_Recovery`) are strictly immutable.
2. Partition identity always uses GPT `PARTUUID` (uppercase canonical),
   never BSD `diskXsY` indices (macOS renumbers GPT indices dynamically).
3. Android userdata size is computed dynamically from remaining approved
   storage after fixed floors and unallocated reserves.
4. Windows space stays unallocated (`reserved_free_bytes`) until the
   Windows alpha supplies real partition requirements.
