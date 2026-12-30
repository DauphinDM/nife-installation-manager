# Clear stale component detail on missing description

## Goal

Always send the component `detail` field on `update` commands so reloading a
catalog entry without `description` clears old detail text from the reused row.

## Findings

- `CatalogResponseValid` accepts missing `description` (optional string) and
  `ApplyCatalog` stores an empty span for entries without a string description.
- `SendComponentText` only emitted `"detail"` when the description span was a
  JSON string, so updates for missing descriptions carried `text` only.
- Neat applies `detail` only when present (`has_detail`), so old detail text
  lingered on the reused component slot.

## Design

- In `SendComponentText`, always emit `,\"detail\":` and copy the description
  span when it is a JSON string, otherwise write an empty JSON string (`\"\"`).
- Keep `text` updates and existing raw string passes unchanged so escaping stays
  valid for both described and missing descriptions.

## Scope

- Files: `manager/src/main.nife`, `tests/apps/manager_host_probe.nife`,
  `manager/README.md`, this plan.
- Non-goals: helper protocol, core validators, UI markup/styles.

## Verification

- Host probe: load described components, begin pending catalog, feed a valid
  same-version catalog whose `examples` entry has `id`/`name` but no
  `description`; assert the latest `comp-examples` update contains
  `"text":"Examples"` and `"detail":""`, component state/counts stay valid,
  described entries still emit `detail`, and status returns `Ready`.
- Run full `python3 tests/manager.py --nife-dir
  /home/snobbledev/src/nife --build-dir /home/snobbledev/src/nife/build
  --helper-build-dir /home/snobbledev/src/nife-installation-manager/build`.
