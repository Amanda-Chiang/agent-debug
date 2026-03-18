# Agent Debugger — Full Project Context

## 1. Project Overview

**Project Name:** Agent Debugger\
**Type:** Full-stack AI infrastructure tool\
**Backend:** FastAPI + PostgreSQL + SQLAlchemy\
**Frontend:** Next.js (App Router) + Tailwind\
**LLM Provider:** OpenAI (Responses API)

### Core Idea

Build a production-style **agent orchestration and debugging system** that:

- Logs every LLM request and response
- Logs every tool decision and execution
- Enforces structured outputs
- Enforces runtime budgets
- Supports pause/resume (human-in-the-loop)
- Supports replay and branching
- Uses event-sourced state snapshots (base + delta)

This is not a toy chatbot. It is an **agent infrastructure system**.

---

# 2. Project Goals

## Technical Goals

- Implement structured agent control flow
- Implement tool abstraction layer
- Implement retry logic + validation
- Implement runtime guardrails (budgets)
- Implement human-in-the-loop pausing
- Implement replay from fork point
- Implement branching with divergence
- Implement delta-based state reconstruction
- Provide full observability via timeline UI

## Resume / Internship Goals

This project should demonstrate:

- Systems thinking
- Event sourcing concepts
- Backend architecture
- API design
- LLM orchestration
- State machines
- Production-level logging and failure handling
- Tool abstraction and extensibility
- Infrastructure-minded design

This aligns with:

- SWE internships
- AI infrastructure teams
- Product engineering roles in AI companies

---

# 3. Current Architecture

## Database Models

### Task

- id
- prompt
- created\_at

### Run

- id
- task\_id
- status (CREATED | RUNNING | WAITING | COMPLETED | FAILED)
- started\_at
- ended\_at

### Step

- id
- run\_id
- step\_index
- kind
- input\_json
- output\_json
- status
- created\_at

---

# 4. Implemented Features (Completed)

## Day 1–2: Environment & Database

- FastAPI setup
- PostgreSQL (Docker)
- SQLAlchemy models
- Tables auto-created on startup

## Day 3: Minimal Agent Loop

- Basic run creation
- Step persistence
- Ordered timeline

## Day 4–6: Frontend Timeline

- Fetch steps
- Render vertical timeline
- Expandable JSON
- Status badges
- Tailwind styling

## Day 8: Tool Abstraction

- Tool base interface
- Registry pattern
- Calculator tool
- Typed input validation
- TOOL\_CALL and TOOL\_RESULT logging

## Day 9: Structured LLM Outputs

- AgentAction Pydantic schema
- Strict JSON parsing
- Retry once on validation error
- LLM\_OUTPUT\_ERROR step logging

## Day 10: Budgets & Limits

- max\_steps
- max\_retries
- BudgetExceeded exception
- ABORTED step
- Run marked FAILED\

  ### **Day 11–12 — Pause for user input**
  ### **Steps**
  1. **DONE - Add step kinds**
     - `WAIT_FOR_USER`
     - `USER_INPUT`
     - `STATE_BASE` (new)
       - at run start
       - and then every M deltas (e.g., every 25), or every time payload grows too large
       - CURRENTLY only guranteed when you first pause, not yet “at run start” or “every N deltas” via a maybe\_snapshot helper
     - `STATE_DELTA` (new)
       - after each **meaningful event**:
         - after `LLM_RESPONSE` (append the model output to messages)
         - after `TOOL_RESULT` (append tool result to messages)
         - after `USER_INPUT` (append user input to messages)
       - State represented by:
         - `messages_append`: list of new messages since last snapshot
         - `budgets_delta`: increments (steps\_taken +1, retries\_taken +1)
         - `flags_delta`: waiting True/False
       - store only the *diff* needed to update state
       - CURRENT: not yet automatically written after every LLM\_RESPONSE or TOOL\_RESULT
  2. **DONE - Add Run state machine**
     - `RUNNING | WAITING | FAILED | COMPLETED`
  3. **Pause flow**
     - When agent wants input:
       - log `WAIT_FOR_USER`
       - set `run.status = "WAITING"`
       - log a `STATE_DELTA` that captures “waiting=True” (and any pending request)
       - return from `run_agent` cleanly
  4. **DONE - Resume endpoint**
     - `POST /runs/{id}/input`
       - validate run is `WAITING`
       - create `USER_INPUT` step (store input)
       - load latest `STATE_SNAPSHOT` (messages/state)
       - append the new user message
       - set run back to `RUNNING`
       - continue agent loop from there
  ### Success looks like (updated)
  - Agent pauses, snapshot exists, user input resumes from snapshot state (not reconstructed from steps)

