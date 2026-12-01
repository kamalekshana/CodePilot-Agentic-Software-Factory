"""Central application workflow for the CodePilot dashboard."""
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config.settings import WORKSPACE_DIR
from core.approval_manager import ApprovalManager
from services.workspace_manager import WorkspaceManager
from services.planning_workflow import PlanningWorkflow
from services.project1_adapter import Project1Adapter
from services.coding_workflow import CodingWorkflow
from services.debugging_workflow import DebuggingWorkflow
from services.report_generator import ReportGenerator
from agents.coding_agent import CodingAgent
from agents.testing_agent import TestingAgent
from agents.documentation_agent import DocumentationAgent


class ApplicationWorkflow:
    """Coordinates planning, coding, approved tests, fixes and documentation."""

    def __init__(self, llm_client):
        self.llm_client = llm_client
        self.workspace_manager = WorkspaceManager(WORKSPACE_DIR)
        self.approval_manager = ApprovalManager()
        self.report_generator = ReportGenerator(self.workspace_manager)
        self.planning_workflow = PlanningWorkflow.from_llm_client(
            llm_client, workspace_dir=WORKSPACE_DIR
        )
        self.project1_adapter = Project1Adapter(
            llm_client, workspace_manager=self.workspace_manager,
            approval_manager=self.approval_manager
        )
        self.coding_agent = CodingAgent(
            llm_client, project1_adapter=self.project1_adapter,
            workspace_manager=self.workspace_manager,
            approval_manager=self.approval_manager
        )
        self.coding_workflow = CodingWorkflow(
            self.coding_agent, self.workspace_manager
        )
        self.testing_agent = TestingAgent(
            llm_client, workspace_manager=self.workspace_manager
        )
        self.debugging_workflow = DebuggingWorkflow(
            llm_client=llm_client, coding_agent=self.coding_agent,
            workspace_manager=self.workspace_manager,
            approval_manager=self.approval_manager,
            testing_agent=self.testing_agent, max_retries=6
        )
        self.documentation_agent = DocumentationAgent(
            llm_client, workspace_manager=self.workspace_manager
        )
        self.state = self._initial_state()

    @staticmethod
    def _initial_state():
        return {
            "status": "idle", "current_stage": "Not started",
            "project_name": None, "project_directory": None,
            "planning_result": None, "coding_result": None,
            "test_result": None, "documentation_result": None,
            "pending_approval": None, "events": [], "error": None,
            "started_at": None, "completed_at": None,
        }

    def _log(self, message, level="info"):
        self.state["events"].append({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": level, "message": message
        })

    def _set_stage(self, stage):
        # An approved operation is now running, not waiting for approval.
        self.state["current_stage"] = stage
        self.state["status"] = "running"
        self.state["pending_approval"] = None
        self._log(f"Stage started: {stage}")

    def _fail(self, message):
        self.state["status"] = "failed"
        self.state["error"] = message
        self.state["pending_approval"] = None
        self._log(message, "error")
        return self.get_state()

    def _set_pending_approval(self, approval_id):
        request = self.approval_manager.get_request(approval_id)
        if request.status.value != "pending":
            raise RuntimeError(
                f"Approval {approval_id} is not pending "
                f"(status: {request.status.value})."
            )
        self.state["status"] = "approval_pending"
        self.state["pending_approval"] = {
            "approval_id": request.approval_id,
            "action": request.action,
            "resource": request.resource,
            "details": request.details,
        }

    def _validate_active_approval(self, approval_id, action):
        pending = self.state.get("pending_approval") or {}
        if pending.get("approval_id") != approval_id:
            raise PermissionError("This is not the active approval request.")
        request = self.approval_manager.get_request(approval_id)
        if request.action != action:
            raise PermissionError(
                f"Expected {action} approval, received {request.action}."
            )
        if request.status.value != "approved":
            raise PermissionError("Human approval has not been granted.")
        return request

    def get_state(self):
        return {
            **self.state,
            "events": list(self.state["events"]),
            "pending_approval": (
                dict(self.state["pending_approval"])
                if self.state["pending_approval"] else None
            ),
        }

    def get_approvals(self):
        return [{
            "approval_id": r.approval_id, "action": r.action,
            "resource": r.resource, "details": r.details,
            "status": r.status.value,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        } for r in self.approval_manager.list_requests()]

    def start(self, project_name, user_request):
        if self.state["status"] not in {"idle", "completed", "failed"}:
            raise RuntimeError("A workflow is already in progress.")
        if not isinstance(project_name, str) or not project_name.strip():
            raise ValueError("Project name cannot be empty.")
        if not isinstance(user_request, str) or not user_request.strip():
            raise ValueError("Project requirements cannot be empty.")
        self.state = self._initial_state()
        self.state["status"] = "running"
        self.state["project_name"] = project_name.strip()
        self.state["started_at"] = datetime.now(timezone.utc).isoformat()
        self._log("CodePilot workflow initialized.")
        try:
            self._set_stage("Planning")
            plan = self.planning_workflow.run(
                project_name.strip(), user_request.strip()
            )
            self.state["planning_result"] = plan
            project_dir = str(Path(plan["project_directory"]).resolve())
            self.state["project_directory"] = project_dir
            self._log("Requirements, architecture and implementation plan generated.")
            req = self.approval_manager.request_approval(
                "approve_plan",
                "Review requirements, architecture, database design and implementation plan before code generation.",
                project_dir
            )
            self._set_pending_approval(req.approval_id)
            self._log("Planning approval requested.", "warning")
        except Exception as exc:
            return self._fail(f"Planning failed: {type(exc).__name__}: {exc}")
        return self.get_state()

    def approve_plan(self, approval_id):
        try:
            self._validate_active_approval(approval_id, "approve_plan")
            self._set_stage("Code generation approval")
            req = self.approval_manager.request_approval(
                "generate_project",
                "Approve the Coding Agent to create project source files in the designated workspace.",
                self.state["project_directory"]
            )
            self._set_pending_approval(req.approval_id)
            self._log("Code generation approval requested.", "warning")
        except Exception as exc:
            return self._fail(f"Could not approve plan: {type(exc).__name__}: {exc}")
        return self.get_state()

    def generate_code(self, approval_id):
        try:
            self._validate_active_approval(approval_id, "generate_project")
            self._set_stage("Code generation")
            result = self.coding_workflow.run(self.state["planning_result"])
            self.state["coding_result"] = result.model_dump(mode="json")
            if result.status.value != "success":
                return self._fail(result.error or "Code generation failed.")
            self._log("Coding Agent generated the project files.")
            self._set_stage("Testing approval")
            test_state = self.debugging_workflow.start(
                self.state["project_directory"]
            )
            next_id = test_state.get("approval_id")
            if not next_id:
                raise RuntimeError("Testing workflow did not create a test approval.")
            self._set_pending_approval(next_id)
            self._log("Project generated. Test execution approval requested.", "warning")
        except Exception as exc:
            return self._fail(
                f"Code generation or test initialization failed: {type(exc).__name__}: {exc}"
            )
        return self.get_state()

    def continue_after_test_approval(self, approval_id):
        try:
            self._validate_active_approval(approval_id, "run_tests")
            self._set_stage("Testing and debugging")
            result = self.debugging_workflow.continue_after_test_approval(approval_id)
            self.state["test_result"] = result
            status = result.get("status")
            if status == "approval_pending":
                next_id = result.get("approval_id")
                if not next_id:
                    raise RuntimeError("Workflow requested approval without an ID.")
                self._set_pending_approval(next_id)
                self._log("Another approval is required to continue.", "warning")
                return self.get_state()
            if status == "passed":
                return self._generate_documentation()
            if status in {"failed", "timeout", "execution_error", "no_tests"}:
                detail = result.get("error")
                suffix = f" ({detail})" if detail else ""
                return self._fail(f"Testing stopped with status: {status}{suffix}")
            detail = result.get("error")
            suffix = f" ({detail})" if detail else ""
            return self._fail(f"Unexpected testing workflow status: {status}{suffix}")
        except Exception as exc:
            return self._fail(
                f"Testing/debugging workflow failed: {type(exc).__name__}: {exc}"
            )

    def continue_after_fix_approval(self, approval_id):
        try:
            self._validate_active_approval(approval_id, "apply_code_fix")
            self._set_stage("Testing and debugging")
            result = self.debugging_workflow.continue_after_fix_approval(approval_id)
            self.state["test_result"] = result
            if result.get("status") == "approval_pending":
                next_id = result.get("approval_id")
                if not next_id:
                    raise RuntimeError("Retesting approval was not created.")
                self._set_pending_approval(next_id)
                self._log("Correction applied. Retesting approval requested.", "warning")
                return self.get_state()
            detail = result.get("error") or result.get("message") or "Correction workflow did not continue."
            return self._fail(detail)
        except Exception as exc:
            return self._fail(
                f"Approved correction failed: {type(exc).__name__}: {exc}"
            )

    def reject_approval(self, approval_id):
        try:
            pending = self.state.get("pending_approval") or {}
            if pending.get("approval_id") != approval_id:
                raise PermissionError("This is not the active approval request.")
            request = self.approval_manager.get_request(approval_id)
            self.approval_manager.reject(approval_id)
            return self._fail(f"Human approval rejected: {request.action}")
        except Exception as exc:
            return self._fail(
                f"Approval rejection failed: {type(exc).__name__}: {exc}"
            )

    def _generate_documentation(self):
        try:
            self._set_stage("Documentation")
            plan = self.state["planning_result"]
            result = self.documentation_agent.generate_documentation(
                workspace=self.state["project_directory"],
                requirements=str(plan.get("requirements", "")),
                architecture=str(plan.get("architecture", "")),
                testing_results=self.state["test_result"],
            )
            self.state["documentation_result"] = result.model_dump(mode="json")
            if result.status.value != "success":
                return self._fail(result.error or "Documentation generation failed.")
            self.state["status"] = "completed"
            self.state["pending_approval"] = None
            self.state["completed_at"] = datetime.now(timezone.utc).isoformat()
            self._log("Project documentation generated successfully.")
            self._log("CodePilot workflow completed.")
            return self.get_state()
        except Exception as exc:
            return self._fail(
                f"Documentation generation failed: {type(exc).__name__}: {exc}"
            )