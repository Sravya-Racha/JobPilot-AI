import os
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import settings
from app.db.session import engine as async_db_engine
from app.main import app
from app.workers.agent_tasks import resume_agent_workflow, run_agent_workflow
from app.workers.matching_tasks import evaluate_candidate_matches

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_POSTGRES_INTEGRATION") != "1",
    reason="set RUN_POSTGRES_INTEGRATION=1 to exercise PostgreSQL checkpoints and workflows",
)


def test_postgres_checkpoints_interrupt_resume_and_workflow_audit(monkeypatch):
    email = f"phase6-agent-{uuid4()}@example.com"
    engine = create_engine(settings.DATABASE_URL.replace("+asyncpg", "+psycopg"))
    workflow_ids: list[str] = []
    client = TestClient(app)
    client.__enter__()

    async def ollama_offline(*_args, **_kwargs):
        raise httpx.ConnectError("Ollama unavailable")

    monkeypatch.setattr("app.agents.graph._ollama_json", ollama_offline)
    monkeypatch.setattr(run_agent_workflow, "delay", lambda _workflow_id: type("Task", (), {"id": "agent-task"})())
    monkeypatch.setattr(resume_agent_workflow, "delay", lambda *_args: type("Task", (), {"id": "agent-resume-task"})())
    monkeypatch.setattr(evaluate_candidate_matches, "delay", lambda *_args: type("Task", (), {"id": "match-task"})())
    try:
        registered = client.post("/api/v1/auth/register", json={
            "email": email, "password": "SecurePass123!", "full_name": "Checkpoint Candidate",
        })
        assert registered.status_code == 201
        auth = {"Authorization": f"Bearer {registered.json()['access_token']}"}
        user_id = registered.json()["user"]["id"]

        profile_response = client.post("/api/v1/agent/workflows", headers=auth,
                                       json={"task": "Show my profile"})
        assert profile_response.status_code == 202
        profile_id = profile_response.json()["id"]
        workflow_ids.append(profile_id)
        first = run_agent_workflow.apply(args=(profile_id,), throw=True).get()
        assert first == {"status": "completed"}
        detail = client.get(f"/api/v1/agent/workflows/{profile_id}", headers=auth).json()
        assert detail["status"] == "completed"
        assert detail["output"]["kind"] == "candidate_profile"
        assert any(item["node"] == "candidate_profile" for item in detail["events"])

        approval_response = client.post("/api/v1/agent/workflows", headers=auth,
                                        json={"task": "Prepare an application draft"})
        assert approval_response.status_code == 202
        approval_workflow_id = approval_response.json()["id"]
        workflow_ids.append(approval_workflow_id)
        paused = run_agent_workflow.apply(args=(approval_workflow_id,), throw=True).get()
        assert paused == {"status": "waiting_approval"}
        waiting = client.get(f"/api/v1/agent/workflows/{approval_workflow_id}", headers=auth).json()
        assert waiting["status"] == "waiting_approval"
        approval = waiting["approvals"][0]

        resumed = client.post(f"/api/v1/agent/workflows/{approval_workflow_id}/resume", headers=auth,
                              json={"approval_id": approval["id"], "decision": "approve"})
        assert resumed.status_code == 202
        task_result = resume_agent_workflow.apply(
            args=(approval_workflow_id, approval["id"], True), throw=True
        ).get()
        assert task_result == {"status": "completed"}
        final = client.get(f"/api/v1/agent/workflows/{approval_workflow_id}", headers=auth).json()
        assert final["status"] == "completed"
        assert final["approvals"][0]["status"] == "approved"
        assert final["approvals"][0]["reviewed_by"] == user_id
        assert final["output"]["kind"] == "application_preparation"

        profile = client.post("/api/v1/profiles", headers=auth,
                              json={"full_name": "Checkpoint Candidate", "skills": ["Python"]})
        assert profile.status_code == 201
        change_response = client.post("/api/v1/agent/workflows", headers=auth, json={
            "task": "Please update my candidate profile", "profile_changes": {"skills": ["Python", "Docker"]},
        })
        assert change_response.status_code == 202
        change_workflow_id = change_response.json()["id"]
        workflow_ids.append(change_workflow_id)
        change_paused = run_agent_workflow.apply(args=(change_workflow_id,), throw=True).get()
        assert change_paused == {"status": "waiting_approval"}
        with engine.connect() as connection:
            skills_before = connection.execute(text("SELECT skills FROM candidate_profiles WHERE user_id = CAST(:user_id AS uuid)"),
                                               {"user_id": user_id}).scalar_one()
            assert skills_before == ["Python"]
        change_waiting = client.get(f"/api/v1/agent/workflows/{change_workflow_id}", headers=auth).json()
        change_approval = change_waiting["approvals"][0]
        assert change_approval["proposal_data"] == {"skills": ["Python", "Docker"]}
        accepted = client.post(f"/api/v1/agent/workflows/{change_workflow_id}/resume", headers=auth,
                               json={"approval_id": change_approval["id"], "decision": "approve"})
        assert accepted.status_code == 202
        change_finished = resume_agent_workflow.apply(
            args=(change_workflow_id, change_approval["id"], True), throw=True
        ).get()
        assert change_finished == {"status": "completed"}
        with engine.connect() as connection:
            skills_after = connection.execute(text("SELECT skills FROM candidate_profiles WHERE user_id = CAST(:user_id AS uuid)"),
                                              {"user_id": user_id}).scalar_one()
            assert skills_after == ["Python", "Docker"]
        changed = client.get(f"/api/v1/agent/workflows/{change_workflow_id}", headers=auth).json()
        assert changed["output"]["data"]["change_result"]["applied"] is True
        with engine.connect() as connection:
            persisted = connection.execute(text("SELECT count(*) FROM checkpoints WHERE thread_id = ANY(:ids)"),
                                           {"ids": workflow_ids}).scalar_one()
            assert persisted > 0
            history = connection.execute(text("SELECT count(*) FROM agent_workflow_events WHERE workflow_id = ANY(CAST(:ids AS uuid[]))"),
                                         {"ids": workflow_ids}).scalar_one()
            assert history >= 5
    finally:
        client.portal.call(async_db_engine.dispose)
        client.__exit__(None, None, None)
        with engine.begin() as connection:
            if workflow_ids:
                connection.execute(text("DELETE FROM checkpoint_writes WHERE thread_id = ANY(:ids)"), {"ids": workflow_ids})
                connection.execute(text("DELETE FROM checkpoint_blobs WHERE thread_id = ANY(:ids)"), {"ids": workflow_ids})
                connection.execute(text("DELETE FROM checkpoints WHERE thread_id = ANY(:ids)"), {"ids": workflow_ids})
            connection.execute(text("DELETE FROM users WHERE email = :email"), {"email": email})
        engine.dispose()

