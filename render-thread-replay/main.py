"""Render Workflow service exposing the thread replay as one task."""
import json
import os

from render import Retry, TaskContext, Workflows

from continue_thread import continue_thread
from lifecycle import Toolbox, calibrate
from live_rerun import run_live
from replay import SNAPSHOT, now, run_replay
from sandbox_flush import SandboxRunner

app = Workflows()


@app.task(plan="starter", timeout_seconds=300, retry=Retry(max_retries=0, wait_duration_ms=1000))
def replay_thread(ctx: TaskContext, snapshot: str = SNAPSHOT) -> dict:
    result = run_replay(snapshot)
    result["executor"] = "workflow"
    result["render_run_id"] = ctx.metadata.task_run_id
    print("THREAD_REPLAY_RECORD " + json.dumps(result, sort_keys=True), flush=True)
    if result["verdict"] != "pass":
        raise RuntimeError("thread replay failed: " + json.dumps(result["checks"], sort_keys=True))
    return result


@app.task(plan="starter", timeout_seconds=1800, retry=Retry(max_retries=0, wait_duration_ms=1000))
def rerun_thread_live(ctx: TaskContext, snapshot: str = SNAPSHOT) -> dict:
    """On-demand only: calls a live model. Nothing schedules this task."""
    result = run_live(snapshot)
    result["render_run_id"] = ctx.metadata.task_run_id
    summary = {k: v for k, v in result.items() if k not in ("turns", "generated_transform")}
    print("THREAD_LIVE_RERUN_RECORD " + json.dumps(summary, sort_keys=True), flush=True)
    return result


# A warmed, runner-bound thread + the controller thread we send "as".
WARM_THREAD   = os.environ.get("WARM_THREAD")
CONTROLLER    = os.environ.get("CONTROLLER_THREAD")
CONTINUE_PROMPT = os.environ.get("CONTINUE_PROMPT", "Continue the task. Checkpoint progress, then stop.")

@app.task(plan="starter", timeout_seconds=300, retry=Retry(max_retries=0, wait_duration_ms=1000))
def continue_warmed_thread(ctx: TaskContext,
                           thread_id: str = "", prompt: str = "", controller_id: str = "") -> dict:
    result = continue_thread(thread_id or WARM_THREAD, prompt or CONTINUE_PROMPT,
                             controller_id or CONTROLLER)
    result["render_run_id"] = ctx.metadata.task_run_id
    print("THREAD_CONTINUE_RECORD " + json.dumps(result, sort_keys=True), flush=True)
    if result["verdict"] != "pass":
        raise RuntimeError("continue failed: " + json.dumps(result, sort_keys=True))
    return result


LIFECYCLE_PAUSE_SECONDS = int(os.environ.get("LIFECYCLE_PAUSE_SECONDS", "0"))


@app.task(plan="starter", timeout_seconds=1200, retry=Retry(max_retries=0, wait_duration_ms=1000))
def calibrate_toolbox_lifecycle(ctx: TaskContext, pause_seconds: int = 0, workspace: str = "") -> dict:
    pause = pause_seconds or LIFECYCLE_PAUSE_SECONDS
    ws = workspace or os.environ.get("LIFECYCLE_WORKSPACE", "")
    record = {"render_run_id": ctx.metadata.task_run_id, "started_at": now(), "verdict": "fail"}
    try:
        calibrate(Toolbox(os.environ["TOOLBOX_TOKEN"]).call, record,
                  pause_seconds=pause, workspace=ws or None)
        record["verdict"] = "pass"
        return record
    except Exception as error:
        record["error_type"] = type(error).__name__
        raise RuntimeError("Toolbox lifecycle calibration failed; check the run record") from None
    finally:
        record["finished_at"] = now()
        print("TOOLBOX_LIFECYCLE_RECORD " + json.dumps(record, sort_keys=True), flush=True)


RUNNER_OWNER    = os.environ.get("RENDER_WORKSPACE_ID", "tea-d59gptruibrs73ba53og")
RUNNER_SNAPSHOT = os.environ.get("RUNNER_SNAPSHOT", "snp-dc7kja579bcg00eigm90")
RUNNER_NAME     = os.environ.get("RUNNER_NAME", "render-sandbox-runner")


@app.task(plan="starter", timeout_seconds=1800, retry=Retry(max_retries=0, wait_duration_ms=1000))
def double_flush(ctx: TaskContext, pause_seconds: int = 0, workspace: str = "delta-runner") -> dict:
    """Flush two offline runners at once: bring the render-sandbox runner up
    from its authed snapshot (so the fork drains and steers its child), then
    flush toolbox-host (so the child drains), holding the sandbox up through
    the whole chain so the fork can also relay the child's answer back."""
    api_key = os.environ["RENDER_API_KEY"]  # fail-fast before anything boots
    from render import Render

    pause = pause_seconds or LIFECYCLE_PAUSE_SECONDS or 300
    record = {"render_run_id": ctx.metadata.task_run_id, "started_at": now(), "verdict": "fail"}
    try:
        render = Render(token=api_key)
        with SandboxRunner(render, record, owner=RUNNER_OWNER,
                           snapshot=RUNNER_SNAPSHOT, name=RUNNER_NAME):
            # The render-sandbox runner is now online: the fork's queued turn
            # drains and steers its toolbox-host child. calibrate then brings
            # toolbox-host up and dwells long enough for the child to drain and
            # the fork to relay back, all while the sandbox is still up.
            calibrate(Toolbox(os.environ["TOOLBOX_TOKEN"]).call, record,
                      pause_seconds=pause, workspace=workspace or None)
        record["verdict"] = "pass"
        return record
    except Exception as error:
        record["error_type"] = type(error).__name__
        raise RuntimeError("Double flush failed; check the run record") from None
    finally:
        record["finished_at"] = now()
        print("TOOLBOX_DOUBLE_FLUSH_RECORD " + json.dumps(record, sort_keys=True), flush=True)


if __name__ == "__main__":
    app.start()
