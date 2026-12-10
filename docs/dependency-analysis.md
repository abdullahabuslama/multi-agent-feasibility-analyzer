# Dependency Analysis

## Internal Dependencies

Key internal module dependencies:

- `src/agents/base.py` → config/models, config/settings, src.memory.blackboard, src.orchestrator.state, src.tools, src.utils.*
- `src/agents/analyst.py` → src.agents.base, src.memory.blackboard, src.orchestrator.events, src.orchestrator.state, src.utils.llm, src.utils.logger
- `src/orchestrator/graph.py` → config.models, config.settings, src.agents, src.orchestrator.events, src.orchestrator.router, src.orchestrator.state, src.utils.logger
- `src/memory/blackboard.py` → src.orchestrator.state
- `src/runs/service.py` → src.orchestrator.events, src.orchestrator.state, src.runs.store, src.utils.logger
- `api/routes/*` → api.dependencies, api.schemas, src.orchestrator.state, src.runs.service, src.runs.store

## External Dependencies (pyproject.toml)

| Package | Purpose | Used By |
|---------|---------|---------|
| `langchain` | Core LLM framework | src/utils/llm.py, src/agents/base.py |
| `langgraph` | StateGraph workflow engine | src/orchestrator/graph.py, src/runs/service.py |
| `langchain-groq` | Groq LLM provider | src/utils/llm.py |
| `langchain-qdrant` | Qdrant vector store | src/memory/long_term.py |
| `exa-py` | Web search | src/tools/web_search.py |
| `fastapi` | HTTP API framework | api/app.py, api/routes/*.py |
| `uvicorn` | ASGI server | api/app.py |

## Dev Dependencies

- `pytest` - Test runner
- `httpx` - HTTP client for API tests