## LLM Instrumentation

- LLM\_REQUEST step
- LLM\_RESPONSE step
- LLM\_ERROR step
- Latency tracking
- Metadata tagging (run\_id, step\_index)

---

# 5. Current Agent Flow

Agent loop does:

### **High-level picture**

The backend has a **single core loop** that runs an LLM-driven agent with budgets and logging. There are **two entry points**:

- run\_agent(db, run\_id, user\_prompt) — for a fresh run.

* resume\_agent\_from\_state(db, run\_id, state) — for resuming a WAITING run.

Both delegate to \_run\_loop, which is where the real action happens.

---

### **1️⃣ Fresh run: run\_agent**

agent.pyLines 172-187

def run\_agent(*db*: Session, *run\_id*: int, *user\_prompt*: str) -> None:

    budgets = Budgets(*max\_steps*=50, *max\_retries*=1)

    messages: List[dict] = [

        {"role": "system", "content": SYSTEM\_INSTRUCTIONS},

        {"role": "user", "content": user\_prompt},

    ]

    step\_index = next\_step\_index(db, run\_id)

    \_run\_loop(db, run\_id, messages, budgets, step\_index)

Flow:

1. Create a Budgets object (max\_steps=50, max\_retries=1).

1) Build the initial message list:

- System prompt with JSON schema instructions.

* User task prompt.

1. Compute the starting step\_index from the DB (usually 0).

1) Call \_run\_loop(...).

---

### **2️⃣ Resume run: resume\_agent\_from\_state**

agent.pyLines 189-199

def resume\_agent\_from\_state(*db*: Session, *run\_id*: int, *state*: AgentState) -> None:

    budgets = budgets\_from\_state(state)

    messages = list(state.get("messages") *or* [])

    step\_index = next\_step\_index(db, run\_id)

    \_run\_loop(db, run\_id, messages, budgets, step\_index)

Flow:

1. Rebuild Budgets from the reconstructed AgentState (budgets stored in snapshots).

1) Extract messages from state.

1. Get the **next** step\_index after all existing steps.

1) Call \_run\_loop(...) with that state.

The state itself is built from STATE\_BASE + STATE\_DELTA in reconstruct\_state\_for\_run:

state\_snapshots.pyLines 106-155

def reconstruct\_state\_for\_run(*db*: Session, *run\_id*: int) -> AgentState:

    *# load all STATE\_BASE/STATE\_DELTA steps, find latest STATE\_BASE,*

    *# apply all later STATE\_DELTA entries in order to get:*

    *# - messages*

    *# - waiting flag*

    *# - budgets (steps\_used/retries\_used)*

---

### **3️⃣ Core loop: \_run\_loop**

agent.pyLines 124-170

