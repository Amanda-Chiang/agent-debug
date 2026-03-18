# Agent Debugger — VSCode Extension Frontend: LLM Context Document

## 1. Project Purpose & Vision

**Agent Debugger** is a developer tool for observing, replaying, and debugging AI agent runs. Think of it as a time-travel debugger for LLM-powered agents — it records every step an agent takes (LLM calls, tool calls, state snapshots) and lets you:

- View the full execution timeline
- Pause and resume agents mid-run (human-in-the-loop)
- Replay a run from any past step (fork into a child run)
- Edit a message at a branch point and re-run from there
- Compare two runs side-by-side (parent vs. branch)

**The new frontend is a VSCode extension** replacing the current Next.js web app. The rationale:

- Developers already live in VSCode; an extension integrates into their existing workflow
- VSCode extensions can directly observe other extensions (like Claude Code), hooking into their events
- Native VSCode UI components (TreeView, WebviewPanel, StatusBar) provide a more IDE-native feel than a separate browser tab
- The extension can observe *any* agent that logs to the backend (Claude Code, custom agents, third-party tools)

---

## 2. Backend API (Source of Truth)

The backend is a FastAPI app running at `http://127.0.0.1:8000`. All extension features call these endpoints.

### 2.1 Endpoints

#### Health
```
GET /health
→ { "status": "ok" }
```

#### Tasks
```
POST /tasks
Body: { "prompt": string }
→ Task { id, prompt, created_at }

POST /tasks/{task_id}/runs
Body: { "max_steps": int (default 20), "max_retries": int (default 3) }
→ Run { id, task_id, status, started_at, ended_at, parent_run_id, forked_from_step_index }
```

#### Runs
```
GET /runs/{run_id}
→ Run { id, task_id, status, started_at, ended_at, parent_run_id, forked_from_step_index }

GET /runs/{run_id}/steps
→ Step[] sorted by step_index ascending
```

#### Human-in-the-loop
```
POST /runs/{run_id}/input
Body: { "message": string }
→ Run (updated, status becomes RUNNING then COMPLETED/WAITING/FAILED)
```

#### Replay & Branching
```
POST /runs/{run_id}/replay?from_step=K
→ Run (child run, copies steps 0..K from parent, continues fresh)

POST /runs/{run_id}/branch?from_step=K
Body: { "message": string }
→ Run (child run, applies STEP_OVERRIDE at K, continues fresh)
```

#### Tools
```
GET /tools
→ ToolSpec[] { name, description, input_schema }

POST /tools/{name}
Body: { ...tool args }
→ tool output

POST /runs/{run_id}/tools/{tool_name}
Body: { ...tool args }
→ tool output (with run context)
```

### 2.2 Data Schemas

#### Run
```typescript
interface Run {
  id: number
  task_id: number
  status: "CREATED" | "RUNNING" | "WAITING" | "COMPLETED" | "FAILED"
  started_at: string | null         // ISO datetime
  ended_at: string | null           // ISO datetime
  parent_run_id: number | null      // set if this is a fork/replay
  forked_from_step_index: number | null  // which step it forked from
}
```

#### Step
```typescript
interface Step {
  id: number
  run_id: number
  step_index: number   // monotonically increasing within a run (0, 2, 4, ...)
  kind: StepKind
  input_json: Record<string, any> | null
  output_json: Record<string, any> | null
  status: "OK" | "ERROR" | "RUNNING"
  created_at: string
}
```

#### StepKind (all possible values)
```typescript
type StepKind =
  // LLM instrumentation
  | "LLM_REQUEST"       // input_json: { messages, model, temperature, max_tokens, metadata }
  | "LLM_RESPONSE"      // output_json: { text, elapsed_ms }
  | "LLM_ERROR"         // output_json: { error: string }
  | "LLM_OUTPUT_ERROR"  // output_json: { error: string, raw: string }

  // Tool execution
  | "TOOL_DECISION"     // input_json: { tool_name, args }
  | "TOOL_CALL"         // input_json: { tool_name, args }
  | "TOOL_RESULT"       // output_json: { result: any }

  // Human-in-the-loop
  | "WAIT_FOR_USER"     // input_json: { message: string }
  | "USER_INPUT"        // input_json: { message: string }

  // State snapshots
  | "STATE_BASE"        // output_json: full AgentState
  | "STATE_DELTA"       // output_json: incremental delta

  // Lifecycle
  | "FINAL"             // output_json: { answer: string }
  | "ABORTED"           // output_json: { reason: "budget_exceeded" }
  | "STEP_OVERRIDE"     // input_json: { original, replacement } — branch divergence marker
```

