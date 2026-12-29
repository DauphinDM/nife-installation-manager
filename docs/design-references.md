# Design references

The single Nife Installation Manager is a focused toolchain manager, not an app
store. These references guided the layout and interaction choices:

- **GNOME Software design goals** — one place to see installed releases,
  install/remove components, and refresh, with inline progress and no blank
  screen while work is running. <https://wiki.gnome.org/Design/Apps/Software>
- **KDE Discover / Muon Discover** — list-detail navigation, a simple command
  structure (install, remove, refresh), consistent installed/default badges,
  and filtering/grouping for a larger catalog.
  <https://community.kde.org/KDE_Visual_Design_Group/Muon_Discover>
- **Visual Studio Installer** — workload/component checklist with a selected
  count and a persistent bottom action bar for install/modify.
  <https://learn.microsoft.com/en-us/visualstudio/install/modify-visual-studio>
- **Desktop destructive-action guidance** — uninstall requires an explicit
  second confirmation, stays visually separate from the primary action, and
  cannot run concurrently with other operations.

## Applied in the manager

- Left release sidebar with one state label per release (`Default` or
  `Installed`) and a right detail pane for the selected release.
- Releases are loaded independently from installed state; the UI remains
  usable while refreshing or operating.
- Component list has search/filter by name or description with a match count
  and empty-result feedback, while standard components stay pinned first.
- Persistent footer action bar that only shows actions valid for the selected
  release: primary `Install`/`Apply changes`, `Set default`, `Repair`, and
  `Uninstall` with two-click confirmation.
- One native Neat UI codebase for Linux (GTK 3) and Windows (Win32); no embedded
  browser or separate legacy manager.
