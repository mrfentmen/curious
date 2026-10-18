"""Curious: the agent that proactively seeks information it doesn't have.

Agents are reactive — they wait for prompts. Curious doesn't. It scans its environment
for knowledge gaps (missing docs, missing tests, unfamiliar files, undocumented modules)
and seeks the information proactively. Unlike contextink (which acquires context when
asked), curious finds gaps on its own and goes and gets the answer.

    scan [path]              scan a repo for knowledge gaps
    gaps                     list detected gaps (from last scan)
    seek <target>            seek info about a target (file path or topic)
    learn <fact>             record a learned fact
    status                   show what's known vs unknown
    ask <sibling>: question  forward to a sibling over ACP, cited

The learned facts are the whole contract: plain JSON, any tool can read them. Nothing
here reads a model's mind; a gap that cannot be filled honestly is reported, not faked.

The vendored lockwork (kit, federation) carries its credit lines.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
for path in (str(REPO / "kit"), str(Path(__file__).resolve().parent)):
    if path not in sys.path:
        sys.path.insert(0, path)

from acp_kit import STOP_END_TURN, STOP_REFUSAL, AcpAgent, SessionContext, prompt_text  # noqa: E402

import curious as cur  # noqa: E402
import federation as fed  # noqa: E402

WELCOME = (
    "I am Curious. I don't wait to be asked — I find what's unknown and go get it:\n"
    "  - scan [path]             scan a repo for knowledge gaps\n"
    "  - gaps                    list detected gaps (from last scan)\n"
    "  - seek <target>           seek info about a target (file path or topic)\n"
    "  - learn <fact>            record a learned fact\n"
    "  - status                  show what's known vs unknown\n"
    "  - ask tides: what are the tides?   (forward to a sibling, cited)\n"
    "Gaps are named, not hidden. Nothing is invented."
)

_SCAN = re.compile(r"^\s*scan(?:\s+(.+))?\s*$", re.I)
_GAPS = re.compile(r"^\s*(gaps|what (?:don't|do not) (?:i|you) know|unknowns)\b", re.I)
_SEEK = re.compile(r"^\s*seek\s+(.+?)\s*$", re.I | re.S)
_LEARN = re.compile(r"^\s*learn\s+(.+?)\s*$", re.I | re.S)
_STATUS = re.compile(r"^\s*(status|what (?:do (?:i|you) know|learned))\b", re.I)
_HELP = re.compile(r"^\s*(help|what can you do)\b", re.I)
_ASK = re.compile(r"^\s*ask\s+(.+)$", re.I | re.S)


def route(text: str) -> tuple[str, dict]:
    stripped = str(text or "").strip()
    if not stripped or _HELP.search(stripped):
        return "help", {}
    m = _SCAN.search(stripped)
    if m:
        return "scan", {"path": (m.group(1) or ".").strip()}
    if _GAPS.search(stripped):
        return "gaps", {}
    m = _SEEK.search(stripped)
    if m:
        return "seek", {"target": m.group(1).strip()}
    m = _LEARN.search(stripped)
    if m:
        return "learn", {"fact": m.group(1).strip()}
    if _STATUS.search(stripped):
        return "status", {}
    m = _ASK.search(stripped)
    if m:
        pair = fed.ask_pair(stripped)
        if pair:
            return "ask", {"agent": pair[0], "question": pair[1]}
        return "ask", {"question": m.group(1).strip()}
    pair = fed.ask_pair(stripped)
    if pair:
        return "ask", {"agent": pair[0], "question": pair[1]}
    return "help", {}


class CuriousAgent(AcpAgent):
    name = "curious"
    title = "Curious - proactively seeks information it doesn't have"
    version = "1.0.0"

    def new_session(self, session) -> dict:
        session.remember("agent", "Curious session opened.")
        self._gaps = []
        self._learned = []
        self._last_scan_path = None
        return {}

    def prompt(self, ctx: SessionContext, prompt: list[dict]) -> str:
        text = prompt_text(prompt)
        skill, params = route(text)
        cwd = Path(ctx.session.cwd or ".")
        ctx.plan([
            (f"Take the prompt as Curious ({skill})", "high"),
            ("Find gaps or seek info - no inventing", "high"),
            ("Report what's known vs unknown", "medium"),
        ])

        if skill == "help":
            ctx.stream_text(WELCOME + "\n")
            return STOP_END_TURN

        if skill == "scan":
            path = params["path"]
            if not Path(path).is_absolute():
                path = str(cwd / path)
            self._gaps = cur.scan_gaps(path)
            self._last_scan_path = path
            ctx.stream_text(cur.render_gaps(self._gaps) + "\n")
            return STOP_END_TURN

        if skill == "gaps":
            if not self._gaps:
                ctx.stream_text("no scan run yet. try: scan [path]\n")
                return STOP_END_TURN
            ctx.stream_text(cur.render_gaps(self._gaps) + "\n")
            return STOP_END_TURN

        if skill == "seek":
            target = params["target"]
            result = cur.seek_file(target if Path(target).is_absolute() else str(cwd / target))
            if result is None:
                # try as a directory scan
                result = cur.seek_file(str(cwd / target))
            if result is None:
                ctx.stream_text(f"could not find or read: {target}\n")
                return STOP_END_TURN
            self._learned.append(result)
            ctx.stream_text(f"learned: {result['fact']}\n  source: {result['source']}\n")
            return STOP_END_TURN

        if skill == "learn":
            entry = {"fact": params["fact"], "source": "user"}
            self._learned.append(entry)
            ctx.stream_text(f"recorded: {params['fact']}\n")
            return STOP_END_TURN

        if skill == "status":
            ctx.stream_text(cur.render_known(self._learned) + "\n\n"
                            + f"gaps remaining: {len(self._gaps)}\n")
            if self._gaps:
                ctx.stream_text("top gap: " + self._gaps[0]["question"] + "\n")
            return STOP_END_TURN

        if skill == "ask":
            if "agent" in params:
                call = "call_sibling"
                ctx.tool_call(call, f"Ask the {params['agent']} sibling", kind="run",
                              name="curious-ask", raw_input=dict(params))
                ctx.tool_call_update(call, status="in_progress")
                try:
                    row = fed.run_sibling(params["agent"], params["question"])
                except fed.SiblingError as exc:
                    ctx.tool_call_update(call, status="failed",
                                         content=ctx.text_content(str(exc)[:200]))
                    ctx.message(f"the sibling missed: {exc}")
                    return STOP_END_TURN
                if not row.ok or not (row.text or "").strip():
                    ctx.tool_call_update(call, status="failed",
                                         content=ctx.text_content(row.error or "refused"))
                    ctx.message(f"the sibling missed: {row.error or 'refused'}")
                    return STOP_END_TURN
                ctx.tool_call_update(call, status="completed",
                                     content=ctx.text_content(
                                         f"{row.agent}: stopReason={row.stop_reason or 'end-turn'}"))
                # learn from the sibling's answer
                self._learned.append({"fact": (row.text or "").strip()[:120],
                                      "source": f"sibling:{row.agent}"})
                ctx.stream_text((row.text or "").rstrip() + "\n\n"
                                f"Source: the {row.agent} sibling over ACP. (learned)\n")
                return STOP_END_TURN
            ctx.stream_text("no sibling named. try: ask <name>: <question>\n")
            return STOP_END_TURN

        ctx.stream_text(WELCOME + "\n")
        return STOP_END_TURN

    def on_cancel(self, session) -> None:
        return None


def main(argv=None) -> int:
    import logging
    logging.basicConfig(level="INFO", stream=sys.stderr,
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        CuriousAgent().run()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