#### AgentState (inside STATE_BASE output_json)
```typescript
interface AgentState {
  messages: Array<{ role: "system" | "user" | "assistant", content: string }>
  waiting: boolean
  budgets: {
    max_steps: number
    max_retries: number
    steps_used: number
    retries_used: number
  }
}
```

### 2.3 Run Status Lifecycle
```
CREATED → RUNNING → COMPLETED
                  → WAITING   (agent called wait_for_user)
                  → FAILED    (unhandled exception or budget exceeded)
WAITING → RUNNING → COMPLETED / WAITING / FAILED
```

---

## 3. Existing Frontend (Reference Implementation)

The current Next.js frontend lives at `frontend/` and shows the run timeline. Key patterns to carry over:

### 3.1 Run Detail Page (`frontend/app/run/[id]/page.tsx`)
- Fetches `GET /runs/{id}` and `GET /runs/{id}/steps`
- Displays: run ID, status badge, parent_run_id link (if forked), forked_from_step_index
- Maps steps → `<StepItem>` components

### 3.2 StepItem Component (`frontend/app/run/[id]/StepItem.tsx`)
- Shows: step_index, kind label, status badge, expandable `input_json`/`output_json` viewer
- For `WAIT_FOR_USER` steps: shows a branch button
  - Clicking opens a text input
  - Submit calls `POST /runs/{run_id}/branch?from_step={step_index}` with the edited message
  - On success, shows a link to the new child run
- Status badge colors: `OK` → green, `ERROR` → red, `RUNNING` → blue, default → gray

### 3.3 API Base URL
Currently hardcoded to `http://127.0.0.1:8000`. The extension should make this configurable via VSCode settings.

---

## 4. VSCode Extension Architecture

### 4.1 Extension Structure
```
vscode-extension/
├── package.json          # Extension manifest
├── tsconfig.json
├── src/
│   ├── extension.ts      # Activation entry point
│   ├── api/
│   │   └── client.ts     # HTTP client for backend API
│   ├── providers/
│   │   ├── RunsTreeProvider.ts   # Sidebar: list of runs
│   │   └── StepsTreeProvider.ts  # Sidebar: steps for a run
│   ├── panels/
│   │   └── RunDetailPanel.ts     # Webview panel: full run timeline
│   ├── observers/
│   │   ├── ClaudeCodeObserver.ts # Hook into Claude Code extension API
│   │   └── FileSystemObserver.ts # Watch for agent output files
│   ├── commands/
│   │   └── index.ts      # All registered commands
│   └── types.ts          # Shared TypeScript types (Run, Step, etc.)
```

### 4.2 VSCode Extension Manifest (`package.json`)

Key contributions:
```json
{
  "name": "agent-debugger",
  "displayName": "Agent Debugger",
  "publisher": "your-publisher-id",
  "activationEvents": ["onStartupFinished"],
  "main": "./out/extension.js",
  "contributes": {
    "viewsContainers": {
      "activitybar": [{
        "id": "agent-debugger",
        "title": "Agent Debugger",
        "icon": "resources/icon.svg"
      }]
    },
    "views": {
      "agent-debugger": [
        { "id": "agentDebugger.runs", "name": "Runs" },
        { "id": "agentDebugger.steps", "name": "Steps" }
      ]
    },
    "commands": [
      { "command": "agentDebugger.refresh", "title": "Refresh Runs" },
      { "command": "agentDebugger.openRun", "title": "Open Run Detail" },
      { "command": "agentDebugger.replayRun", "title": "Replay from Step" },
      { "command": "agentDebugger.branchRun", "title": "Branch from Step" },
      { "command": "agentDebugger.submitInput", "title": "Submit User Input" },
      { "command": "agentDebugger.createTask", "title": "New Agent Task" },
      { "command": "agentDebugger.startObserving", "title": "Start Observing Claude Code" }
    ],
    "configuration": {
      "properties": {
        "agentDebugger.backendUrl": {
          "type": "string",
          "default": "http://127.0.0.1:8000",
          "description": "Agent Debugger backend URL"
        },
        "agentDebugger.pollIntervalMs": {
          "type": "number",
          "default": 2000,
          "description": "How often to poll for run updates (ms)"
        },
        "agentDebugger.observeClaudeCode": {
          "type": "boolean",
          "default": true,
          "description": "Auto-observe Claude Code agent sessions"
        }
      }
    }
  }
}
```

