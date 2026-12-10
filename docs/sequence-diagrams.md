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
    participant Router as Router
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
    FIN->>BB: FinancialFinding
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
        Router->>TECH: rerun the earliest stage with a flagged agent
    else Approved or max reached
        Router->>REP: Stage 4
    end

    REP->>BB: FinalReport (markdown + overall_score)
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

    A->>A: set current_key_slot (its key_slot)
    A->>A: analyze(state)
    alt classified error (rate limit, auth, bad request...)
        A->>A: FAILED finding instead of a crash
    end
    A->>BB: blackboard.post(finding, state)
    BB->>LG: state updated
```

## API Key Failover

```mermaid
sequenceDiagram
    participant A as Agent
    participant C as KeyFailoverChain
    participant K1 as Own key (key_slot)
    participant K2 as Next key
    participant R as invoke_with_provider_retry

    A->>R: invoke
    R->>C: invoke
    C->>K1: call
    K1-->>C: 429 / 401 / 402 / 403
    C->>K2: call
    alt next key answers
        K2-->>C: reply
        C-->>A: reply
    else every key failed
        C-->>R: rate-limit error
        R->>R: wait (Retry-After or backoff), then try all keys again
    end
```
