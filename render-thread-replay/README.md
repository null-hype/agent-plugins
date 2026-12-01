# render-thread-replay

Render Workflow tasks: `replay_thread` (offline), `rerun_thread_live` (OpenRouter,
metered) and `continue_warmed_thread` (live turn through the `delta` CLI).

## continue_warmed_thread

Fires `delta thread send <thread> --from <controller>`. The turn runs on the
personal runner the thread is bound to, with the model the thread or its
subagents are pinned to, so subscriber models work and nothing is metered here.

Build command: `bash build.sh` (installs deps and the `delta` CLI into `bin/`).

Required env vars / secrets on the workflow service:

- `DELTA_CREDENTIALS`: JSON `{"user_id","access_token"}`, fed to
  `delta auth login --with-credentials` on stdin (no browser).
- `WARM_THREAD` and `CONTROLLER_THREAD`: the thread to continue and the
  thread the message is sent from. Both can be overridden per run as task
  arguments (`thread_id`, `controller_id`, `prompt`). `CONTINUE_PROMPT` is optional.

The warmed thread must already be bound app-side to an online personal runner
and to a subscriber model. The task fails if the send receipt's wake status is
not `answering`.

Calibration, then schedule:

1. Manually `run_task("thread-replay-workflow/continue_warmed_thread", [])`
   (or with args) and check the `THREAD_CONTINUE_RECORD` log line passes.
2. Repeat until the run is reliable on the runner.
3. Set `REPLAY_TASK=thread-replay-workflow/continue_warmed_thread` on the cron
   service. Unset, the cron keeps dispatching `replay_thread`.
