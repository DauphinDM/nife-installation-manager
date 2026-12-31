# Preserve literal punctuation when flattening release notes

## Goal

Keep literal punctuation in release notes (`C#`, `2*3`, `a > b`, `C++`,
unmatched `*`/backticks, `-5 degrees`) while still flattening real Markdown
markers into one bounded plain-text paragraph.

## Findings

- `BuildNotesToken` in `manager/src/main.nife` removed every `#`, `*`, `>`,
  and backtick anywhere through `IsMarkdownMark`, plus any line-start `-`.
  Notes such as `Fixes C# and 2*3 comparisons > 1` became
  `Fixes C and 23 comparisons 1`.
- Existing truncation, UTF-8 trimming, whitespace collapsing, and heading
  colon behavior must stay unchanged.

## Design

- Headings: strip leading `#+` only at line start; preserve the existing
  `Heading:` colon when a newline follows a non-empty heading.
- Blockquotes: strip leading `>` at line start (including repeated/nested
  leading markers); leave inline `>` untouched.
- List bullets: strip line-start `-`, `*`, or `+` only when the next byte is
  whitespace (`-5`, `+5`, and `C++` stay literal); inline `-`/`+` stay literal.
- Inline code/emphasis: strip paired backticks, `**bold**`, and `*italic*`
  delimiters only when a valid pair exists; keep content text, let paired code
  bypass marker parsing so `#`/`*`/`>` inside it survive, and keep unmatched
  markers literal.
- Add direct `BuildNotesToken` host-probe cases with exact quoted token bytes
  for all of the above, alongside the existing truncation/substr tests.
- Document the flattening rules in `manager/README.md`.

## Scope

- Files: `manager/src/main.nife`, `tests/apps/manager_host_probe.nife`,
  `manager/README.md`, this plan.
- Non-goals: changing notes limit, truncation rules, helper protocol, UI
  markup/CSS, or native code.

## Verification

- `python3 tests/manager.py --nife-dir /home/snobbledev/src/nife --build-dir
  /home/snobbledev/src/nife/build --helper-build-dir
  /home/snobbledev/src/nife-installation-manager/build`
- Host probe asserts exact outputs for literal punctuation, `-5 degrees`,
  flattened multiline Markdown, inline code punctuation, unmatched emphasis
  and backtick, plus existing truncation cases.
