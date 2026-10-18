# MISSING.md — the claim-check for the curious repo

## The name, checked (2026-10-18)

Searched on GitHub (API search, repos):

- `curious` (repos): many hits — generic word, various projects.
- `curiosity agent` (repos): 257 hits — all RL curiosity modules (FICM, CausalCuriosity),
  not agent primitives that proactively seek information.
- `knowledge gap agent` (repos): not searched separately; the concept of an agent that
  proactively identifies and fills knowledge gaps did not appear in the curiosity-agent
  results.

The slot this repo takes — an agent that proactively scans for knowledge gaps and seeks
information to fill them — did not appear in those hits. The claim stays only that the
specific combination is not there.

## What this repo does NOT claim

- It does not read minds. Gaps are detected by rules (missing files, missing tests,
  unfamiliar extensions, missing docstrings, too many deps).
- It does not "understand" what it doesn't know in the model sense. It checks for
  structural signals (no README, no tests) and reports them.
- It does not generate novel knowledge. It reads files and extracts facts. If the file
  has no docstring, it reports that honestly.

## What is genuinely absent (to build or not to build)

- The portrait: Yogi has the png; the README slot waits.
- Semantic gap detection (using an LLM to infer what's missing) — not built; this repo
  stays deterministic and offline.
- Persistent knowledge store (saving learned facts across sessions) — not built; facts
  are held in session memory only.
- Proactive seeking without being asked — the agent scans when told to scan; it does not
  autonomously poll.