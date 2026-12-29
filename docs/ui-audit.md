# UI audit and layout rules

The manager uses Neat XML/CSS rendered by GTK 3 on Linux and Win32 on Windows.
This audit lists the element-level layout decisions and the Neat renderer
quirks handled while refining the UI.

## Renderer rules discovered

- `align-items` in this Neat CSS dialect sets the node's own alignment in its
  parent, not its children's alignment. A leaf in a row needs
  `align-items: center` to vertically center; a full-width column child must
  not set `align-items` or it shrinks to its content width.
- `<divider>` is not drawn by the GTK backend. Visible rules, accent bars, and
  separators use zero-padding `<panel>` nodes with explicit sizes and shared
  theme colors.
- GTK adds CSS padding around scroll widgets on top of the requested rect.
  The release-notes scroll therefore keeps zero CSS padding and puts inset
  spacing on its text node.
- Native buttons center their labels on both GTK and Win32. Release titles are
  designed as centered rail entries with centered status badges underneath
  instead of relying on unsupported left-aligned button text.
- Fixed 48/53 slot limits stay unchanged; all host-updated ids remain stable.

## Element audit

| Element | Decision |
| --- | --- |
| Shell / sidebar | 288px flat blue-black rail with a 1px divider before the local-helper footer; 12–20px spacing scale instead of mixed gaps. |
| Brand | 38px canonical blocky blue N mark, 19px name, small uppercase `INSTALLATION MANAGER` subtitle; vertically aligned as a compact block. |
| Releases header | 10px uppercase label, compact 26px square Refresh button, clear right alignment. |
| Release list | Flat centered title buttons (34px) instead of heavy boxed cards; selected release gets a blue-tinted fill and 1px blue border. Channel/status pills are centered under the title with equal spacer rails; redundant meta text is hidden while ids remain for host updates. |
| Release header | Blue rule + `NIFE TOOLCHAIN` eyebrow, 27px release title, channel/state badges only; redundant release meta hidden. |
| Install location | Compact single panel (308px) with label and Open Folder/Refresh in one top row, then bold path and compiler hint; no stacked floating card gaps. |
| Release notes | Full-width strip with uppercase `RELEASE NOTES` label and a compact scrollable note box; text wraps inside instead of a fixed-width empty box. |
| Banner | Compact square-corner alert strip with 26px Dismiss button; stays hidden unless an error/status requires it. |
| Components header | Blue 8px square marker, single-line 16px `Components` heading, count, right-aligned 200px search field, and `Select all`/`Clear all` button all vertically centered. |
| Filter / note | Filter input has square 30px height matching the header row; note explains automatic dependency expansion, or shows `Showing N of M components.` / `No components match the filter.` |
| Component list | 40px flat rows with 5px gaps, square checkboxes, 12.5px labels, full-width layout with a reserved right scrollbar gutter. |
| Footer | Single 56px command bar: centered status + 4px progress on the left; equal-height 34px actions on the right. Maintenance buttons (Set default, Repair) are outline secondary, separated from destructive Uninstall (outline danger) and primary Modify (solid blue) by a 1px rule. |
| Light theme | Same layout and hierarchy with sky-blue surfaces, darker accent for contrast, and white rows. |
