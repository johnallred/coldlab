"""No commit in this repository credits an AI tool as an author or co-author.

GitHub lists every `Co-Authored-By:` identity in a repository's contributors,
and AI coding tools add one by default. The owner wants every commit attributed
to him alone, so this checks the whole history: the commit-msg hook in
`.githooks/` strips the trailers on a clone where it is enabled, and this test
fails in CI for a commit that reached the repository without it.

Skipped outside a git checkout, for example in a copied tree. CI checks out the
full history (`fetch-depth: 0`) so every commit is read, not only the last.
"""

from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path

# The repository root is where the hook lives. Looking for `.git` instead
# found nothing in a copy without history, such as the cold-start sandbox,
# and walked up to `/`, so the hook test failed there while passing in every
# real checkout.
ROOT = Path(__file__).resolve().parent
while ROOT != ROOT.parent and not (ROOT / ".githooks").exists():
    ROOT = ROOT.parent

TRAILER = re.compile(
    r"^\s*(co-authored-by:.*(claude|anthropic)|claude-session:)|^\W*generated with \[claude code\]",
    re.IGNORECASE | re.MULTILINE,
)
IDENTITY = re.compile(r"anthropic|\bclaude\b", re.IGNORECASE)


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True)


class NoAiAttribution(unittest.TestCase):
    def test_no_commit_credits_an_ai_tool(self) -> None:
        if not (ROOT / ".git").exists() or _git("rev-parse", "--git-dir").returncode:
            self.skipTest("not a git checkout")
        log = _git("log", "--format=%H%x00%an <%ae>%x00%cn <%ce>%x00%B%x1e")
        self.assertEqual(log.returncode, 0, log.stderr)
        offenders = []
        for record in log.stdout.split("\x1e"):
            if not record.strip():
                continue
            sha, author, committer, body = record.strip("\n").split("\x00", 3)
            if TRAILER.search(body) or IDENTITY.search(author) or IDENTITY.search(committer):
                offenders.append(sha[:7])
        self.assertFalse(
            offenders,
            "commits crediting an AI tool (strip the trailer and rewrite them): "
            + ", ".join(offenders),
        )

    def test_the_hook_strips_the_trailers(self) -> None:
        hook = ROOT / ".githooks" / "commit-msg"
        self.assertTrue(hook.exists(), "the commit-msg hook is missing")
        import os
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            msg = Path(tmp) / "MSG"
            msg.write_text(
                "Fix the thing\n\nBody line.\n\n"
                "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\n"
                "Claude-Session: https://claude.ai/code/session_x\n"
                "🤖 Generated with [Claude Code](https://claude.com/claude-code)\n",
                encoding="utf-8",
            )
            done = subprocess.run(["sh", str(hook), str(msg)], capture_output=True, text=True,
                                  env={**os.environ, "LC_ALL": "C.UTF-8"})
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(msg.read_text(encoding="utf-8"), "Fix the thing\n\nBody line.\n")

            # A message that only mentions a trailer keeps every line.
            prose = "Strip trailers\n\nRemoves 'Generated with Claude Code' lines and\nClaude-Session links.\n"
            msg.write_text(prose, encoding="utf-8")
            subprocess.run(["sh", str(hook), str(msg)], check=True)
            self.assertEqual(msg.read_text(encoding="utf-8"), prose)


if __name__ == "__main__":
    unittest.main()