### 4.3 Sidebar: RunsTreeProvider

Displays a tree of all recent runs grouped by task. Items show:
- Task prompt (truncated)
- Run ID + status (colored icon: green=COMPLETED, yellow=WAITING, blue=RUNNING, red=FAILED)
- Child runs indented under parent (for branched runs)

Click on a run → opens `RunDetailPanel` webview.

```typescript
// Key TreeItem structure
class RunTreeItem extends vscode.TreeItem {
  constructor(run: Run, task: Task) {
    super(`Run #${run.id}`, vscode.TreeItemCollapsibleState.None)
    this.description = run.status
    this.iconPath = statusIcon(run.status)
    this.command = { command: 'agentDebugger.openRun', arguments: [run.id] }
    this.contextValue = 'run'  // enables context menu items
  }
}
```

Auto-refreshes every `pollIntervalMs` when any run is RUNNING or WAITING.

### 4.4 Run Detail Panel (WebviewPanel)

Full-featured HTML/JS webview rendered inside VSCode. Mirrors the Next.js `/run/[id]` page.

**Layout:**
```
┌─────────────────────────────────────────────────────┐
│  Run #42 — COMPLETED  [Forked from Run #40 at step 6]│
│  Task: "Calculate compound interest..."              │
├─────────────────────────────────────────────────────┤
│ #0  LLM_REQUEST    [OK]  ▶ expand                   │
│ #2  LLM_RESPONSE   [OK]  ▶ expand  elapsed: 412ms   │
│ #4  TOOL_DECISION  [OK]  calculator({expr:"2+2"})   │
│ #6  TOOL_CALL      [OK]  ▶ expand                   │
│ #8  TOOL_RESULT    [OK]  value: 4                   │
│ #10 STATE_DELTA    [OK]  ▶ expand                   │
│ #12 WAIT_FOR_USER  [OK]  "Please confirm..."        │
│     [Branch from here ▶]  [Replay from here ▶]      │
│ #14 USER_INPUT     [OK]  "Yes, proceed"             │
│ #16 FINAL          [OK]  "The answer is 4"          │
└─────────────────────────────────────────────────────┘
```

**Interactive features:**
- Click any step row to expand `input_json` / `output_json` as formatted JSON
- **Branch button** on `WAIT_FOR_USER` steps: opens inline text input, calls `POST /runs/{id}/branch?from_step=K`
- **Replay button** on any step: calls `POST /runs/{id}/replay?from_step=K`
- **Submit Input** button shown when `run.status === "WAITING"`: calls `POST /runs/{id}/input`
- **State Snapshot toggle**: click `STATE_BASE`/`STATE_DELTA` steps to inspect full message history
- Color coding: LLM steps (blue), tool steps (purple), state steps (gray), lifecycle steps (green/red)

The webview communicates with the extension host via `vscode.postMessage` ↔ `webview.onDidReceiveMessage`.

### 4.5 StepsTreeProvider (Sidebar Alternative View)

Flat list of steps for the currently-selected run. Each step is a TreeItem:
- Label: `#${step_index} ${kind}`
- Description: status + key output field (e.g., elapsed_ms for LLM_RESPONSE, tool_name for TOOL_CALL)
- Icon: matches kind category
- Click → highlights corresponding step in RunDetailPanel

---

## 5. Agent Observation Strategy

### 5.1 Observing Claude Code

Claude Code is a VSCode extension (`anthropics.claude-code`). To observe it:

**Method A: VSCode Extension API**
```typescript
// In extension.ts activate()
const claudeCodeExt = vscode.extensions.getExtension('anthropics.claude-code')
if (claudeCodeExt) {
  const api = claudeCodeExt.exports  // Claude Code's public API (if exposed)
  // Hook into session events, tool calls, message events
}
```

