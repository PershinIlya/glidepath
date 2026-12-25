"""`glidepath update`, and what `doctor` checks so that an install that went
stale says so: the clone off the main branch or behind it (a restored
backup, a checkout made for something else), SwiftBar's folder holding the
plugin of an earlier name, SwiftBar not running.

update brings the clone to origin's main (fast-forward only, never over
changes of the user's), runs `install --apply` from the new code, and
removes SwiftBar plugins of glidepath's earlier names. It is the one command
of glidepath's that goes to the network, and only through git, when asked.
"""

import os
import subprocess
import sys

from . import config, install, legacy

BRANCH = "main"
GIT_TIMEOUT_S = 120


def git(root, *args):
    """(exit code, stdout, stderr) of git in the clone `root`."""
    try:
        return install._run(["git", "-C", root] + list(args), GIT_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, "", str(e)


def is_clone(root):
    return os.path.exists(os.path.join(root, ".git"))


def checkout(root):
    """{"branch", "behind"} of the clone, from the refs git has (no fetch), or None
    when `root` is no git clone (Claude Code's copy of the plugin)."""
    if not is_clone(root):
        return None
    rc, branch, _ = git(root, "rev-parse", "--abbrev-ref", "HEAD")
    if rc != 0:
        return None
    rc, behind, _ = git(root, "rev-list", "--count", "HEAD..origin/" + BRANCH)
    return {"branch": branch.strip(), "behind": int(behind) if rc == 0 and behind.strip().isdigit() else None}


def swiftbar_folders():
    """The folders SwiftBar plugins of glidepath may be in: SwiftBar's own, and
    the one install's state names."""
    from . import menubar

    out = []
    for path in (menubar.plugin_dir(), os.path.dirname(install.load_state().get("menubar") or "")):
        if path and os.path.isdir(path) and path not in out:
            out.append(path)
    return out


def old_plugins(folders=None):
    """Paths of SwiftBar plugins of glidepath's earlier names (pacer.1m.sh,
    ctempo.1m.sh) that carry its mark: they run an interpreter and a path of
    their time, and fail once those are gone."""
    found = []
    for folder in swiftbar_folders() if folders is None else folders:
        for old in legacy.OLD:
            path = os.path.join(folder, old.menubar)
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    if old.mark in f.read(4096):
                        found.append(path)
            except OSError:
                pass
    return found


def swiftbar_running():
    """On a Mac with glidepath's SwiftBar plugin installed: whether SwiftBar runs.
    None where that is not the question."""
    if sys.platform != "darwin" or not install.load_state().get("menubar"):
        return None
    try:
        return subprocess.run(["pgrep", "-x", "SwiftBar"], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return None


def doctor(add, root=None):
    """doctor's lines for the clone and SwiftBar; add(level, what, detail)."""
    root = root or install.repo_root()
    co = checkout(root)
    if co is not None:
        if co["branch"] != BRANCH:
            add("warn", "the clone is on %s, not %s" % (co["branch"], BRANCH),
                "glidepath runs what that branch holds; `glidepath update` moves it to %s" % BRANCH)
        elif co["behind"]:
            add("warn", "%d commits behind origin/%s" % (co["behind"], BRANCH),
                "as of git's last fetch; run `glidepath update`")
        else:
            add("ok", "clone on %s" % BRANCH, "up to date as of git's last fetch")
    for path in old_plugins():
        add("warn", "an old SwiftBar plugin: %s" % path, "it fails with its old paths; `glidepath update` removes it")
    running = swiftbar_running()
    if running is False:
        add("warn", "SwiftBar is not running",
            "open -a SwiftBar, and add it in System Settings > General > Login Items so it starts with the Mac")


def remove_old_plugins(out=print, folders=None):
    removed = 0
    for path in old_plugins(folders):
        try:
            os.remove(path)
            out("Removed %s (glidepath's plugin under an earlier name)" % path)
            removed += 1
        except OSError as e:
            out("Could not remove %s: %s" % (path, e))
    return removed


def run_install(root):
    """`install --apply` from the clone's new code, in a process of its own, its
    output passed through."""
    entry = os.path.join(root, "bin", "glidepath")
    return subprocess.call([sys.executable, "-I", "-S", entry, "install", "--apply"])


def update(root=None, out=print, installer=run_install, folders=None):
    """Returns the exit code."""
    root = root or install.repo_root()
    if not is_clone(root):
        out("%s is no git clone: it is the plugin's copy, which Claude Code updates "
            "(/plugin, or `claude plugin update glidepath@glidepath`)." % root)
        return 1
    rc, status, se = git(root, "status", "--porcelain", "--untracked-files=no")
    if rc != 0:
        out("git status failed: %s" % (se.strip() or status.strip()))
        return 1
    if status.strip():
        out("The clone has changes of its own, so it is left as it is:\n" + status.rstrip() +
            "\nCommit or stash them (git -C %s stash), then run glidepath update again." % root)
        return 1
    rc, so, se = git(root, "fetch", "origin")
    if rc != 0:
        out("git fetch failed: %s" % (se.strip() or so.strip()))
        return 1
    _, before, _ = git(root, "rev-parse", "--short", "HEAD")
    co = checkout(root) or {}
    if co.get("branch") != BRANCH:
        rc, _, _ = git(root, "rev-parse", "--verify", "--quiet", "refs/heads/" + BRANCH)
        args = ["checkout", BRANCH] if rc == 0 else ["checkout", "-b", BRANCH, "origin/" + BRANCH]
        rc, so, se = git(root, *args)
        if rc != 0:
            out("Could not switch to %s: %s" % (BRANCH, (se.strip() or so.strip())))
            return 1
        out("Switched from %s to %s (the branch you were on is kept)" % (co.get("branch"), BRANCH))
    rc, so, se = git(root, "merge", "--ff-only", "origin/" + BRANCH)
    if rc != 0:
        out("Could not fast-forward %s to origin/%s: %s" % (BRANCH, BRANCH, (se.strip() or so.strip())))
        return 1
    _, after, _ = git(root, "rev-parse", "--short", "HEAD")
    out("Updated %s -> %s" % (before.strip(), after.strip()) if before != after else "Already up to date")
    remove_old_plugins(out, folders)
    rc = installer(root)
    if rc == 0:
        out("Done. Restart SwiftBar (killall SwiftBar; open -a SwiftBar) and Claude Desktop to load the new version.")
    return rc


def main(args):
    config.home()  # a HomeError is the CLI's to report
    return update()
