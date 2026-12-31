# Linux nightly legacy catalog fallback

## Goal

Linux `nifeinstall` treats a missing (HTTP 404) `lib/catalog.json` as the
legacy single-`libraries` catalog for nightly releases as well as stable
releases, matching the Windows manager.

## Findings

- Windows `Manager::fetchCatalog` (`packaging/windows/manager_core.cpp:2527-2528`)
  maps a 404 catalog response to the legacy standard catalog for every release,
  including nightly.
- Linux `Catalog::Catalog` (`native/installer/nifeinstall.cpp:253`) calls
  `fetch(..., kMaxJsonBodyBytes, !nightly)`, so only stable releases allow a
  missing catalog; nightly 404 currently fails.
- `plans/installation-manager.md:21,44` says older releases without a catalog
  expose one `libraries` bundle, with no nightly exception.
- Nightly still requires a pinned commit ref before fetching, and non-404
  invalid or empty catalog responses still fail as before.

## Scope

- `native/installer/nifeinstall.cpp`: allow missing catalog responses for
  nightly as well as stable.
- `tests/installation_manager_linux.py`: temporarily remove the nightly fixture
  catalog, assert legacy nightly catalog/install/default/uninstall behavior,
  and restore the fixture.
- `manager/README.md`, this plan: document Linux/Windows parity.
- Non-goals: Windows changes, release metadata, UI, and packaging.

## Verification

- `cmake --build build-helper --target nifeinstall --parallel`
- `python3 tests/installation_manager_linux.py --lib build-helper/share/nife/native/linux-x64/libnifeinstall.so`
- `python3 tests/manager.py --nife-dir /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build --helper-build-dir /tmp/opencode/manager-nightly-legacy/build-helper`
- Acceptance: legacy nightly catalog is `legacy: true` with components
  `compiler`, `libraries`, `examples`, `engine` (baseVersion 0.8.1), `docs`;
  installing `compiler` and `libraries` from the nightly archive works, sets
  default links, writes markers/files, and uninstalls cleanly; existing modern
  nightly catalog and stable legacy tests still pass.

## Assumptions and risks

- Only HTTP 404 means missing catalog; empty or malformed 200 catalog bodies
  still fail validation.
- The fixture nightly reports `baseVersion` 0.8.1, so its legacy catalog
  includes `engine` (unlike legacy stable 0.4.0).
