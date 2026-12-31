# Fix release note truncation for long notes and UTF-8

## Goal

Keep long release notes visible instead of showing "No release notes
provided." when the first 260 bytes contain no space, and never cut a UTF-8
code point when truncating.

## Findings

- `BuildNotesToken` in `manager/src/main.nife` flattens Markdown release notes
  into a bounded buffer (`NotesLimit()` = 260 bytes). When input remains after
  the bound, it trims back to the last space. If the retained prefix has no
  space, the trim count reaches zero and the function returns `-1`, which the
  renderer treats as missing notes.
- The retained prefix can also end inside a multibyte UTF-8 code point when
  the 260-byte boundary falls mid-character, so appending `...` would emit
  invalid UTF-8.
- Existing short notes, Markdown flattening, whitespace-only handling, and the
  word-trim behavior for notes that do contain a space should stay as they are.

## Design

- In the truncation branch, keep the existing trim-to-last-space and
  trailing-space removal when a space exists in the retained prefix. When no
  space exists, keep the full retained prefix rather than returning `-1`.
- Trim an incomplete trailing UTF-8 sequence after trimming: scan trailing
  continuation bytes back to the lead byte, check the expected sequence width,
  and drop the incomplete sequence (or invalid trailing continuations) before
  appending `...`.
- Bound the flattening limit by the decoded buffer capacity minus room for one
  possible space insertion and the three-byte ellipsis, and check space before
  appending `...`. The normal 16 KiB scratch buffer keeps the 260-byte limit.
- Add direct `BuildNotesToken` host-probe cases: long ASCII with no spaces,
  long repeated 3-byte UTF-8 across the boundary, space-separated long text,
  short notes unchanged, and whitespace-only -> `-1`.
- Document the truncation behavior in `manager/README.md`.

## Scope

- Files: `manager/src/main.nife`, `tests/apps/manager_host_probe.nife`,
  `manager/README.md`, this plan.
- Non-goals: changing `NotesLimit()`, Markdown flattening rules, UI markup/CSS,
  helper protocol, or Rust/native code.

## Verification

- `python3 tests/manager.py --nife-dir /home/snobbledev/src/nife --build-dir
  /home/snobbledev/src/nife/build --helper-build-dir
  /home/snobbledev/src/nife-installation-manager/build` (includes the host
  probe and Linux/Wine checks).
- Host probe asserts exact token bytes for ASCII no-space truncation, UTF-8
  complete-code-point prefix plus `...`, word-boundary trimming plus `...`,
  unchanged short notes, and `-1` for whitespace-only notes.
