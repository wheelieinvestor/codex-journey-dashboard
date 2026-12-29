import importlib.util
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("scan_local", Path(__file__).parents[1] / "tools/scan_local.py")
scan_local = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(scan_local)


class GitDiscoveryTests(unittest.TestCase):
    def test_lexical_order_nested_roots_marker_files_and_links(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for rel in ("z", "b", "!before", "b/nested", ".hidden", "."):
                (root / rel / ".git").mkdir(parents=True)
            (root / "a").mkdir()
            (root / "a/.git").touch()
            (root / "loop").symlink_to(root, target_is_directory=True)
            expected = [marker.parent for marker in sorted(root.glob("**/.git"))]
            (root / ".git/objects/private/.git").mkdir(parents=True)
            self.assertEqual(list(scan_local.git_roots(root)), expected)

    def test_only_first_sixty_markers_are_visited_even_when_log_fails(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for i in range(61):
                (root / f"repo-{i:02d}/.git").mkdir(parents=True)
            real_scandir = os.scandir
            visited = []

            def observe(path):
                visited.append(Path(path))
                return real_scandir(path)

            with patch.object(os, "scandir", observe), patch.object(
                subprocess, "run", side_effect=subprocess.TimeoutExpired("git", 3)
            ) as log:
                self.assertEqual(scan_local.git_evidence(root), [])
            self.assertEqual(log.call_count, 60)
            self.assertEqual(visited, [root] + [root / f"repo-{i:02d}" for i in range(60)])

    def test_unreadable_subtree_does_not_hide_later_repositories(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "a").mkdir()
            (root / "b/.git").mkdir(parents=True)
            real_scandir = os.scandir

            def restricted(path):
                if path == root / "a":
                    raise PermissionError
                return real_scandir(path)

            with patch.object(os, "scandir", restricted):
                self.assertEqual(list(scan_local.git_roots(root)), [root / "b"])
