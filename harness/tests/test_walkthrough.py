"""WALKTHROUGH.md quotes code and links to the line it starts on. Keep both true.

A tour that shows code the repository no longer has, or sends a reader to the
wrong line, is worse than no tour, and nothing else would notice: the links
resolve and the Markdown renders either way. So every excerpt is checked
against its file, at the line its link names.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
while ROOT != ROOT.parent and not (ROOT / "WALKTHROUGH.md").exists():
    ROOT = ROOT.parent

#: A stop: a link line naming a file and a line, then the excerpt in a fence.
STOP = re.compile(
    r"^\[`(?P<path>[^`]+)`, line (?P<line>\d+)\]\((?P=path)#L(?P=line)\)\n\n"
    r"(?P<fence>`{3,})[\w-]*\n(?P<body>.*?)\n(?P=fence)$",
    re.M | re.S,
)


class Walkthrough(unittest.TestCase):
    def setUp(self) -> None:
        self.text = (ROOT / "WALKTHROUGH.md").read_text(encoding="utf-8")
        self.stops = list(STOP.finditer(self.text))

    def test_it_has_stops(self) -> None:
        self.assertGreaterEqual(len(self.stops), 8, "the walkthrough lost its excerpts")
        links = len(re.findall(r"^\[`[^`]+`, line ", self.text, re.M))
        self.assertEqual(links, len(self.stops), "a line link with no excerpt under it")

    def test_every_excerpt_is_in_its_file_at_its_line(self) -> None:
        wrong = []
        for stop in self.stops:
            path = ROOT / stop["path"]
            if not path.exists():
                wrong.append(f"{stop['path']}: no such file")
                continue
            lines = path.read_text(encoding="utf-8").splitlines()
            want = stop["body"].splitlines()
            start = int(stop["line"])
            if lines[start - 1:start - 1 + len(want)] != want:
                found = [i + 1 for i in range(len(lines)) if lines[i:i + len(want)] == want]
                where = f"now at line {found[0]}" if found else "no longer in the file"
                wrong.append(f"{stop['path']}#L{start}: {want[0].strip()!r} is {where}")
        self.assertFalse(wrong, "update WALKTHROUGH.md:\n  " + "\n  ".join(wrong))


if __name__ == "__main__":
    unittest.main()