def \_run\_loop(

    *db*: Session,

    *run\_id*: int,

    *messages*: List[dict],

    *budgets*: Budgets,

    *step\_index*: int,

) -> None:

    def call\_llm\_with\_metadata(*msgs*: List[dict]) -> str:

        *return* call\_llm\_instrumented(

            *db*=db,

            *budgets*=budgets,

            *run\_id*=run\_id,

            *step\_index*=step\_index,

            *messages*=msgs,

            *metadata*={

                "run\_id": str(run\_id),

                "step\_index": str(step\_index),

            },

        )

    *while* True:

        action = get\_action\_with\_retry(

            db, run\_id, step\_index, messages, budgets, *call\_llm\_fn*=call\_llm\_with\_metadata

        )

        *# After calling the LLM, you logged 2 steps (REQUEST and RESPONSE/ERROR),*

        *# so advance step\_index by 2 to avoid collisions.*

        step\_index += 2

        *if* action.action == "final":

            add\_step\_budgeted(

                db,

                *budgets*=budgets,

                *run\_id*=run\_id,

                *step\_index*=step\_index,

                *kind*="FINAL",

                *output\_json*={"final": action.final},

                *status*="OK",

            )

            *return*

        *# action.action == "tool"*

        add\_step\_budgeted(

            db,

            *budgets*=budgets,

            *run\_id*=run\_id,

            *step\_index*=step\_index,

            *kind*="TOOL\_DECISION",

            *output\_json*={"tool": action.tool\_name, "args": action.args},

            *status*="OK",

        )

        step\_index += 1

        *# Special "tool" that pauses the run for human input.*

        *if* action.tool\_name == WAIT\_FOR\_USER\_TOOL\_NAME:

            \_pause\_for\_user(db, run\_id, messages, budgets)

        *# For now, other tools are only logged as TOOL\_DECISION; actual*

        *# TOOL\_CALL / TOOL\_RESULT etc. would be plugged in here.*

Step-by-step:

1. **LLM call with instrumentation**

- \_run\_loop wraps call\_llm\_instrumented in call\_llm\_with\_metadata.

* call\_llm\_instrumented logs:

- LLM\_REQUEST at step\_index

* LLM\_RESPONSE or LLM\_ERROR at step\_index + 1

- Both are written via add\_step\_budgeted, so budgets are updated.

1. **Parse + validate LLM output**

- get\_action\_with\_retry(...):

* Calls the provided call\_llm\_fn (instrumented LLM).

- Parses JSON into AgentAction.

* On parse error:

- Logs LLM\_OUTPUT\_ERROR step.

* Optionally retries once with a stricter prompt (respecting max\_retries).

- On second failure, raises BudgetExceeded.

1. **Advance step index**

- After each LLM call (and its response step), \_run\_loop does:

       step\_index += 2

* This keeps subsequent step indices from colliding with LLM\_REQUEST/LLM\_RESPONSE.

1. **Branch on agent action**

- If action.action == "final":

* Log a FINAL step at current step\_index.

- Return from \_run\_loop (run ends).

* If action.action == "tool":

- Log TOOL\_DECISION at current step\_index with tool\_name and args.

* Increment step\_index += 1.

- If tool\_name == "wait\_for\_user":

* Call \_pause\_for\_user(...) to transition into the waiting state.

- Otherwise (any other tool):

* Currently only the decision is recorded; you’d later wire in run\_tool\_with\_logging and subsequent message updates here.

---

### **4️⃣ Pause behavior: \_pause\_for\_user**

agent.pyLines 88-122

def \_pause\_for\_user(

    *db*: Session,

    *run\_id*: int,

    *messages*: List[dict],

    *budgets*: Budgets,

) -> None:

    *# WAIT\_FOR\_USER step*

    wait\_idx = next\_step\_index(db, run\_id)

    add\_step\_budgeted(... *kind*="WAIT\_FOR\_USER", ...)

    *# Ensure at least one STATE\_BASE exists*

    has\_base = (

        db.query(models.Step)

        .filter(models.Step.run\_id == run\_id, models.Step.kind == "STATE\_BASE")

        .first()

        is not None

    )

    *if* not has\_base:

        add\_state\_base\_step(

            db,

            budgets,

            *run\_id*=run\_id,

            *messages*=messages,

            *waiting*=False,

        )

    *# Write STATE\_DELTA: waiting=True + budgets*

    add\_state\_delta\_step(

        db,

        budgets,

        *run\_id*=run\_id,

        *messages\_appended*=None,

        *waiting*=True,

    )

    *raise* AgentPaused("Agent is waiting for user input")

