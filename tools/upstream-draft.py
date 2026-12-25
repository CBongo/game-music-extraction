#!/usr/bin/env python3
"""Extract an upstream issue, PR or comment draft from a bead, ready to paste.

Brought over from ghidra-retro-machines (tools/upstream-draft.py there); added here: comment
drafts, --show, and the warning about unfilled placeholders.

The bead is the master copy of every draft (it syncs with `bd dolt push`). The draft is the
LAST block of this shape found in the bead's description, design or notes, or in any of its
comments (oldest first, so a later comment supersedes an earlier draft):

    ---8<--- TITLE ---8<---
    One-line title
    ---8<--- BODY ---8<---
    Markdown body, one line per paragraph (GitHub issue bodies turn single newlines into
    line breaks, so do not hard-wrap it).
    ---8<--- END ---8<---

A draft of a comment on an existing issue or PR leaves out the TITLE marker and the title.

It writes docs/drafts/<bead>.md (gitignored -- a throwaway copy, regenerate it any time) as
the title, a blank line, then the body, and puts that same text on the clipboard: paste it into
the GitHub body field, then cut the first line into the title field.

--audit lists every bead holding a draft block that docs/human-research-todo.md never names
(agents run it after writing or refreshing a draft; see "Text for GitHub" in AGENTS.md).

--show prints the draft and leaves the clipboard and docs/drafts alone. Agents check with this.

Usage: python -I tools/upstream-draft.py <bead-id> [--show] | --audit
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PLACEHOLDER = re.compile(r"#?TODO\b|\[link to[^\]]*\](?!\()")
BLOCK = re.compile(
    r"(?:^---8<--- TITLE ---8<---[ \t]*\n(?P<title>.*?)\n)?"
    r"^---8<--- BODY ---8<---[ \t]*\n(?P<body>.*?)\n"
    r"^---8<--- END ---8<---[ \t]*$",
    re.MULTILINE | re.DOTALL)


def bd_json(*args):
    out = subprocess.run(["bd", *args, "--json"], capture_output=True, text=True,
                         encoding="utf-8", check=True).stdout
    return json.loads(out or "null")


def find_draft(bead):
    """Returns (title, body, source) of the last draft block, or None. A comment has no title."""
    issue = bd_json("show", bead)
    issue = issue[0] if isinstance(issue, list) else issue
    sources = [(field, issue.get(field) or "") for field in ("description", "design", "notes")]
    for comment in bd_json("comments", bead) or []:
        sources.append((f"comment {comment.get('created_at')}", comment.get("text") or ""))
    found = None
    for source, text in sources:
        for match in BLOCK.finditer(text.replace("\r\n", "\n")):
            found = (match.group("title"), match.group("body"), source)
    if found is None:
        return None
    title, body, source = found
    # A title wrapped over several lines is still one title.
    title = " ".join(line.strip() for line in (title or "").splitlines() if line.strip())
    return title, body.strip("\n"), source


def set_clipboard(path):
    """Copies the file's text to the clipboard; returns a note on what happened."""
    if os.name == "nt":
        shell = shutil.which("pwsh") or shutil.which("powershell")
        if shell:
            # Read from the file, not stdin: PowerShell decodes piped stdin with the console
            # code page and would mangle non-ASCII text.
            env = dict(os.environ, GME_DRAFT_PATH=str(path))
            subprocess.run([shell, "-NoProfile", "-Command",
                            "Set-Clipboard -Value (Get-Content -Raw -Encoding UTF8 "
                            "-LiteralPath $env:GME_DRAFT_PATH)"], env=env, check=True)
            return "copied to clipboard"
    for tool in (["pbcopy"], ["wl-copy"], ["xclip", "-selection", "clipboard"]):
        if shutil.which(tool[0]):
            subprocess.run(tool, input=path.read_bytes(), check=True)
            return "copied to clipboard"
    return "NOT copied: no clipboard tool found (open the file instead)"


def audit():
    """Every bead holding a draft block must be named somewhere in
    docs/human-research-todo.md (an open item or an Answered row), so a
    draft never sits on a bead the owner has no pointer to. Prints the beads that are not."""
    repo = Path(__file__).resolve().parent.parent
    todo = (repo / "docs" / "human-research-todo.md").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as tmp:
        dump = Path(tmp) / "beads.jsonl"
        subprocess.run(["bd", "export", "-o", str(dump)], capture_output=True, check=True)
        lines = dump.read_text(encoding="utf-8").splitlines()
    missing = []
    for line in lines:
        issue = json.loads(line)
        if issue.get("_type") != "issue":
            continue
        texts = [issue.get(f) or "" for f in ("description", "design", "notes")]
        texts += [c.get("text") or "" for c in issue.get("comments") or []]
        if not any(BLOCK.search(t.replace("\r\n", "\n")) for t in texts):
            continue
        bead = issue["id"]
        if not re.search(r"`?" + re.escape(bead) + r"(?![\w.])", todo):
            missing.append(f"{bead} [{issue.get('status')}] {issue.get('title', '')[:90]}")
    for m in missing:
        print("NOT IN docs/human-research-todo.md: " + m)
    print(f"audit: {len(missing)} drafted bead(s) with no row in the human TODO")
    return 1 if missing else 0


def main(argv):
    if len(argv) == 2 and argv[1] == "--audit":
        return audit()
    show = "--show" in argv[2:]
    if len(argv) != 2 + show or argv[1].startswith("-"):
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    bead = argv[1]
    draft = find_draft(bead)
    if draft is None:
        print(f"{bead}: no '---8<--- BODY/END ---8<---' draft block found",
              file=sys.stderr)
        return 1
    title, body, source = draft
    text = f"{title}\n\n{body}\n" if title else f"{body}\n"
    unfilled = sorted(set(PLACEHOLDER.findall(text)))
    if show:
        sys.stdout.reconfigure(encoding="utf-8")
        print(text, end="")
        if unfilled:
            print(f"NOT READY, still to fill in: {', '.join(unfilled)}", file=sys.stderr)
        return 0
    out = Path(__file__).resolve().parent.parent / "docs" / "drafts" / f"{bead}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8", newline="\n")
    print(f"{bead}: draft from {source}")
    print(f"  title: {title or '(none: this is a comment)'}")
    print(f"  body:  {len(body)} chars")
    print(f"  file:  {out}")
    print(f"  {set_clipboard(out)}")
    if unfilled:
        print(f"  NOT READY, still to fill in: {', '.join(unfilled)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
