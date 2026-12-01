
import json
import re

from core.base_agent import BaseAgent
from core.llm_client import LLMClient
from schemas.implementation_plan import ImplementationPlan


class PlannerAgent(BaseAgent):
    """Creates validated implementation plans from technical documents."""

    def __init__(self, llm_client: LLMClient):
        super().__init__(
            name="Planner Agent",
            role="Software Implementation Planning",
            llm_client=llm_client,
            description=(
                "Converts software requirements and architecture "
                "into an ordered, dependency-aware implementation plan."
            ),
        )

    @property
    def system_prompt(self) -> str:
        return """
You are the Planner Agent in CodePilot, an Agentic Software Factory.

Create a structured implementation plan using the supplied
requirements and architecture documents.

RULES:
1. Treat supplied documents as the source of truth.
2. Do not invent confirmed features or requirements.
3. Mark recommendations clearly.
4. Break the project into clear, actionable development tasks.
5. Give every task a unique ID such as TASK-001.
6. Assign priority: high, medium, or low.
7. Include dependencies using existing task IDs only.
8. Include measurable completion criteria for every task.
9. Ensure dependencies are logically correct.
10. Ensure execution_order respects all dependencies.
11. Include every task exactly once in execution_order.
12. Do not create circular dependencies.
13. Every task that creates or modifies Python code MUST specify
    its exact relative target file path ending in .py.
14. Put the target path explicitly in the task description,
    for example: Target file: calculator/operations.py
15. Do not use absolute paths or paths containing .. .
16. A task that creates multiple files must list each file path.
17. Do not assign the same file to unrelated tasks unless
    a dependency makes the sequence explicit.
18. Do not create a separate task for tests unless required
    by the supplied requirements.

OUTPUT:
Return ONLY valid JSON using this structure:

{
  "project_name": "Project name",
  "summary": "Implementation plan summary",
  "tasks": [
    {
      "task_id": "TASK-001",
      "title": "Create calculator/operations.py",
      "description": "Target file: calculator/operations.py. Implement...",
      "priority": "high",
      "dependencies": [],
      "completion_criteria": [
        "Target file calculator/operations.py exists.",
        "Required functions are implemented and validated."
      ]
    }
  ],
  "execution_order": ["TASK-001"]
}

Do not use Markdown code fences.
Do not include explanations outside the JSON.
"""

    def generate_plan(
        self,
        requirements: str,
        architecture: str,
    ) -> dict:
        """Generate and strictly validate an implementation plan."""

        if not isinstance(requirements, str) or not requirements.strip():
            raise ValueError("Requirements document cannot be empty.")

        if not isinstance(architecture, str) or not architecture.strip():
            raise ValueError("Architecture document cannot be empty.")

        user_prompt = f"""
Create the implementation plan using these documents.

SOFTWARE REQUIREMENTS:
{requirements.strip()}

SYSTEM ARCHITECTURE:
{architecture.strip()}

IMPORTANT:
- Every code-generation task must specify its exact relative .py path.
- Include the path in its description and completion criteria.
- Use package paths where appropriate, such as calculator/operations.py.
- Do not use absolute paths or parent-directory traversal.
- Make task dependencies explicit.
- Include every task exactly once in execution_order.
- Place dependencies before dependent tasks.

Return the complete implementation plan as valid JSON.
"""

        result = self.run(user_prompt)

        cleaned = result.strip()
        cleaned = re.sub(
            r"^```(?:json)?\s*",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )
        cleaned = re.sub(r"\s*```$", "", cleaned)

        try:
            plan_data = json.loads(cleaned)
        except json.JSONDecodeError as error:
            raise RuntimeError(
                f"Planner Agent returned invalid JSON: {error}"
            ) from error

        try:
            validated_plan = ImplementationPlan.model_validate(plan_data)
        except Exception as error:
            raise RuntimeError(
                f"Planner Agent returned an invalid implementation plan: {error}"
            ) from error

        return validated_plan.model_dump(mode="json")