Effects:

- Logs WAIT\_FOR\_USER as a step.

* If there isn’t already a STATE\_BASE for this run, it writes one capturing full messages, waiting=False, and budgets.

- Writes a STATE\_DELTA with:

* waiting=True

- current budgets.steps\_used / budgets.retries\_used.

* Raises AgentPaused, which is caught in create\_run or provide\_run\_input to set run.status = "WAITING".

---

### **5️⃣ Run status lifecycle**

In create\_run:

main.pyLines 53-60

*try*:

    run\_agent(db, run.id, task.prompt)

    run.status = "COMPLETED"

*except* AgentPaused:

    run.status = "WAITING"

*except* BudgetExceeded *as* e:

    run.status = "FAILED"

...

*finally*:

    *if* run.status in ("COMPLETED", "FAILED"):

        run.ended\_at = datetime.datetime.now()

    db.commit()

- New run starts as RUNNING.

* On normal finish: COMPLETED.

- On pause (WAIT\_FOR\_USER): WAITING.

* On budget exhaustion: FAILED.

On resume (/runs/{run\_id}/input), a very similar try/except around resume\_agent\_from\_state toggles between RUNNING, WAITING, COMPLETED, and FAILED.

---

### **6️⃣ Resume flow (POST /runs/{id}/input)**

main.pyLines 129-230

@app.post("/runs/{run\_id}/input")

def provide\_run\_input(...):

    *# 1) Validate run exists and is WAITING*

    *# 2) reconstruct\_state\_for\_run(db, run\_id) -> AgentState*

    *# 3) Append new user message to state.messages, set state["waiting"] = False*

    *# 4) Rebuild budgets\_from\_state(state)*

    *# 5) Log USER\_INPUT (with next step\_index)*

    *# 6) Log STATE\_DELTA with messages\_appended=[user\_message], waiting=False*

    *# 7) Sync budgets back into state["budgets"]*

    *# 8) Set run.status = "RUNNING"; commit*

    *# 9) Call resume\_agent\_from\_state(db, run\_id, state) and update status:*

    *#    - COMPLETED on normal finish*

    *#    - WAITING on AgentPaused*

    *#    - FAILED on BudgetExceeded (with ABORTED step)*

    *# 10) On final COMPLETED/FAILED, set ended\_at*

So the resume path is:

1. Use snapshots to rebuild the last state.

1) Treat the new HTTP payload as an additional "role": "user" message.

1. Log both the user input and the resulting delta in the event log.

1) Re-enter \_run\_loop with the updated messages + budgets.

---

### **7️⃣ Where STATE\_BASE / STATE\_DELTA are written today**

Right now, snapshots are used in **two places**:

- **On first pause** (\_pause\_for\_user):

* Ensure STATE\_BASE exists.

- Write STATE\_DELTA(waiting=True, budgets).

* **On resume input** (provide\_run\_input):

- Write USER\_INPUT step.

* Write STATE\_DELTA(messages\_appended=[user\_message], waiting=False, budgets).

They are **not yet automatically written after every LLM\_RESPONSE / TOOL\_RESULT**; that’s the next step if you want full coverage per your outline (via a maybe\_snapshot helper and hooking it into those events).

Budgets enforce:

- max\_steps
- max\_retries

---

# 6. Week 3 — Replay & Branching

## Replay from Step N

### **Steps**

1. **Add Run lineage fields**
   - `parent_run_id`
   - `forked_from_step_index`
   - (optional but helpful) `fork_mode = "RERUN_FROM_FORK"`
2. **Add endpoint**
   - `POST /runs/{id}/replay?from_step=K`
3. **Load state at K using base+delta**
   - Find latest `STATE_BASE` at or before step K
   - Collect all `STATE_DELTA` steps after that base up to step K
   - Apply deltas in order to reconstruct:
     - messages
     - budgets counters (if you store them)
     - agent flags (waiting, etc.)
