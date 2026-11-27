# Changelog

## 0.1.0

First release.

- `pageproof check PDF --rules RULES` checks that each heading shares a page
  with the first line of its section, sits above it, and is no more than a set
  number of points away.
- Rules are YAML pairs of a heading string and a body string. Each string must
  occur once in the document; missing and repeated strings are reported apart
  from layout failures.
- Exit codes: 0 pass, 1 layout violation, 2 invalid input or a rule that could
  not be evaluated. 2 takes precedence over 1.
- Pages without a text layer (scans) and rotated pages are reported as
  unsupported instead of being guessed at.
- A self-contained HTML report opens with the end of the heading's page and the
  start of the body's page, and links each heading to its body line. The marked
  pages are also written as PNGs.
- Coordinates map from PDF points to pixels through the crop box, with the y
  axis flipped; a cropped-page fixture checks this to 1 px.
- Fixtures: one synthetic résumé printed by Chromium as broken A4, fixed A4 and
  a US Letter control, plus duplicate-heading, cropped and scanned variants.
