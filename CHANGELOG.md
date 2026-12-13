# Changelog

## 1.0.0 (2026-12-13)

First public release.

- **Learns the user's server on first use** (`scripts/pulsar_setup.py`). Reads the server's resources and writes a profile outside the skill folder. The profile lists edited stock resources (by file fingerprint), added and removed components and methods, signature changes, extra callbacks, items and jobs. The checker and Claude then treat the server's code as the truth.
- **Names index** (`references/names-index.md`): every server and client callback, event (handled, fired and net sides), item and default job in PulsarFW.
- **Recipes** (`references/recipes.md`): phone app, job, shop, stash, crafting bench, door, ped vendor.
- **Checker**:
  - P050: callbacks nobody registers.
  - P051: undefined items.
  - P052/P053: event names that look like typos.
  - L001/L002, opt-in with `--lua55`: code that won't load on Lua 5.5 (FiveM Enhanced server). The skill targets legacy FiveM (Lua 5.4) and never rewrites code for Enhanced unless asked.
  - The server profile now replaces upstream component entries, so methods a server removed are reported.
- Self-test (`tests/run_tests.py`) and a maintainer script to refresh the index from GitHub (`scripts/update_upstream.py`).
- Index built from 68 `pulsar_*` repositories of github.com/PulsarFW (latest upstream commit 2026-11-28).
