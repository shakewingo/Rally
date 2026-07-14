"""Rally backend package.

Flat by intent — a folder per concern would over-nest a 12-module app. This map
names each module's role so the memory-agent CORE stays easy to find; peripheral
modules are deliberately kept thin and out of the core's import path.

Core (the memory agent — the heart of Rally):
    agent.py        MemoryAgent facade: the single entry point the API talks to
    consolidate.py  reflection loops — fast (per-session patterns) + slow (concepts)
    sessions.py     episodic store: sessions + observations (append-only truth)
    models.py       shared data shapes + the closed vocabularies (Evidence, Status…)
    db.py           SQLite connection + schema init/migration
    ingest.py       text/video extraction into Observations

Infrastructure:
    qwen.py         the one seam for all LLM calls + prompt rendering
    config.py       env-backed settings

Peripheral (features around the core; each depends on core, never the reverse):
    beta.py         invite-code access gate (imported only by main.py)
    budget.py       daily token budget (metering seam used by qwen.py)
    translate.py    zh UI translation via Qwen-MT
    main.py         FastAPI app wiring it all together
"""
