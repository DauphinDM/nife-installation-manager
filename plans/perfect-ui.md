# Manager UI: fix rendering at the root, then redesign

## Findings (reproduced in a headless tiling compositor)
- GTK never re-lays out on resize: in a tile the UI stays 1200x780 in the corner.
- Enabled buttons stay greyed: `opacity: 55` is baked in at load and never cleared.
- Checkbox boxes and progress fill are erased by a `* {}` CSS rule.
- Text width is estimated, so text wraps early, clips, and sits off its baseline.
- Text updates do not re-run layout; class/visible updates rebuild the window,
  dropping focus and scroll (the filter loses focus after one key).
- Win32: `<scroll>` is not implemented, controls ignore CSS, fonts are 33% too big.

## Contract (`neat_doc`, conductor-owned)
`setTextMeasure`, `Style::{accent,accent_fg,detail_fg}`, `text_align` on buttons,
`border-color: transparent`, `align-self`, `accent-color`, `detail-color`,
`detail` attribute/update field and `label-width` on checkboxes.

## Packages
1. `neat_gtk.cpp` + `neat_doc.*` - conductor.
2. `neat_win32.cpp` - one implementer, verified under Wine + private Xvfb.
3. Manager XML/CSS/host/tests/docs - conductor, after 1.
4. Integrated review, then land Nife first (manager CI builds Nife `development`).

## Acceptance
- Correct at 1200x780, 1900x1040, 950x1040 and light/dark, on GTK and Win32.
- States checked by screenshot: installed, not installed, filtered, partly
  selected, uninstall armed, running operation, error banner, no network.
- Typing a multi-character filter works in the running app.
- `tests/manager.py`, Windows tests, and Nife `neat`/`neat_runtime` tests pass.

## Assumptions
- Release pills, duplicate Refresh button and location card are dropped in favour
  of one state label per release and a sidebar location block.