Check what `claudeCodeExt.exports` exposes at runtime. If Claude Code exposes a public API with session events, subscribe to them and forward to the backend.

**Method B: File System Watching**
Claude Code writes conversation files to `~/.claude/projects/`. Watch these for changes:
```typescript
const watcher = vscode.workspace.createFileSystemWatcher(
  new vscode.RelativePattern(os.homedir(), '.claude/projects/**/*.md')
)
watcher.onDidChange(uri => parseAndForwardClaudeEvent(uri))
watcher.onDidCreate(uri => parseAndForwardClaudeEvent(uri))
```

**Method C: Terminal Output Monitoring**
Listen to VSCode terminal data events to capture Claude Code CLI output:
```typescript
vscode.window.onDidWriteTerminalData(event => {
  // Parse structured events from Claude Code terminal output
  parseClaudeTerminalOutput(event.data)
})
```

**Recommended: Backend Integration**
The cleanest approach is to configure the observed agent to call the Agent Debugger backend directly — run as a configured "run" through the same API. The extension then just displays those runs. Add a new step kind `OBSERVED_TOOL_CALL` or reuse existing kinds for externally-observed events.

### 5.2 Generic Agent Observation Interface

Define an `AgentObserver` interface for pluggable observer backends:
```typescript
interface AgentObserver {
  name: string
  isAvailable(): Promise<boolean>
  startSession(runId: number): Promise<void>
  onEvent(callback: (event: ObservedEvent) => void): void
  stopSession(): void
}

interface ObservedEvent {
  type: "tool_call" | "llm_request" | "llm_response" | "message"
  timestamp: string
  data: Record<string, any>
}
```

Implement `ClaudeCodeObserver`, `CustomAgentObserver` (polling-based), etc.

### 5.3 Real-time Updates

The backend has no WebSocket support yet — use polling:
- Poll `GET /runs/{run_id}/steps` every `pollIntervalMs` (default 2000ms)
- Stop polling when status is COMPLETED or FAILED
- Chain `setTimeout` calls rather than `setInterval` to avoid overlapping requests

Future: Add `GET /runs/{run_id}/events` SSE endpoint to backend for push-based updates.

---

## 6. Key Implementation Details

### 6.1 API Client (`src/api/client.ts`)
```typescript
export class AgentDebuggerClient {
  private baseUrl: string

  constructor() {
    this.baseUrl = vscode.workspace
      .getConfiguration('agentDebugger')
      .get('backendUrl', 'http://127.0.0.1:8000')
  }

  async getRun(runId: number): Promise<Run> { ... }
  async getSteps(runId: number): Promise<Step[]> { ... }
  async createTask(prompt: string): Promise<Task> { ... }
  async startRun(taskId: number, budgets?: Partial<Budgets>): Promise<Run> { ... }
  async submitInput(runId: number, message: string): Promise<Run> { ... }
  async replay(runId: number, fromStep: number): Promise<Run> { ... }
  async branch(runId: number, fromStep: number, message: string): Promise<Run> { ... }
}
```

### 6.2 State Management in Extension
No Redux/Zustand needed. Use VSCode's built-in patterns:
- `vscode.workspace.getConfiguration` for settings
- `TreeDataProvider` + `EventEmitter` for sidebar state
- `WebviewPanel.webview.postMessage` for view updates
- `ExtensionContext.globalState` for persistence (e.g., recent run IDs)

### 6.3 Webview HTML Template
The `RunDetailPanel` renders a self-contained HTML page. Key patterns:
- Use a Content Security Policy nonce for inline scripts
- Use `webview.asWebviewUri()` to reference local JS/CSS assets
- Post `{ type: 'update', run, steps }` messages from extension → webview to refresh data
- Receive `{ type: 'branch', stepIndex, message }` messages from webview → extension to trigger API calls

### 6.4 Step Grouping / Collapsing
Group consecutive steps by LLM turn for readability:
- **Turn N**: LLM_REQUEST + LLM_RESPONSE + (optionally TOOL_DECISION + TOOL_CALL + TOOL_RESULT)
- Collapse repeated STATE_DELTA steps by default (expand on click)

