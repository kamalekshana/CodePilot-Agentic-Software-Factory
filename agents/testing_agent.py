
"""Testing Agent for CodePilot's generated software projects."""

import re
from pathlib import Path

from core.base_agent import BaseAgent
from core.llm_client import LLMClient
from schemas.agent_response import AgentResponse, AgentStatus
from services.report_generator import ReportGenerator
from services.workspace_manager import WorkspaceManager
from tools.test_runner import TestRunner


class TestingAgent(BaseAgent):
    """Inspects projects, generates missing tests and coordinates pytest."""

    def __init__(
        self,
        llm_client: LLMClient,
        workspace_manager: WorkspaceManager | None = None,
        test_runner: TestRunner | None = None,
        report_generator: ReportGenerator | None = None,
    ):
        super().__init__(
            name="Testing Agent",
            role="Software Testing and Quality Assurance",
            llm_client=llm_client,
            description=(
                "Inspects generated software, creates missing pytest "
                "tests, coordinates approved test execution, "
                "and produces factual test reports."
            ),
        )

        self.workspace_manager = workspace_manager or WorkspaceManager()
        self.test_runner = test_runner or TestRunner(
            workspace_manager=self.workspace_manager
        )
        self.report_generator = report_generator or ReportGenerator(
            workspace_manager=self.workspace_manager
        )

    @property
    def system_prompt(self) -> str:
        return """
You are the Testing Agent in CodePilot, an Agentic Software Factory.

Create meaningful pytest tests for the supplied implementation.

RULES:
1. Test actual functions and classes.
2. Cover normal behaviour, edge cases and invalid inputs.
3. Do not modify application source code.
4. Do not invent functions or interfaces.
5. Use imports matching the actual filenames.
6. Do not include Markdown code fences.
7. Return executable Python test code only.
"""

    @staticmethod
    def _clean_code(response: str) -> str:
        code = response.strip()
        code = re.sub(
            r"^```(?:python)?\s*",
            "",
            code,
            flags=re.IGNORECASE,
        )
        code = re.sub(r"\s*```$", "", code)
        return code.strip()

    def inspect_project(self, workspace: str | Path) -> dict:
        project_dir = self.workspace_manager._resolve_project_dir(workspace)
        files = self.workspace_manager.list_files(workspace)

        python_files = [
            filename for filename in files
            if filename.endswith(".py")
        ]

        test_files = [
            filename for filename in python_files
            if Path(filename).name.startswith("test_")
            or Path(filename).name.endswith("_test.py")
        ]

        return {
            "project_directory": str(project_dir),
            "files": files,
            "python_files": python_files,
            "test_files": test_files,
            "has_tests": bool(test_files),
        }

    def generate_missing_tests(self, workspace: str | Path) -> dict:
        """Generate a test module only when no test files exist."""

        inventory = self.inspect_project(workspace)

        if inventory["has_tests"]:
            return {
                "created": False,
                "reason": "Existing pytest test files were found.",
                "test_files": inventory["test_files"],
            }

        source_files = [
            filename for filename in inventory["python_files"]
            if not (
                Path(filename).name.startswith("test_")
                or Path(filename).name.endswith("_test.py")
            )
        ]

        if not source_files:
            raise RuntimeError(
                "Cannot generate tests: no Python source files exist."
            )

        # Keep the prompt compact to reduce Groq token consumption.
        project_context = self.workspace_manager.get_project_context(
            workspace,
            max_files=8,
        )
        project_context = project_context[:12000]

        prompt = f"""
Create a complete pytest test module for this Python project.

PROJECT FILES:
{inventory["files"]}

APPLICATION SOURCE FILES:
{source_files}

PROJECT SOURCE CODE:
{project_context}

REQUIREMENTS:
1. Test actual functions and classes in the supplied source.
2. Import modules using their exact filenames.
3. Do not invent functions or interfaces.
4. Cover normal behaviour and relevant edge cases.
5. Test invalid inputs where applicable.
6. Use pytest assertions.
7. Do not modify application source code.
8. Do not use network access or external services.
9. Do not create placeholder tests.
10. Keep tests deterministic and self-contained.

TARGET FILE:
test_generated_project.py

Return only complete executable Python source code.
Do not include Markdown fences or explanations.
"""

        response = self.run(prompt)
        test_code = self._clean_code(response)

        if not test_code:
            raise RuntimeError(
                "Testing Agent generated an empty test module."
            )

        self.workspace_manager.validate_python_code(test_code)

        latest_inventory = self.inspect_project(workspace)

        if latest_inventory["has_tests"]:
            return {
                "created": False,
                "reason": "A test file appeared during generation.",
                "test_files": latest_inventory["test_files"],
            }

        saved_path = self.workspace_manager.write_file(
            workspace,
            "test_generated_project.py",
            test_code,
            overwrite=False,
        )

        return {
            "created": True,
            "test_files": [
                saved_path.relative_to(
                    self.workspace_manager._resolve_project_dir(workspace)
                ).as_posix()
            ],
            "syntax_validated": True,
        }

    def run_project_tests(
        self,
        workspace: str | Path,
        approval_id: str,
        test_paths: list[str] | None = None,
    ) -> AgentResponse:
        """Execute approved tests and report the actual pytest result."""

        try:
            inventory = self.inspect_project(workspace)

            if not inventory["has_tests"]:
                return AgentResponse(
                    agent_name=self.name,
                    status=AgentStatus.FAILED,
                    error=(
                        "No pytest test files were found. "
                        "Generate tests before requesting test execution."
                    ),
                    metadata={
                        "execution_status": "no_tests",
                        "test_files": [],
                    },
                )

            # TestRunner enforces the approval requirement.
            result = self.test_runner.run_tests(
                workspace=workspace,
                approval_id=approval_id,
                test_paths=test_paths,
            )

            report_path = self.report_generator.generate_test_report(
                workspace,
                result,
            )

            # Deterministic analysis: no second LLM call.
            output = (
                "## Test Execution\n\n"
                f"- Status: {result.status}\n"
                f"- Total: {result.total}\n"
                f"- Passed: {result.passed}\n"
                f"- Failed: {result.failed}\n"
                f"- Errors: {result.errors}\n"
                f"- Skipped: {result.skipped}\n"
                f"- Report: {report_path}\n"
            )

            if result.status == "passed":
                output += "\nAll executed tests passed.\n"
            elif result.status == "failed":
                output += (
                    "\nOne or more tests failed. "
                    "See the report and captured output for details.\n"
                )
            else:
                output += (
                    "\nThe test runner did not report a normal pass/fail "
                    "completion. Inspect the execution details.\n"
                )

            return AgentResponse(
                agent_name=self.name,
                status=AgentStatus.SUCCESS,
                output=output,
                metadata={
                    "execution_status": result.status,
                    "total": result.total,
                    "passed": result.passed,
                    "failed": result.failed,
                    "errors": result.errors,
                    "skipped": result.skipped,
                    "report_path": report_path,
                    "test_files": inventory["test_files"],
                    "stdout": result.stdout,
                    "stderr": result.stderr,
                },
            )

        except Exception as error:
            return AgentResponse(
                agent_name=self.name,
                status=AgentStatus.FAILED,
                error=f"{type(error).__name__}: {error}",
                metadata={
                    "execution_status": "agent_error",
                },
            )

    def request_test_approval(
        self,
        workspace: str | Path,
        test_paths: list[str] | None = None,
    ):
        """Generate missing tests, then request execution approval."""

        self.generate_missing_tests(workspace)

        return self.test_runner.request_test_approval(
            workspace,
            test_paths,
        )


TestingAgent.__test__ = False
