# UI design

The window answers three questions, top to bottom: which release am I looking
at, what is in it, and what can I do with it.

- **Square blocks.** No rounded corners. The selected release carries a 4px
  accent block taken from the Nife mark.
- **One accent, one filled button.** Blue marks selection, state, and the single
  primary action. Red is reserved for Uninstall and errors.
- **Boxes only where they group.** The component list is one framed table with
  hairline rows; headings and text sit directly on the background. Component
  categories are full-width display-only heading rows showing selected counts;
  library categories are indented under the `Libraries` heading.
- **Plain state text.** `Stable release. Installed, used by default.` replaces
  badges, and actions that do not apply are hidden rather than greyed out.
- **Two text sizes for content** (14px body, 13px supporting) plus 18px section
  and 28px page headings.

## Checking a change

Neat layout depends on window size and state, so a single screenshot is not
enough. Check the minimum 920x520, half a 1080p screen, 1200x780, and full 1080p, in dark
and light (`theme="light"`), for: installed, not installed, filtered, armed
uninstall, a running operation, and no network. `tests/manager.py` fails if any
element leaves its parent at those sizes.
