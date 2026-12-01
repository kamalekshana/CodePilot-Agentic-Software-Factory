
import re

from core.base_agent import BaseAgent
from core.llm_client import LLMClient


class RequirementsAgent(BaseAgent):
    """Transforms a user request into a structured software requirements specification."""

    REQUIRED_SECTIONS = [
        "## 1. Project Objective",
        "## 2. Functional Requirements",
        "## 3. Non-Functional Requirements",
        "## 4. User Roles",
        "## 5. Main Application Features",
        "## 6. Constraints",
    ]

    def __init__(self, llm_client: LLMClient):
        super().__init__(
            name="Requirements Analyst Agent",
            role="Software Requirements Analysis",
            llm_client=llm_client,
            description=(
                "Analyses user requests and produces structured, "
                "traceable software requirements specifications."
            ),
        )

    @property
    def system_prompt(self) -> str:
        return """
You are the Requirements Analyst Agent in CodePilot,
an Agentic Software Factory.

Convert the user's software request into a clear Software Requirements
Specification (SRS).

FUNCTIONAL REQUIREMENTS:
Identify and describe the requested application capabilities.
Make functional requirements specific and testable.

NON-FUNCTIONAL REQUIREMENTS:
Identify relevant quality attributes, including reliability,
usability, maintainability, security and testability.
Do not invent numerical targets.

ASSUMPTIONS:
Clearly distinguish assumptions from confirmed requirements.

AMBIGUITIES AND OPEN QUESTIONS:
Identify missing information and questions requiring confirmation.

RULES:
1. Treat the user's request as the source of truth.
2. Do not silently invent confirmed requirements.
3. Separate confirmed requirements from assumptions.
4. Identify missing information and ambiguities explicitly.
5. Make functional requirements specific and testable.
6. Make non-functional requirements relevant to the request.
7. Do not invent numerical performance or availability targets.
8. Label recommendations and assumptions clearly.
9. Use professional Markdown.
10. Include every requested section heading exactly as supplied.
11. Return only the SRS document, with no reasoning or preamble.
"""

    @staticmethod
    def _looks_like_internal_reasoning(document: str) -> bool:
        """Reject exposed reasoning or a response that is not an SRS."""
        text = document.strip().lower()

        forbidden_starts = (
            "<think>",
            "let me think",
            "let's think",
            "we need to",
            "first, i will",
            "i should analyze",
            "analysis:",
        )

        return text.startswith(forbidden_starts)

    @staticmethod
    def _add_missing_nfr_section(document: str, user_request: str) -> str:
        """
        Recover a missing NFR heading without another LLM request.

        Insert conservative, explicitly labelled recommendations before
        the first section numbered 4 or higher.

        Do not invent confirmed requirements or numerical targets.
        """
        heading = "## 3. Non-Functional Requirements"

        if heading in document:
            return document

        # Find the next numbered section, without depending on its exact title.
        following_section = re.search(
            r"(?m)^##\s+[4-9]\d*\.\s+",
            document,
        )

        # Do not insert a section at an arbitrary location.
        if following_section is None:
            return document

        request = user_request.lower()

        qualities = [
            (
                "Reliability",
                "Handle invalid operations and runtime errors gracefully, "
                "and provide clear feedback instead of crashing.",
            ),
            (
                "Maintainability",
                "Use modular, readable code with clearly separated "
                "responsibilities and documented public interfaces.",
            ),
            (
                "Usability",
                "Provide a straightforward interface and clear instructions "
                "for the application's intended users.",
            ),
            (
                "Testability",
                "Keep core logic independently testable and provide automated "
                "tests for normal behaviour and important edge cases.",
            ),
        ]

        sensitive_terms = (
            "user",
            "account",
            "login",
            "password",
            "payment",
            "customer",
            "patient",
            "personal",
            "prescription",
        )

        if any(term in request for term in sensitive_terms):
            qualities.insert(
                0,
                (
                    "Security and Privacy",
                    "Validate inputs, restrict access to sensitive operations, "
                    "and avoid exposing credentials or sensitive information.",
                ),
            )

        rows = [
            heading,
            "",
            (
                "The following quality requirements are baseline "
                "recommendations derived from the requested application. "
                "They are not additional confirmed user requirements. "
                "No unprovided numerical targets are assumed."
            ),
            "",
            "| ID | Quality Attribute | Requirement | Status |",
            "|---|---|---|---|",
        ]

        for index, (name, description) in enumerate(qualities, start=1):
            rows.append(
                f"| NFR-{index:03d} | {name} | {description} | "
                "Recommended baseline |"
            )

        section = "\n".join(rows) + "\n\n"

        insertion_point = following_section.start()

        return (
            document[:insertion_point]
            + section
            + document[insertion_point:]
        )

    def _validate_document(self, document: str, user_request: str) -> str:
        if not isinstance(document, str) or not document.strip():
            raise RuntimeError(
                "Requirements Agent returned an empty requirements document."
            )

        document = document.strip()

        if not document.startswith("# Software Requirements Specification"):
            raise RuntimeError(
                "Requirements Agent returned an invalid document. "
                "Expected heading: # Software Requirements Specification"
            )

        if self._looks_like_internal_reasoning(document):
            raise RuntimeError(
                "Requirements Agent returned an invalid document: "
                "thinking-style response instead of an SRS."
            )

        # Repair only the known missing NFR section.
        document = self._add_missing_nfr_section(document, user_request)

        # Validate the six core sections.
        missing_sections = [
            heading
            for heading in self.REQUIRED_SECTIONS
            if heading not in document
        ]

        if missing_sections:
            raise RuntimeError(
                "Requirements Agent returned an incomplete document. "
                "Missing sections: " + ", ".join(missing_sections)
            )

        # Accept either one combined section or two separate sections.
        combined_assumptions = (
            "## 7. Assumptions and Ambiguous Requirements" in document
        )

        separate_assumptions = (
            "## 7. Assumptions Requiring Confirmation" in document
            and "## 8. Ambiguities and Open Questions" in document
        )

        if not combined_assumptions and not separate_assumptions:
            raise RuntimeError(
                "Requirements Agent returned an incomplete document. "
                "Missing assumptions and ambiguities sections."
            )

        return document.strip()

    def analyze_requirements(self, user_request: str) -> str:
        """Generate a structured SRS from a non-empty user request."""
        if not isinstance(user_request, str) or not user_request.strip():
            raise ValueError("User request cannot be empty.")

        prompt = f"""
Create a professional Software Requirements Specification (SRS)
for the application described below.

Include every heading exactly as written. Do not omit sections.
Keep requirements specific, relevant, and testable. If information
is not supplied, mark it as "Not specified" or as an assumption.
Do not invent confirmed features, integrations, user roles, or targets.

DOCUMENT STRUCTURE:

# Software Requirements Specification

## 1. Project Objective
Summarize the purpose and intended outcome of the requested application.

## 2. Functional Requirements
List functional requirements in a table with ID, requirement,
description, and status. Include only capabilities supported by
the request; mark necessary suggestions as recommendations.

## 3. Non-Functional Requirements
Cover relevant security, privacy, performance, reliability,
usability, maintainability, and testability requirements.
Do not invent numeric targets. Label baseline recommendations.

## 4. User Roles
Identify roles only when stated or reasonably necessary.
Mark unspecified roles as not specified or proposed.

## 5. Main Application Features
Summarize the main feature groups supported by the request.

## 6. Constraints
List known technology, platform, integration, budget, deployment,
regulatory, and timeline constraints. Write "Not specified" when unknown.

## 7. Assumptions and Ambiguous Requirements
List assumptions, ambiguities, and questions requiring confirmation.
Do not present assumptions as confirmed requirements.

USER REQUEST:
{user_request.strip()}

Return only the complete Markdown document.
"""

        result = self.run(prompt)
        return self._validate_document(result, user_request)

    # Backwards-compatible US spelling for callers that use it.
    def analyze_requirement(self, user_request: str) -> str:
        return self.analyze_requirements(user_request)