---

## 7. State Snapshot Architecture (for the UI)

When displaying `STATE_BASE` or `STATE_DELTA` steps, the UI should let users:
- View the full message history at that point in the run
- See how many steps/retries have been used vs. the budget
- Navigate to the STATE_BASE that anchors a given delta sequence

The backend reconstructs state via:
1. Find the latest `STATE_BASE` step at or before step K
2. Apply all subsequent `STATE_DELTA` steps up to K
3. Return the resulting `AgentState`

The UI can visualize this as a "state at step K" inspector — useful for understanding exactly what context the LLM had when it made a decision.

---

## 8. Run Lineage Visualization

When a run has `parent_run_id` set, show a lineage indicator:
```
Run #40 (original)
  └─ Run #42 (branch from step 6)
       └─ Run #45 (replay from step 3)
```

For a comparison view: load parent and child run steps side-by-side, highlight the divergence point at `forked_from_step_index`. Steps before the fork are dimmed (copied from parent); steps after are highlighted (fresh execution in child).

---

## 9. Backend Architecture Quick Reference

### File Locations
- `backend/agent.py` — agent loop, pause/resume, `run_tool_with_logging`
- `backend/main.py` — all FastAPI endpoints
- `backend/models.py` — SQLAlchemy: Task, Run, Step
- `backend/state_snapshots.py` — STATE_BASE/STATE_DELTA write + reconstruct
- `backend/steps.py` — `add_step`, `next_step_index`
- `backend/budgeted_steps.py` — `add_step_budgeted`, BudgetExceeded
- `backend/budgets.py` — Budgets dataclass
- `backend/llm/instrumented_llm.py` — LLM call + step logging
- `backend/tools/registry.py` — tool registry
- `backend/agent_schemas.py` — AgentAction Pydantic schema

### Database (PostgreSQL via Docker)
```
POSTGRES_USER=agent
POSTGRES_PASSWORD=agentpw
POSTGRES_DB=agentdb
Port: 5432
```

### Running the Backend
```bash
cd backend
uvicorn main:app --reload --port 8000
```

---

## 10. Implementation Phases

### Phase 1: Core Extension (MVP)
1. Extension scaffold (`yo code` or manual setup)
2. API client wrapping all existing endpoints
3. RunsTreeProvider — sidebar list of runs with status icons
4. RunDetailPanel webview — timeline display with expandable JSON
5. Poll-based auto-refresh for RUNNING/WAITING runs
6. User input submission for WAITING runs
7. Settings: `backendUrl`, `pollIntervalMs`

### Phase 2: Replay & Branching
1. Branch/Replay buttons on step rows in RunDetailPanel
2. Inline message editor for branch (mirrors current StepItem.tsx behavior)
3. Run lineage tree: child runs indented under parent in RunsTreeProvider
4. Side-by-side diff view for parent vs. branch runs

### Phase 3: Agent Observation
1. `ClaudeCodeObserver` — hook into Claude Code VSCode extension API
2. File system watcher for Claude Code project files (`~/.claude/projects/`)
3. Terminal output parser for structured agent events
4. `AgentObserver` abstraction for pluggable observers
5. Status bar item showing active observation session

### Phase 4: Polish
1. State snapshot inspector (full message history at any step)
2. Run comparison panel (diff two runs step by step)
3. Keyboard shortcuts for common actions
4. Notification toasts for COMPLETED/FAILED/WAITING transitions
5. Export run as JSON for sharing/debugging

---

## 11. Conventions & Constraints

- All backend calls use `fetch` (Node.js built-in in VSCode extension host context)
- No global mutable state — use VSCode's context/settings APIs
- Follow existing backend patterns; do not add new endpoints until the extension MVP is working
- The backend uses `step_index` values that increment by 2 (0, 2, 4, ...) — always use `step_index` as the canonical step identifier, not array position
- `forked_from_step_index` refers to a `step_index` value in the **parent** run's step list
- Status values are uppercase strings: `"CREATED"`, `"RUNNING"`, `"WAITING"`, `"COMPLETED"`, `"FAILED"`
- `input_json` and `output_json` can be `null` — always null-check before rendering
