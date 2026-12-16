# Visible CLI jobs

Start a long check once, do independent work, then verify its exit and result.
For example, review docs while tests run; keep their inputs fixed. Prefer a
background shell with completion notification (OpenCode V2: `background: true`)
or the [PID and log runner](execution-contract.md#timeout-and-async-behavior).
If nothing can overlap, run directly. No polling or extra agent.

Use tmux when someone needs a live view or terminal state must survive a
disconnect. If unavailable, use the background path unless visibility is
required. For requested AI workers use [OpenCode panes](opencode-panes.md).

## One visible check

Use a fresh `ai-oc-<task>-<run>` session and `cli-<role>` pane label.
From the project root, substitute the project's bounded, non-interactive
command for `timeout 10m make test` (GNU timeout). Pass literal arguments:

```bash
group=ai-oc-checks-$(python3 -c 'import secrets; print(secrets.token_hex(4))')
tmux new-session -d -s "$group" -n cli-tests -c "$PWD" \
  -P -F '#{session_name} #{pane_id} #{pane_pid}' timeout 10m make test \; \
  set-option -pt "=$group:" @oc_task cli-tests \; \
  set-option -pt "=$group:" remain-on-exit on \; \
  set-hook -pt "=$group:" pane-died "wait-for -S $group"
```

Save the printed group, `%pane` and PID. Give the user
`tmux attach -t "=$group"` with the actual name. Leave focus to them.
For an existing, verified `oc` task in this project, the parent can tag the pane with
`tmux set-option -pt "$pane" @oc_task_id "$task"` and, if needed for
recovery, `oc event noted "$group/$pane cli-tests" --target "$task"`.
Recover recent notes with `oc resume --scope "$scope" --task "$task" --limit 5`.
Otherwise keep the mapping in chat. No task per command.

Continue working. Restore the recorded values across shell calls. When
blocked on this check, use **one** bounded `timeout 60s tmux wait-for "$group"`
(the hook signals on exit). Inspect once, including after a wait timeout:

```bash
tmux list-panes -s -t "=$group:" -F '#{session_name} #{pane_id} #{@oc_task} pid=#{pane_pid} dead=#{pane_dead} exit=#{pane_dead_status} signal=#{pane_dead_signal}'
```

Match the exact group, pane, label and live PID before interacting. A prefix
is for discovery only. Use the program's documented status, reload or stop
command against the verified instance. Never type into a shell or approval
prompt. For a blocker, inspect only a short, non-sensitive tail
(`tmux capture-pane -pt "$pane" | tail -n 8 | cut -c1-160`) or hand input
to the user. Missing or changed target? Stop and reconcile.

`dead=0` means running. Require `dead=1`, `exit=0`, no signal and the
expected result for success. After handoff close only your verified finished
pane with `tmux kill-pane -t "$pane"` unless asked to leave it open.
