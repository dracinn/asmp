# AGENTS — asmp

Pure Python. No build.
```sh
python3 -m pytest tests/    # or: python3 -m unittest discover tests
```
Rules: read-only physical discovery is safe; any write path requires explicit
user confirmation — this tool is the partition authority, mistakes are data loss.
Interfaces: implement, don't redefine, apple-silicon-multios/interfaces/registry-v1.
