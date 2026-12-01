from types import SimpleNamespace

import pytest

from core.approval_manager import ApprovalManager
from schemas.agent_response import AgentResponse, AgentStatus
from services.application_workflow import ApplicationWorkflow


class FakePlanningWorkflow:
    def __init__(self, project_directory, should_fail=False):
        self.project_directory = str(project_directory)
        self.should_fail = should_fail

    def run(self, project_name, user_request):
        if self.should_fail:
            raise RuntimeError("Simulated planning failure")

        return {
            "project_directory": self.project_directory,
            "requirements": "Test requirements",
            "architecture": "Test architecture",
        }


class FakeCodingWorkflow:
    def run(self, planning_result):
        return AgentResponse(
            agent_name="Coding Agent",
            status=AgentStatus.SUCCESS,
            output="Project generated",
        )


class FakeDebuggingWorkflow:
    def __init__(self, approval_manager, test_result=None):
        self.approval_manager = approval_manager
        self.test_result = test_result or {"status": "passed"}

    def start(self, workspace):
        request = self.approval_manager.request_approval(
            action="run_tests",
            details="Approve test execution",
            resource=workspace,
        )
        return {"approval_id": request.approval_id}

    def continue_after_test_approval(self, approval_id):
        return self.test_result


class FakeDocumentationAgent:
    def generate_documentation(self, **kwargs):
        return AgentResponse(
            agent_name="Documentation Agent",
            status=AgentStatus.SUCCESS,
            output="Documentation generated",
        )


def create_application_workflow(tmp_path, planning_failure=False):
    workflow = ApplicationWorkflow.__new__(ApplicationWorkflow)

    workflow.approval_manager = ApprovalManager()
    workflow.planning_workflow = FakePlanningWorkflow(
        tmp_path / "Pharmacy_Inventory_Management_System",
        should_fail=planning_failure,
    )
    workflow.coding_workflow = FakeCodingWorkflow()
    workflow.debugging_workflow = FakeDebuggingWorkflow(
        workflow.approval_manager
    )
    workflow.documentation_agent = FakeDocumentationAgent()
    workflow.state = workflow._initial_state()

    return workflow


def test_start_creates_plan_approval(tmp_path):
    workflow = create_application_workflow(tmp_path)

    state = workflow.start(
        "Pharmacy Inventory Management System",
        "Manage medicine stock and expiry dates",
    )

    assert state["status"] == "approval_pending"
    assert state["current_stage"] == "Planning"
    assert state["pending_approval"]["action"] == "approve_plan"

    request = workflow.approval_manager.get_request(
        state["pending_approval"]["approval_id"]
    )
    assert request.status.value == "pending"


def test_unapproved_plan_cannot_advance_workflow(tmp_path):
    workflow = create_application_workflow(tmp_path)

    state = workflow.start("Pharmacy Inventory", "Manage medicine stock")
    approval_id = state["pending_approval"]["approval_id"]

    result = workflow.approve_plan(approval_id)

    assert result["status"] == "failed"
    assert "Human approval has not been granted" in result["error"]


def test_approved_plan_requests_code_generation_approval(tmp_path):
    workflow = create_application_workflow(tmp_path)

    state = workflow.start("Pharmacy Inventory", "Manage medicine stock")
    plan_approval_id = state["pending_approval"]["approval_id"]

    workflow.approval_manager.approve(plan_approval_id)
    state = workflow.approve_plan(plan_approval_id)

    assert state["status"] == "approval_pending"
    assert state["current_stage"] == "Code generation approval"
    assert state["pending_approval"]["action"] == "generate_project"


def test_code_generation_requests_test_approval(tmp_path):
    workflow = create_application_workflow(tmp_path)

    state = workflow.start("Pharmacy Inventory", "Manage medicine stock")
    plan_id = state["pending_approval"]["approval_id"]
    workflow.approval_manager.approve(plan_id)

    state = workflow.approve_plan(plan_id)
    code_id = state["pending_approval"]["approval_id"]
    workflow.approval_manager.approve(code_id)

    state = workflow.generate_code(code_id)

    assert state["status"] == "approval_pending"
    assert state["current_stage"] == "Testing approval"
    assert state["pending_approval"]["action"] == "run_tests"
    assert state["coding_result"]["output"] == "Project generated"


def test_passing_tests_complete_documentation_workflow(tmp_path):
    workflow = create_application_workflow(tmp_path)

    state = workflow.start("Pharmacy Inventory", "Manage medicine stock")
    plan_id = state["pending_approval"]["approval_id"]
    workflow.approval_manager.approve(plan_id)

    state = workflow.approve_plan(plan_id)
    code_id = state["pending_approval"]["approval_id"]
    workflow.approval_manager.approve(code_id)

    state = workflow.generate_code(code_id)
    test_id = state["pending_approval"]["approval_id"]
    workflow.approval_manager.approve(test_id)

    state = workflow.continue_after_test_approval(test_id)

    assert state["status"] == "completed"
    assert state["current_stage"] == "Documentation"
    assert state["pending_approval"] is None
    assert state["documentation_result"]["output"] == "Documentation generated"
    assert state["completed_at"] is not None


def test_rejecting_plan_approval_stops_workflow(tmp_path):
    workflow = create_application_workflow(tmp_path)

    state = workflow.start("Pharmacy Inventory", "Manage medicine stock")
    approval_id = state["pending_approval"]["approval_id"]

    state = workflow.reject_approval(approval_id)

    assert state["status"] == "failed"
    assert "Human approval rejected" in state["error"]
    assert state["pending_approval"] is None
    assert workflow.approval_manager.get_request(
        approval_id
    ).status.value == "rejected"


def test_planning_failure_is_recorded(tmp_path):
    workflow = create_application_workflow(
        tmp_path,
        planning_failure=True,
    )

    state = workflow.start("Pharmacy Inventory", "Manage medicine stock")

    assert state["status"] == "failed"
    assert "Simulated planning failure" in state["error"]
    assert state["pending_approval"] is None


def test_workflow_cannot_start_again_while_approval_is_pending(tmp_path):
    workflow = create_application_workflow(tmp_path)

    workflow.start("Pharmacy Inventory", "Manage medicine stock")

    with pytest.raises(RuntimeError, match="already in progress"):
        workflow.start("Another Project", "Another request")
