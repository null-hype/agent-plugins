"""Render Workflow service exposing the thread replay as one task."""
import asyncio
import json
import os
import time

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


DEFAULT_FLUSH_SPECS = [
    {"kind": "sandbox", "snapshot": RUNNER_SNAPSHOT, "name": RUNNER_NAME,
     "owner": RUNNER_OWNER, "dwell": 300},
    {"kind": "toolbox", "workspace": "delta-runner", "dwell": 300},
]


@app.task(plan="starter", timeout_seconds=1500, retry=Retry(max_retries=0, wait_duration_ms=1000))
def flush_runner(ctx: TaskContext, spec: dict) -> dict:
    """Flush ONE runner: bring it online, dwell so its queued turns drain, tear
    it down. The reusable per-runner primitive -- the workflow composes it, one
    invocation per runner, instead of one task hard-coding a fixed set."""
    kind = spec["kind"]
    dwell = int(spec.get("dwell", 300))
    record = {"render_run_id": ctx.metadata.task_run_id, "kind": kind,
              "started_at": now(), "verdict": "fail"}
    try:
        if kind == "toolbox":
            calibrate(Toolbox(os.environ["TOOLBOX_TOKEN"]).call, record,
                      pause_seconds=dwell, workspace=spec.get("workspace", "delta-runner") or None)
        elif kind == "sandbox":
            from render import Render
            render = Render(token=os.environ["RENDER_API_KEY"])  # KeyError fails fast
            with SandboxRunner(render, record, owner=spec.get("owner", RUNNER_OWNER),
                               snapshot=spec["snapshot"], name=spec.get("name", RUNNER_NAME)):
                time.sleep(dwell)
        else:
            raise ValueError(f"unknown runner kind: {kind!r}")
        record["verdict"] = "pass"
        return record
    except Exception as error:
        record["error_type"] = type(error).__name__
        raise RuntimeError(f"flush_runner({kind}) failed; check the run record") from None
    finally:
        record["finished_at"] = now()
        print("RUNNER_FLUSH_RECORD " + json.dumps(record, sort_keys=True), flush=True)


@app.task(plan="starter", timeout_seconds=1800, retry=Retry(max_retries=0, wait_duration_ms=1000))
async def flush_runners(ctx: TaskContext, specs: list | None = None) -> dict:
    """Flush several runners at once by fanning flush_runner out as concurrent
    subtasks. Running them in parallel overlaps their up-windows, which is what
    a cross-runner relay needs (e.g. a fork on one runner steering a child on
    another and relaying the answer back) -- expressed as composition, not baked
    into one task. Defaults to the fork's sandbox runner + the child's toolbox."""
    specs = specs or DEFAULT_FLUSH_SPECS
    results = await asyncio.gather(*[ctx.run(flush_runner, s) for s in specs])
    return {"flushed": list(results)}


if __name__ == "__main__":
    app.start()
