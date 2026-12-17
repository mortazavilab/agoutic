from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from cortex.chat_stages.quick_exits import WorkflowReanalyzeStage, _resolve_workflow_command_project_dir


def test_resolve_workflow_command_project_dir_prefers_context_path(tmp_path):
    project_dir = tmp_path / "project"
    ctx = SimpleNamespace(
        project_dir_path=project_dir,
        project_dir="",
        session=None,
        user=None,
        project_id="proj-1",
    )

    assert _resolve_workflow_command_project_dir(ctx) == str(project_dir)


def test_resolve_workflow_command_project_dir_falls_back_to_db_helper(monkeypatch, tmp_path):
    project_dir = tmp_path / "project-from-db"

    monkeypatch.setattr(
        "cortex.chat_stages.quick_exits._resolve_project_dir",
        lambda session, user, project_id: Path(project_dir),
    )

    ctx = SimpleNamespace(
        project_dir_path=None,
        project_dir="",
        session=object(),
        user=SimpleNamespace(id="user-1"),
        project_id="proj-1",
    )

    assert _resolve_workflow_command_project_dir(ctx) == str(project_dir)


@pytest.mark.asyncio
async def test_analyze_all_expands_tracked_and_untracked_workflows(monkeypatch, tmp_path):
    from cortex import workflow_commands

    completed = SimpleNamespace(
        run_uuid="run-5", workflow_folder_name="workflow5", sample_name="sample5",
        status="COMPLETED", result_destination="both", transfer_state="outputs_downloaded",
        nextflow_work_dir=str(tmp_path / "workflow5"), mode="RNA",
    )
    failed = SimpleNamespace(
        run_uuid="run-9", workflow_folder_name="workflow9", sample_name="sample9",
        status="FAILED", nextflow_work_dir=str(tmp_path / "workflow9"), mode="RNA",
    )
    running = SimpleNamespace(
        run_uuid="run-10", workflow_folder_name="workflow10", sample_name="sample10",
        status="RUNNING", nextflow_work_dir=str(tmp_path / "workflow10"), mode="RNA",
    )
    for name in ("workflow5", "workflow9", "workflow10", "workflow11"):
        (tmp_path / name).mkdir()
    (tmp_path / "workflow9" / "annot").mkdir()

    jobs = [completed, failed, running]
    monkeypatch.setattr(workflow_commands, "_list_project_jobs", lambda session, project_id: jobs)
    auto = AsyncMock(side_effect=lambda *args, **kwargs: SimpleNamespace(id=args[2]["workflow_ref"]))
    monkeypatch.setattr(workflow_commands, "_auto_trigger_analysis", auto)
    response = AsyncMock(return_value={"status": "reported errors"})
    monkeypatch.setattr("cortex.chat_stages.quick_exits._create_prompt_response", response)

    ctx = SimpleNamespace(
        message="analyze all workflows", project_id="project", project_dir_path=tmp_path,
        project_dir="", session=object(), user=SimpleNamespace(id="user"), model="model",
        user_block=object(), active_skill="reconcile_bams", skill="welcome", request_id=None,
        short_circuit=lambda result: None,
    )
    stage = WorkflowReanalyzeStage()

    assert await stage.should_run(ctx)
    await stage.run(ctx)

    assert [call.args[2]["workflow_ref"] for call in auto.await_args_list] == [
        "workflow5", "workflow9", "workflow11",
    ]
    assert [call.args[2]["work_directory"] for call in auto.await_args_list] == [
        str(tmp_path / "workflow5"), str(tmp_path / "workflow9"), str(tmp_path / "workflow11"),
    ]
    assert "workflow10" in response.await_args.args[6]
    assert "RUNNING" in response.await_args.args[6]
    assert "Analysis completed for: `workflow5`, `workflow9`, `workflow11`" in response.await_args.args[6]


@pytest.mark.asyncio
async def test_analyze_all_empty_project_does_not_fall_back_to_active(monkeypatch, tmp_path):
    monkeypatch.setattr("cortex.workflow_commands._list_project_jobs", lambda session, project_id: [])
    auto = AsyncMock()
    monkeypatch.setattr("cortex.workflow_commands._auto_trigger_analysis", auto)
    response = AsyncMock(return_value={"status": "no workflows"})
    monkeypatch.setattr("cortex.chat_stages.quick_exits._create_prompt_response", response)
    ctx = SimpleNamespace(
        message="/analyze all workflows", project_id="project", project_dir_path=tmp_path,
        project_dir="", session=object(), user=SimpleNamespace(id="user"), model="model",
        user_block=object(), active_skill="welcome", skill="welcome", request_id=None,
        short_circuit=lambda result: None,
    )

    await WorkflowReanalyzeStage().run(ctx)

    auto.assert_not_awaited()
    assert "No workflows" in response.await_args.args[6]