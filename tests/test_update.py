"""`glidepath update` and the checks doctor makes of the clone and SwiftBar (glidepath/update.py)."""

import os
import subprocess
import unittest
from unittest import mock

from glidepath import legacy, update

from .helpers import TempHome

ID = ["-c", "user.email=t@example.com", "-c", "user.name=t", "-c", "commit.gpgsign=false"]


def git(cwd, *args):
    return subprocess.run(["git"] + ID + list(args), cwd=cwd, capture_output=True, text=True, check=True).stdout


def has_git():
    try:
        subprocess.run(["git", "--version"], capture_output=True, check=True)
        return True
    except (OSError, subprocess.CalledProcessError):
        return False


@unittest.skipUnless(has_git(), "no git")
class Update(TempHome):
    def setUp(self):
        super().setUp()
        self.env = mock.patch.dict(os.environ, {"GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"})
        self.env.start()
        d = self.dir
        self.origin, self.work, self.clone = (os.path.join(d, n) for n in ("origin.git", "work", "clone"))
        git(d, "init", "-q", "--bare", "-b", "main", self.origin)
        git(d, "init", "-q", "-b", "main", self.work)
        self.commit("a.txt", "1")
        git(self.work, "remote", "add", "origin", self.origin)
        git(self.work, "push", "-q", "origin", "main")
        git(d, "clone", "-q", self.origin, self.clone)
        self.commit("a.txt", "2")
        git(self.work, "push", "-q", "origin", "main")
        git(self.clone, "fetch", "-q", "origin")  # the clone knows it is behind
        self.lines, self.installs = [], []

    def tearDown(self):
        self.env.stop()
        super().tearDown()

    def commit(self, name, text):
        with open(os.path.join(self.work, name), "w") as f:
            f.write(text)
        git(self.work, "add", name)
        git(self.work, "commit", "-q", "-m", text)

    def head(self, repo):
        return git(repo, "rev-parse", "HEAD").strip()

    def run_update(self, folders=()):
        return update.update(self.clone, self.lines.append, lambda root: self.installs.append(root) or 0, list(folders))

    def test_doctor_says_when_the_clone_is_behind_or_off_main(self):
        found = []
        with mock.patch.object(update, "old_plugins", return_value=[]), \
                mock.patch.object(update, "swiftbar_running", return_value=None):
            update.doctor(lambda *a: found.append(a), self.clone)
            self.assertEqual(found[0][:2], ("warn", "1 commits behind origin/main"))
            git(self.clone, "checkout", "-q", "-b", "elsewhere")
            found.clear()
            update.doctor(lambda *a: found.append(a), self.clone)
            self.assertEqual(found[0][:2], ("warn", "the clone is on elsewhere, not main"))
            found.clear()
            update.doctor(lambda *a: found.append(a), self.dir)  # no clone (the plugin's copy): nothing to say
            self.assertEqual(found, [])

    def test_brings_the_clone_to_main_and_reinstalls(self):
        self.assertEqual(self.run_update(), 0)
        self.assertEqual(self.head(self.clone), self.head(self.work))
        self.assertEqual(self.installs, [self.clone])
        self.assertTrue(self.lines[0].startswith("Updated "), self.lines)
        self.installs.clear()
        self.assertEqual(self.run_update(), 0)  # again: nothing new, install all the same
        self.assertIn("Already up to date", self.lines)
        self.assertEqual(self.installs, [self.clone])

    def test_from_another_branch_moves_to_main_and_keeps_it(self):
        git(self.clone, "checkout", "-q", "-b", "elsewhere")
        self.assertEqual(self.run_update(), 0)
        self.assertEqual(git(self.clone, "rev-parse", "--abbrev-ref", "HEAD").strip(), "main")
        self.assertEqual(self.head(self.clone), self.head(self.work))
        self.assertIn("elsewhere", git(self.clone, "branch"))

    def test_changes_of_the_users_stop_it(self):
        with open(os.path.join(self.clone, "a.txt"), "w") as f:
            f.write("mine")
        before = self.head(self.clone)
        self.assertEqual(self.run_update(), 1)
        self.assertEqual(self.head(self.clone), before)
        self.assertEqual(self.installs, [])
        with open(os.path.join(self.clone, "a.txt")) as f:
            self.assertEqual(f.read(), "mine")

    def test_the_plugins_copy_is_no_clone(self):
        self.assertEqual(update.update(self.dir, self.lines.append, lambda root: 0, []), 1)
        self.assertIn("plugin update", self.lines[0])

    def test_old_plugins_go_and_others_stay(self):
        folder = os.path.join(self.dir, "plugins")
        os.makedirs(folder)
        pacer, ctempo = legacy.OLD
        with open(os.path.join(folder, ctempo.menubar), "w") as f:
            f.write("#!/bin/sh\n%s\n" % ctempo.mark)
        with open(os.path.join(folder, pacer.menubar), "w") as f:
            f.write("#!/bin/sh\necho another tool's\n")
        self.assertEqual(update.old_plugins([folder]), [os.path.join(folder, ctempo.menubar)])
        self.assertEqual(self.run_update([folder]), 0)
        self.assertEqual(sorted(os.listdir(folder)), [pacer.menubar])


if __name__ == "__main__":
    unittest.main()
