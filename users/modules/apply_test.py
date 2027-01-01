import os
from pathlib import Path
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


SOURCE, LINUX_ALIAS, DARWIN_ALIAS = sys.argv[1:4]
del sys.argv[1:4]


class ApplyTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "home with spaces"
        self.home.mkdir()
        self.upstream = self.root / "upstream"
        self.repo = self.home / "nix-config"
        self.log = self.root / "switch"
        self.env = {
            **os.environ,
            "HOME": str(self.home),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_AUTHOR_NAME": "Apply Test",
            "GIT_COMMITTER_NAME": "Apply Test",
            "GIT_AUTHOR_EMAIL": "apply@example.invalid",
            "GIT_COMMITTER_EMAIL": "apply@example.invalid",
        }
        self.git(self.root, "init", "--quiet", "-b", "main", str(self.upstream))
        self.git(self.upstream, "commit", "--quiet", "--allow-empty", "-m", "initial")
        self.git(self.home, "clone", "--quiet", str(self.upstream), str(self.repo))
        self.git(self.upstream, "commit", "--quiet", "--allow-empty", "-m", "latest")

    def git(self, where, *args):
        return subprocess.run(
            ["git", "-C", str(where), *args], env=self.env, check=True,
            capture_output=True, text=True,
        ).stdout.strip()

    def apply(self, alias=LINUX_ALIAS, args=("--show-trace",)):
        # The same alias and helper as the generated shell; never run a real switch.
        return subprocess.run(
            ["zsh", "-f", "-c", r'''
source "$1"
alias apply="$2"
hostname() { print ferrix }
scutil() { [[ "$*" == '--get LocalHostName' ]] || return 2; print exegol }
switch_log="$3"
sudo() {
  print -r -l -- "$(command git -C "$HOME/nix-config" rev-parse HEAD)" "$PWD" "$@" > "$switch_log"
}
eval "$4"
''', "apply-test", SOURCE, alias, str(self.log), shlex.join(("apply", *args))],
            cwd=self.root, env=self.env, capture_output=True, text=True, timeout=15,
        )

    def assert_switch(self, alias, command, host, args=()):
        result = self.apply(alias, args=args)
        self.assertEqual(result.returncode, 0, result.stderr)
        revision = self.git(self.upstream, "rev-parse", "HEAD")
        self.assertEqual(self.log.read_text().splitlines(), [
            revision, str(self.repo.resolve()), command, "switch", "--flake",
            f"git+file:.?ref=refs/heads/main&rev={revision}#{host}", *args,
        ])

    def test_nixos_pulls_before_switch(self):
        self.assert_switch(LINUX_ALIAS, "nixos-rebuild", "ferrix")

    def test_darwin_pulls_before_switch(self):
        self.assert_switch(DARWIN_ALIAS, "darwin-rebuild", "exegol", args=("--show-trace",))

    def assert_refuses(self, *, before_pull=False, args=("--show-trace",)):
        before = self.git(self.repo, "rev-parse", "HEAD")
        remote_before = self.git(self.repo, "rev-parse", "refs/remotes/origin/main")
        self.assertNotEqual(self.apply(args=args).returncode, 0)
        self.assertFalse(self.log.exists())
        self.assertEqual(self.git(self.repo, "rev-parse", "HEAD"), before)
        if before_pull:
            self.assertEqual(self.git(self.repo, "rev-parse", "refs/remotes/origin/main"), remote_before)

    def test_dirty_checkout_does_not_pull_or_switch(self):
        self.git(self.repo, "config", "status.showUntrackedFiles", "no")
        (self.repo / "draft.nix").write_text("keep me\n")
        self.assert_refuses(before_pull=True)
        self.assertEqual((self.repo / "draft.nix").read_text(), "keep me\n")

    def test_diverged_checkout_does_not_switch(self):
        self.git(self.repo, "commit", "--quiet", "--allow-empty", "-m", "local")
        self.assert_refuses()

    def test_ahead_checkout_does_not_switch(self):
        self.git(self.repo, "pull", "--quiet", "--ff-only")
        self.git(self.repo, "commit", "--quiet", "--allow-empty", "-m", "unpublished")
        self.assert_refuses()

    def test_non_main_checkout_does_not_pull_or_switch(self):
        self.git(self.repo, "switch", "--quiet", "-c", "draft")
        self.assert_refuses(before_pull=True)

    def test_flake_override_does_not_pull_or_switch(self):
        self.assert_refuses(before_pull=True, args=("--flake", "path:/other#other"))

    def test_failed_pull_does_not_switch(self):
        self.git(self.repo, "remote", "set-url", "origin", str(self.root / "offline"))
        self.assert_refuses()


if __name__ == "__main__":
    unittest.main()
