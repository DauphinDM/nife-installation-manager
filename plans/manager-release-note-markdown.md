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
- Paired `_italic_`/`__bold__` delimiters were left literal after the
  punctuation pass, while intraword underscores in identifiers, paths, and
  URLs must stay literal.

## Design

- Headings: strip leading `#+` only at line start; preserve the existing
  `Heading:` colon when a newline follows a non-empty heading.
- Blockquotes: strip leading `>` at line start (including repeated/nested
  leading markers); leave inline `>` untouched.
- List bullets: strip line-start `-`, `*`, or `+` only when the next byte is
  whitespace (`-5`, `+5`, and `C++` stay literal); inline `-`/`+` stay literal.
- Inline code/emphasis: strip paired backticks and matching `*` or `_` runs
  (`*`/`**`/`***`/…, `_`/`__`/`___`/…) only when a valid pair exists; keep
  content text, let paired code bypass marker parsing so `#`/`*`/`>`/`_`
  inside it survive, and keep unmatched markers literal. Emphasis runs strip
  only at real Markdown boundaries: the opening run is not preceded by an
  ASCII alphanumeric or the same delimiter, and the closing run matches the
  opening width, with non-whitespace before it and not followed by an ASCII
  alphanumeric, so `snake_case_name`, `foo_bar_baz`, paths, URLs, `2*3`, and
  `2**3` stay literal. Code spans keep their content untouched.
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
  and backtick, `*italic*`/`**bold**`/`***triple***`/`****four****`/mixed
  asterisk emphasis, `_italic_`/`__bold__`/`___triple___`/`____four____`/mixed
  underscore emphasis, preserved
  `2*3`/`2**3`/`snake_case_name`/`foo_bar_baz`/`C:\path\foo_bar.txt`/URL/
  `a * b`/`a _ b`/code-span underscores, plus existing truncation cases.
