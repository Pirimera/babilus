"""Check agent discovery paths without starting a client or executing its instructions."""

import hashlib
import json
import re
import unittest
from pathlib import Path
from urllib.parse import urlsplit

import yaml

ROOT = Path(__file__).resolve().parents[2]
GUIDE = ROOT / "AGENTS.md"
SKILLS = ROOT / ".agents/skills"
COPILOT = ROOT / ".github/copilot-instructions.md"


def skill_metadata(path: Path) -> dict[str, object]:
    start, header, body = path.read_text(encoding="utf-8").split("---\n", 2)
    fields = yaml.safe_load(header)
    if start or not isinstance(fields, dict) or not body.strip():
        raise ValueError(f"Expected YAML frontmatter and a body in {path}")
    return fields


def local_links(path: Path) -> set[tuple[Path, str]]:
    links = re.findall(r"\]\(([^)\s]+)\)", path.read_text(encoding="utf-8"))
    return {
        ((path.parent / target.path).resolve(), target.fragment)
        for link in links
        if not (target := urlsplit(link)).scheme and target.path
    }


class AgentGuidanceTests(unittest.TestCase):
    def test_clients_share_one_guide(self) -> None:
        for name in ("CLAUDE.md", "GEMINI.md"):
            with self.subTest(client=name):
                directive = (ROOT / name).read_text(encoding="utf-8").strip()
                self.assertIn(directive, ("@AGENTS.md", "@./AGENTS.md"))
        self.assertIn(GUIDE, {path for path, _ in local_links(COPILOT)})

    def test_skills_are_discoverable_by_name_and_link(self) -> None:
        skills = set(SKILLS.glob("*/SKILL.md"))
        self.assertTrue(skills)
        self.assertEqual(
            skills, {p for p, _ in local_links(GUIDE) if p.name == "SKILL.md"}
        )
        for path in skills:
            with self.subTest(skill=path.parent.name):
                fields = skill_metadata(path)
                name = path.parent.name
                self.assertEqual(fields["name"], name)
                self.assertRegex(name, r"^[a-z0-9]+(-[a-z0-9]+)*$")
                self.assertLessEqual(len(name), 64)
                description = fields["description"]
                self.assertIsInstance(description, str)
                self.assertTrue(0 < len(str(description).strip()) <= 1024)

    def test_shared_skills_match_the_lock(self) -> None:
        lock = json.loads((SKILLS.parent / "skills-lock.json").read_text("utf-8"))
        self.assertTrue(lock["skills"])
        for name, expected in lock["skills"].items():
            with self.subTest(skill=name):
                folder = SKILLS / name
                # The lock hashes LF content, whatever line endings Git checked out.
                actual = {
                    path.relative_to(folder).as_posix(): hashlib.sha256(
                        path.read_bytes().replace(b"\r\n", b"\n")
                    ).hexdigest()
                    for path in folder.rglob("*")
                    if path.is_file()
                }
                self.assertEqual(actual, expected, "Change it in Pirimera/agent-skills")

    def test_guidance_links_stay_in_the_checkout_and_resolve(self) -> None:
        headings = re.findall(
            r"^#{1,3} (.+)$", GUIDE.read_text(encoding="utf-8"), re.MULTILINE
        )
        anchors = {title.lower().replace(" ", "-") for title in headings}
        for path in (
            GUIDE,
            COPILOT,
            ROOT / "docs/development/agent-guidance.md",
            *SKILLS.glob("*/SKILL.md"),
        ):
            for target, fragment in local_links(path):
                with self.subTest(source=path, target=target, fragment=fragment):
                    self.assertTrue(target.is_relative_to(ROOT))
                    self.assertTrue(target.exists())
                    if target == GUIDE and fragment:
                        self.assertIn(fragment, anchors)
