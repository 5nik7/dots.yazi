# Contributing

Start with [AGENTS.md](AGENTS.md), [architecture](docs/architecture.md) and
[testing](docs/testing.md). Keep changes focused and preserve compatibility with
existing setup tables. Explain the observable behavior and how it was verified.

Keep UI rendering free of subprocesses and file reads. New settings belong in
README examples and the appropriate component; shared theme data belongs to the
Dots publisher, not a second palette parser embedded in individual components.

If a change also updates the main Dots checkout, inspect both Git states and
validate its candidate configuration through the isolated native runner.

## Publish and upgrade

After validating a plugin change, give the test result and offer to run the release.

> Would you like me to commit these plugin changes, push them to `5nik7/dots.yazi`,
> and run `ya pkg upgrade 5nik7/dots` for your Yazi installation?

Use the user's answer for this release. If they already requested publication
and upgrade, proceed directly. An explicit local-only choice completes the work
locally. Publishing changes from the separate Dots checkout has its own scope.

1. Before publishing, compare the installed package files with the standalone
   revision recorded in `package.toml`. This can reveal older edits already
   committed in Dots. If they differ, identify the changes and ask whether
   to include them in the release. In the standalone checkout, review the diff
   and index, stage the feature's files explicitly and commit them. Verify the
   push URL and release branch.
   For `origin` pointing to `5nik7/dots.yazi` and its `main` release branch, run
   `git -c push.followTags=false push --recurse-submodules=no origin HEAD:refs/heads/main`.
   Compare `git rev-parse HEAD` with `git ls-remote origin refs/heads/main`.
2. Check which Yazi configuration is active and read its `package.toml` entry
   for `5nik7/dots`. Run `ya pkg upgrade 5nik7/dots` against that configuration.
   If Yazi reports local package edits, preserve them and ask how to proceed
   before using `--discard`.
3. Check that the recorded package revision matches the published commit. In
   the Dots checkout, run `python3 -B tools/check_yazi_bundle.py --source /path/to/dots.yazi`
   with the standalone checkout path. Report the revision and verification
   result. A new Yazi process loads the updated Lua code.
