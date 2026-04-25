from dataclasses import dataclass
from typing import Any


@dataclass
class AgentResult:
    summary: str
    structured_output: dict[str, Any]


class ProviderAdapter:
    provider: str

    def run(self, prompt: str, context: dict[str, Any] | None = None) -> AgentResult:
        raise NotImplementedError


class MockAdapter(ProviderAdapter):
    def __init__(self, provider: str):
        self.provider = provider

    def run(self, prompt: str, context: dict[str, Any] | None = None) -> AgentResult:
        role = (context or {}).get("role", "Researcher")
        structured = {
            "summary": f"{role} reviewed prompt and proposed deterministic discovery outputs.",
            "extracted_claims": [{"statement": "Thermal bottleneck dominates system losses", "confidence": 0.63}],
            "extracted_equations": [{"latex": "P_{loss}=I^2R", "plain_text": "Joule heating relation"}],
            "assumptions": ["Scaling is constrained by current material conductivity"],
            "contradictions": ["High-frequency operation conflicts with thermal envelope"],
            "linked_domains": ["materials", "energy", "simulation"],
            "blockers": ["Thermal runaway"],
            "required_breakthroughs": ["Higher conductivity metamaterial"],
            "candidate_solution_paths": ["Pulsed duty cycle + active cooling"],
            "proposed_experiments": ["Bench thermal transient test under pulsed load"],
            "feasibility_delta": 0.08,
            "next_steps": ["Validate cooling architecture", "Stress-test material"],
            "confidence": 0.61,
        }
        return AgentResult(summary=structured["summary"], structured_output=structured)


ADAPTERS = {
    "openai": MockAdapter("openai"),
    "anthropic": MockAdapter("anthropic"),
    "xai": MockAdapter("xai"),
}