4. Resume the agent loop in the child run
   - fresh LLM calls starting *after* K (“rerun from fork point”)

### Success looks like (updated)

- New run appears with shared steps up to K, then diverges via fresh LLM/tool calls using base+delta state
- ✅ Success = replay works even when you don’t store full messages every time.

Endpoint:
POST /runs/{id}/replay?from\_step=K

Replay logic:

- Create child run
- Copy steps 0..K
- Load latest STATE\_BASE ≤ K
- Apply STATE\_DELTA up to K
- Resume agent loop

## Branching

- Allow editing step outputs
- Store override
- Apply override before replay
- Two runs diverge after fork

### **Steps**

1. **Add “override” concept**
   1. Store edits as either:
   - `STEP_OVERRIDE` (what you already planned), AND/OR
   - `STATE_DELTA_OVERRIDE` (more aligned with delta approach)
2. **UI allows editing**
   - Edit either:
     - a `USER_INPUT` step content, or
     - a `TOOL_RESULT` output, or
3. **Branch execution uses snapshot + overrides**
   - reconstruct state at K (base + deltas)
   - apply override patch on top of reconstructed state
   - resume agent loop

### Success looks like (updated)

- Two runs diverge **because snapshot state differs**, not because you re-derived history

### **Day 18–20 — UX polish**

### **Steps**

Add UI features that make this feel production-grade:

1. Show run lineage
   - “Forked from run X at step K”
2. Snapshot visibility (debug-only toggle)
   - Hide `STATE_BASE` and `STATE_DELTA` by default (toggle “show internals”)
   - Show fork metadata (“forked from run X at step K”)
   - Run comparison: highlight first divergence
3. Compare runs (small but high impact)
   - side-by-side step list
   - highlight first divergence after K

---

# 9. Week 4 — Production Hardening

- Unit tests for:

  - Schema validation
  - Replay correctness
  - Delta reconstruction

- GitHub Actions CI

- Tool allowlist

- Input size limits

- Deployment

- Architecture diagram

- Demo GIF

### **Day 22 — Tests**

Add unit/integration tests for:

1. **Delta application test**
   - base + deltas reconstruct exact messages
2. **Replay-from-K test**
   - state reconstructed at K matches expected
3. **Branch-with-override test**
   - applying override produces different next action

### **Day 23 — CI**

- GitHub Actions:
  - backend tests
  - frontend build

### **Day 24 — Safety**

Because deltas can leak data over time:

- redaction on both base and delta payloads
- size limits on delta entries
- periodic base snapshots to cap reconstruction time
- truncation strategy for messages (“keep last N turns”)

### **Day 25–26 — Deploy (optional)**

- Render / [Fly.io](http://Fly.io) / AWS

### **Day 27–30 — README + demo**

README sections:

- Why agent debugging matters
- Architecture diagram
- Failure story
- Replay demo GIF

---

# 10. Learning Objectives

This project develops:

- Backend API design
- State machines
- Event sourcing patterns
- LLM orchestration
- Observability engineering
- Tool abstraction design
- Error handling and retries
- Runtime guardrails
- Full-stack integration

---

# 11. Expectations for Future Code Prompts

When requesting code:

- Must be production-oriented
- Must preserve existing architecture
- Must integrate with budgets
- Must integrate with instrumented LLM
- Must use SQLAlchemy models
- Must not introduce global state
- Must clearly specify file placement
- Must avoid pseudocode
- Must explain design tradeoffs briefly

---

# 12. Current Status

The system currently:

- Calls OpenAI Responses API
- Logs all LLM interactions
- Logs tool calls
- Enforces budgets
- Fails gracefully
- Displays timeline in UI
- Logs base and delta steps



---

# End of Context File

This file is intended to provide complete architectural and strategic context for continuing development in a new LLM thread.

