DEFAULT_LAYERS = [
    ("core_concept", "Core Concept", "Primary target concept and objective framing."),
    ("math", "Math", "Equations, variables, assumptions."),
    ("physics_theory", "Physics / Theory", "Scientific principles and theoretical constraints."),
    ("plausibility_constraints", "Plausibility / Constraints", "Feasibility arguments, constraints, contradictions."),
    ("requirements_systems", "Requirements / Systems", "System requirements and subsystem decomposition."),
    ("energy", "Energy", "Power budgets, thermodynamics, energy architectures."),
    ("materials", "Materials", "Materials science and fabrication constraints."),
    ("chemistry", "Chemistry", "Chemical pathways, catalysis, reactions, synthesis."),
    ("biology", "Biology", "Bio-inspired mechanisms, biological constraints, analogs."),
    ("simulation", "Simulation", "Models, numerical methods, calibration."),
    ("experiments", "Experiments", "Validation pathways and empirical tests."),
    ("sources", "Sources", "Papers, studies, references, provenance."),
    ("agents", "Agents", "Agent findings and synthetic analysis."),
    ("hypotheses", "Hypotheses", "Speculative but structured candidate paths."),
    ("decisions", "Decisions", "Decision rationale and strategic commitments."),
]

NODE_TYPES = [
    "concept", "equation", "theory", "constraint", "plausibility", "requirement", "subsystem", "energy", "material", "simulation", "experiment", "source", "claim", "blocker", "breakthrough", "hypothesis", "agent_finding", "decision", "mechanism", "observation", "implication"
]

EDGE_TYPES = [
    "supports", "contradicts", "constrains", "depends_on", "requires", "derived_from", "implies", "blocked_by", "enables", "weakens", "strengthens", "tested_by", "simulated_by", "estimated_by", "analogous_to", "may_be_solved_by", "prerequisite_for", "related_to"
]

AGENT_ROLES = [
    "Researcher", "Evidence Extractor", "Claim Mapper", "Math Analyst", "Physics Analyst", "Contradiction Checker", "Dependency Mapper", "Breakthrough Planner", "Cross-Domain Bridge Finder", "Hypothesis Generator", "Experiment Designer", "Feasibility Reviewer", "Skeptic", "Synthesizer", "Synthesis Director"
]
