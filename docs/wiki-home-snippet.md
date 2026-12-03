# Wiki Home Snippet

Use this block in the GitHub Wiki home page.

```md
## AGENTS.md Playbook for Parallel Delivery

This project documents a practical `AGENTS.md` contract for teams running AI agents in parallel.

- Start here: [README](https://github.com/dmoliveira/agents.md)
- Operating contract: [AGENTS.md](https://github.com/dmoliveira/agents.md/blob/main/AGENTS.md)
- Docs hub: [docs/index.md](https://github.com/dmoliveira/agents.md/blob/main/docs/index.md)
- Tooling quick reference: [docs/tooling-quick-ref.md](https://github.com/dmoliveira/agents.md/blob/main/docs/tooling-quick-ref.md)
- Advanced orchestration: [docs/orchestration-advanced.md](https://github.com/dmoliveira/agents.md/blob/main/docs/orchestration-advanced.md)
- Support this work: [docs/support-the-project.md](https://github.com/dmoliveira/agents.md/blob/main/docs/support-the-project.md)

Key behavior:
- Use dedicated worktrees for implementation/delivery; read-only reviews need none.
- Track implementation and handoffs with Codememory (`oc`).
- Check remote state before coding and again before merge.
- Keep commits small and focused.
- Use concise output and show relevant ready `oc` tasks at delivery closeout or handoff.
- Emit `<CONTINUE-LOOP>` only when the runtime needs a new turn or the cycle is intentionally paused; otherwise continue while the next safe action is clear.
```

## Bootstrap note

If cloning the wiki repository fails with `Repository not found`:

1. Confirm wiki is enabled in repository settings (`has_wiki=true`).
2. Create the first wiki page manually in GitHub UI (for example, `Home`).
3. Retry clone/push with `https://github.com/<owner>/<repo>.wiki.git`.

Some repositories do not provision the wiki git remote until the first page exists.
