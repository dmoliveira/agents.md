# Run a check on a paired machine

Use a second machine when a long, independent test, render or data conversion
can overlap local work. Pick a trusted account with the right tools. Start
with one job on a 16 GiB machine. Keep quick checks, Git operations and jobs
that need secrets or a large local cache here.

## Connect once

The controller needs Git, Python 3.10+ and OpenSSH. The peer needs SSH
login, Python 3.9+ and the command's dependencies. Both hosts must be POSIX.
There is no worker installation. In this checkout, optionally put the
command on your PATH:

```sh
mkdir -p ~/.local/bin
ln -s "$PWD/scripts/paired_run.py" ~/.local/bin/paired-run
```

Alternatively, use `python3 /path/to/agents_md/scripts/paired_run.py`.
On a Mac, enable **Remote Login** for the intended account. Pair both
devices on Tailscale and check the SSH host key independently on first
login. A Tailscale ping checks the route; SSH authenticates the account.
Replace `dev@mini` with your verified login or SSH config alias.

```sh
paired-run --host dev@mini --probe python3 git
```

For a password login, open a short-lived connection yourself in a local
terminal, then add `--reuse` to the runner's SSH commands:

```sh
ssh -a -x -M -S ~/.ssh/paired-%C -o StrictHostKeyChecking=yes -o ControlPersist=30m dev@mini 'echo Connected'
paired-run --host dev@mini --reuse --probe python3 git
```

Keep the same username and hostname. Close it early with
`ssh -S ~/.ssh/paired-%C -O exit dev@mini`. SSH runs non-interactively
with strict host-key checks and forwarding disabled. `PAIRED_HOST` can
supply the destination instead of `--host`. Choose it explicitly; don't
discover peers by trying logins. A failed job never reruns automatically.

## Try a small job

From the Git root of this checkout, preview two files, rehearse locally,
then run the same 32-test suite on the peer. For other projects, substitute
their exact input paths and command.

```sh
paired-run --plan scripts/evaluate_efficiency.py tests/test_efficiency_eval.py
paired-run --local scripts/evaluate_efficiency.py tests/test_efficiency_eval.py -- python3 -B -m unittest discover -s tests -p test_efficiency_eval.py
paired-run --host dev@mini --expect SHA256_FROM_PLAN scripts/evaluate_efficiency.py tests/test_efficiency_eval.py -- python3 -B -m unittest discover -s tests -p test_efficiency_eval.py
```

- `--probe` sends no project files. It shows OS, architecture, Python,
  CPUs, one-minute load, total memory, free disk and requested executable
  paths. A missing tool returns 1. Check versions when results depend on
  them. Total memory is not a free-memory estimate.
- `--plan` stays offline. Review the paths **and their contents** before
  sending. The ZIP contains current working bytes of tracked files under
  literal paths, including unstaged edits. New untracked files, Git history
  and local environment variables aren't packed. Missing tracked files,
  links, submodules, unresolved merges, common credential names and bundles
  above 4,096 files or 128 MiB uncompressed stop the run. Filename checks
  can't detect secrets in ordinary source files.
- `--expect` pins the reviewed archive digest. A mismatch stops before SSH.
  Use the same controller for preview and execution. Keep inputs idle while
  packing. The receipt identifies those files, not an entire checkout.
- Arguments after `--` are literal argv, with closed stdin. Use trusted
  code only: a fresh working directory and temporary home isolate files,
  **not** the account's permissions or network access. The worker adds
  common Homebrew and user bin paths; it doesn't copy caches or credentials.
- Run one foreground command. Its stdout and stderr stream back. Use
  stdout for a report or artifact and redirect it to a fresh local file;
  verify the exit status before consuming it. Other workspace files are
  temporary. Timing and the receipt go to stderr. `--seconds N` sets a
  worker deadline (default 600, maximum 86400). Timeout returns 124;
  SSH normally reports transport errors as 255. A dropped connection can
  leave execution uncertain; check the peer before retrying.

## Decide whether it helps

Compare a direct local run to the same command through SSH, including
packing and transfer. Verify counts and output first. For two independent
jobs, compare doing both locally with the time until **both** jobs finish
when split. A slower peer can still free local CPU or memory. Use the
host's background shell for the SSH job, work locally and check its final
status. Keep the project checkout, integration and task records local.
