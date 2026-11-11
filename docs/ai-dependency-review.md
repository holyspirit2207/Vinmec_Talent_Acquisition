# AI dependency review: pypdf

## Decision

- Dependency: `pypdf==6.21.4` (exact production pin in `backend/pyproject.toml`).
- Source/provenance: the `pypdf` project distribution published on PyPI by the
  pypdf maintainers; upstream source is `https://github.com/py-pdf/pypdf`.
- License: BSD-3-Clause, as declared by the upstream project.
- Lock/hash: this repository has no dependency lock or hash convention, so no
  invented lock file or hash entry is added. The exact manifest pin is the
  repository's reproducibility control.
- Compatibility/availability: 6.21.4 is an available pure-Python wheel and
  supports the repository's Python 3.11-or-newer requirement. The current exact
  release is used instead of a range to prevent an unreviewed parser upgrade.

## Security boundary

PDFs are untrusted input. `app.ai.pdf_parser` is the only module that imports
`pypdf`; it runs parsing in a time-bounded subprocess with byte, page, and
character caps. It rejects encryption, malformed input, and the named active
content markers. Failures expose fixed category codes only, never library
objects, exception text, document bytes, or extracted text.

This satisfies AI-IN-02, AI-EG-08, AI-LOG-01, AI-LOG-02, and AI-LOG-07. The
wrapper has no client, socket, network, or content logging behavior.

## Rejected alternatives

- A hand-written PDF parser would increase parser and compatibility risk.
- Calling `pypdf` directly from routes would bypass the isolation boundary.

## Independent review

PASS. An independent implementation reviewer confirmed the exact pin,
provenance/license note, bounded subprocess, fixed-code errors, offline behavior,
and sole-module import rule. A dynamic-import test loophole was found, fixed with
an adjacent AST regression check, and re-reviewed with no blocking findings.
