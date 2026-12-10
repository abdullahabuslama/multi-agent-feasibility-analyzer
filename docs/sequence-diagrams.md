# Sequence Diagrams

## End-to-End Analysis Flow

```mermaid
sequenceDiagram
    participant User
    participant API as FastAPI API
    participant RS as RunService
    participant LG as LangGraph
    participant SUP as Supervisor
    participant BB as Blackboard
    participant TECH as Technical
    participant FIN as Financial
    participant COMP as Competitor
    participant RISK as Risk
    participant VAL as Validator
    participant REP as Reporter
    participant SQ as SQLite

    User->>API: POST /analyses {idea, context}
    API->>RS: run_and_wait(idea)
    RS->>SQ: create_run(idea) → run_id
    RS->>LG: graph.stream({"idea": idea}, thread_id=run_id)

    LG->>SUP: START → supervisor
    SUP->>BB: TaskPlan (briefs per agent)
    BB->>LG: state["plan"] = TaskPlan

    LG->>TECH: Stage 1 (parallel)
    LG->>FIN: Stage 1 (parallel)
    LG->>COMP: Stage 1 (parallel)

    TECH->>BB: TechnicalFinding
    FIN->>BB: AgentFinding
    COMP->>BB: CompetitorFinding
    BB->>LG: state["findings"] merged

    LG->>RISK: Stage 2
    RISK->>BB: RiskFinding
    BB->>LG: state["findings"] updated

    LG->>VAL: Stage 3 (review agent)
    VAL->>BB: ValidationResult + revision_count
    BB->>LG: state["validation"]

    LG->>Router: route_after_review()
    alt Revision requested & count ≤ max
        Router->>TECH: rerun earliest stage
    else
        Router->>REP: Stage 4
    end

    REP->>BB: FinalReport (markdown)
    BB->>LG: state["report"]

    LG->>RS: graph END → final state
    RS->>SQ: finish_run(run_id, DONE, result)
    RS->>API: AnalysisResponse
    API->>User: {plan, findings, validation, report}
```

## Agent Nodes

```mermaid
sequenceDiagram
    participant A as Agent
    participant BB as Blackboard
    participant LG as LangGraph

    A->>A: analyze(state)
    A->>BB: blackboard.post(finding, state)
    BB->>LG: state updated
```
