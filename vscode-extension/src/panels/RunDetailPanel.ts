import * as vscode from 'vscode';
import { AgentDebuggerClient } from '../api/client';
import { Run, Step } from '../types';

const KIND_COLORS: Record<string, string> = {
  LLM_REQUEST: '#6b9df0',
  LLM_RESPONSE: '#6b9df0',
  LLM_ERROR: '#bf616a',
  LLM_OUTPUT_ERROR: '#bf616a',
  TOOL_DECISION: '#b48ead',
  TOOL_CALL: '#b48ead',
  TOOL_RESULT: '#b48ead',
  WAIT_FOR_USER: '#ebcb8b',
  USER_INPUT: '#ebcb8b',
  STATE_BASE: '#4c566a',
  STATE_DELTA: '#4c566a',
  FINAL: '#a3be8c',
  ABORTED: '#bf616a',
  STEP_OVERRIDE: '#d08770',
};

export class RunDetailPanel {
  private static readonly _panels = new Map<number, RunDetailPanel>();
  private static _context: vscode.ExtensionContext;
  private static _client: AgentDebuggerClient;

  private readonly _panel: vscode.WebviewPanel;
  private _pollTimer?: ReturnType<typeof setTimeout>;
  private _disposed = false;

  static init(context: vscode.ExtensionContext, client: AgentDebuggerClient): void {
    RunDetailPanel._context = context;
    RunDetailPanel._client = client;
  }

  static createOrShow(runId: number): void {
    const existing = RunDetailPanel._panels.get(runId);
    if (existing) {
      existing._panel.reveal(vscode.ViewColumn.One);
      return;
    }
    new RunDetailPanel(runId);
  }

  private constructor(private readonly _runId: number) {
    this._panel = vscode.window.createWebviewPanel(
      'agentDebugger.run',
      `Run #${_runId}`,
      vscode.ViewColumn.One,
      {
        enableScripts: true,
        retainContextWhenHidden: true,
      },
    );

    RunDetailPanel._panels.set(_runId, this);

    this._panel.onDidDispose(
      () => this._dispose(),
      null,
      RunDetailPanel._context.subscriptions,
    );

    this._panel.webview.onDidReceiveMessage(
      (msg) => this._handleMessage(msg),
      null,
      RunDetailPanel._context.subscriptions,
    );

    this._panel.webview.html = this._getHtml();
    this._startPolling();
  }

  private _dispose(): void {
    if (this._disposed) { return; }
    this._disposed = true;
    if (this._pollTimer) { clearTimeout(this._pollTimer); }
    RunDetailPanel._panels.delete(this._runId);
  }

  private _startPolling(): void {
    const poll = async () => {
      if (this._disposed) { return; }
      try {
        const [run, steps] = await Promise.all([
          RunDetailPanel._client.getRun(this._runId),
          RunDetailPanel._client.getSteps(this._runId),
        ]);
        if (!this._disposed) {
          this._panel.title = `Run #${this._runId} — ${run.status}`;
          this._panel.webview.postMessage({ type: 'update', run, steps });
        }
        if (run.status === 'RUNNING' || run.status === 'WAITING') {
          this._schedulePoll(poll);
        }
      } catch {
        // Backend unreachable — retry
        this._schedulePoll(poll);
      }
    };
    poll();
  }

  private _schedulePoll(fn: () => void): void {
    if (this._disposed) { return; }
    const ms = vscode.workspace
      .getConfiguration('agentDebugger')
      .get<number>('pollIntervalMs', 2000);
    this._pollTimer = setTimeout(fn, ms);
  }

  private async _handleMessage(msg: {
    type: string;
    runId?: number;
    stepIndex?: number;
    messageIndex?: number;
    newContent?: string;
    message?: string;
  }): Promise<void> {
    const client = RunDetailPanel._client;
    try {
      if (msg.type === 'replay' && msg.runId !== undefined && msg.stepIndex !== undefined) {
        const result = await client.replay(msg.runId, msg.stepIndex);
        RunDetailPanel.createOrShow(result.child_run_id);
        RunDetailPanel._panels.get(this._runId)?.refresh();

      } else if (
        msg.type === 'branch' &&
        msg.runId !== undefined &&
        msg.stepIndex !== undefined &&
        msg.messageIndex !== undefined &&
        msg.newContent !== undefined
      ) {
        const result = await client.branch(msg.runId, msg.stepIndex, msg.messageIndex, msg.newContent);
        RunDetailPanel.createOrShow(result.child_run_id);
        RunDetailPanel._panels.get(this._runId)?.refresh();

      } else if (msg.type === 'submitInput' && msg.runId !== undefined && msg.message !== undefined) {
        await client.submitInput(msg.runId, msg.message);
        this.refresh();

      } else if (msg.type === 'openRun' && msg.runId !== undefined) {
        RunDetailPanel.createOrShow(msg.runId);
      }
    } catch (err) {
      vscode.window.showErrorMessage(`Agent Debugger: ${String(err)}`);
    }
  }

  refresh(): void {
    if (this._pollTimer) { clearTimeout(this._pollTimer); }
    this._startPolling();
  }

  private _getHtml(): string {
    const nonce = getNonce();
    const kindColorsJson = JSON.stringify(KIND_COLORS);

    return `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta http-equiv="Content-Security-Policy"
  content="default-src 'none'; style-src 'nonce-${nonce}'; script-src 'nonce-${nonce}';">
<style nonce="${nonce}">
  * { box-sizing: border-box; margin: 0; padding: 0; }

  body {
    font-family: var(--vscode-font-family);
    font-size: var(--vscode-font-size);
    color: var(--vscode-editor-foreground);
    background: var(--vscode-editor-background);
    display: flex;
    flex-direction: column;
    height: 100vh;
    overflow: hidden;
  }

  #header {
    padding: 12px 16px 8px;
    border-bottom: 1px solid var(--vscode-panel-border);
    flex-shrink: 0;
  }
  #header h1 { font-size: 14px; font-weight: 600; margin-bottom: 4px; }
  #header .meta { font-size: 12px; color: var(--vscode-descriptionForeground); }
  #header .fork-link {
    cursor: pointer;
    text-decoration: underline;
    color: var(--vscode-textLink-foreground);
  }

  #steps-container {
    flex: 1;
    overflow-y: auto;
    padding: 8px 0;
  }

  .step {
    border-bottom: 1px solid var(--vscode-panel-border);
    padding: 6px 16px;
  }
  .step:hover { background: var(--vscode-list-hoverBackground); }

  .step-header {
    display: flex;
    align-items: center;
    gap: 8px;
    cursor: pointer;
    user-select: none;
  }
  .step-index {
    font-size: 11px;
    color: var(--vscode-descriptionForeground);
    min-width: 32px;
  }
  .step-kind {
    font-size: 12px;
    font-weight: 600;
    padding: 1px 6px;
    border-radius: 3px;
    background: rgba(255,255,255,0.06);
  }
  .step-status {
    font-size: 11px;
    padding: 1px 5px;
    border-radius: 10px;
  }
  .status-OK { background: rgba(163,190,140,0.2); color: #a3be8c; }
  .status-ERROR { background: rgba(191,97,106,0.2); color: #bf616a; }
  .status-RUNNING { background: rgba(107,157,240,0.2); color: #6b9df0; }

  .step-extra {
    font-size: 11px;
    color: var(--vscode-descriptionForeground);
    margin-left: auto;
  }
  .step-actions {
    display: flex;
    gap: 6px;
    margin-left: auto;
  }
  .btn {
    font-size: 11px;
    padding: 2px 8px;
    border-radius: 3px;
    cursor: pointer;
    border: 1px solid transparent;
    background: transparent;
    color: var(--vscode-button-secondaryForeground, var(--vscode-editor-foreground));
  }
  .btn:hover { background: var(--vscode-button-secondaryHoverBackground); }
  .btn-replay { border-color: #6b9df0; color: #6b9df0; }
  .btn-branch { border-color: #b48ead; color: #b48ead; }

  .step-body {
    display: none;
    margin-top: 6px;
    padding: 8px;
    background: var(--vscode-textCodeBlock-background, rgba(255,255,255,0.04));
    border-radius: 4px;
    font-family: var(--vscode-editor-font-family);
    font-size: 11px;
    overflow-x: auto;
    white-space: pre;
    max-height: 400px;
    overflow-y: auto;
  }
  .step-body.open { display: block; }

  .branch-editor {
    display: none;
    margin-top: 8px;
    padding: 8px;
    background: rgba(180,142,173,0.08);
    border: 1px solid rgba(180,142,173,0.3);
    border-radius: 4px;
  }
  .branch-editor.open { display: block; }
  .branch-editor p { font-size: 11px; color: var(--vscode-descriptionForeground); margin-bottom: 6px; }
  .branch-editor textarea {
    width: 100%;
    min-height: 80px;
    background: var(--vscode-input-background);
    color: var(--vscode-input-foreground);
    border: 1px solid var(--vscode-input-border);
    border-radius: 3px;
    padding: 6px;
    font-family: var(--vscode-editor-font-family);
    font-size: 12px;
    resize: vertical;
  }
  .branch-editor .btn-row { display: flex; gap: 6px; margin-top: 6px; }
  .btn-primary {
    background: var(--vscode-button-background);
    color: var(--vscode-button-foreground);
    border: none;
    padding: 4px 12px;
    border-radius: 3px;
    cursor: pointer;
    font-size: 12px;
  }
  .btn-primary:hover { background: var(--vscode-button-hoverBackground); }
  .btn-cancel {
    background: transparent;
    color: var(--vscode-descriptionForeground);
    border: 1px solid var(--vscode-panel-border);
    padding: 4px 12px;
    border-radius: 3px;
    cursor: pointer;
    font-size: 12px;
  }
  .branch-error { color: #bf616a; font-size: 11px; margin-top: 4px; }
  .branch-child-link {
    font-size: 11px;
    margin-top: 4px;
    color: #b48ead;
    cursor: pointer;
    text-decoration: underline;
  }

  #input-bar {
    flex-shrink: 0;
    padding: 10px 16px;
    border-top: 2px solid #ebcb8b;
    background: rgba(235,203,139,0.06);
    display: none;
  }
  #input-bar.visible { display: block; }
  #input-bar p { font-size: 12px; color: #ebcb8b; margin-bottom: 6px; font-weight: 600; }
  #input-bar textarea {
    width: 100%;
    min-height: 60px;
    background: var(--vscode-input-background);
    color: var(--vscode-input-foreground);
    border: 1px solid #ebcb8b;
    border-radius: 3px;
    padding: 6px;
    font-family: var(--vscode-editor-font-family);
    font-size: 12px;
    resize: vertical;
  }
  #input-bar .btn-row { display: flex; gap: 6px; margin-top: 6px; }
  #submit-input-btn {
    background: #ebcb8b;
    color: #2e3440;
    border: none;
    padding: 4px 16px;
    border-radius: 3px;
    cursor: pointer;
    font-size: 12px;
    font-weight: 600;
  }
  #submit-input-btn:hover { background: #d8b97a; }
  #submit-input-btn:disabled { opacity: 0.5; cursor: default; }

  .spinner { animation: spin 1s linear infinite; display: inline-block; }
  @keyframes spin { 0% { transform: rotate(0deg); } 100% { transform: rotate(360deg); } }

  /* ── Replay diff overlay ── */
  #replay-overlay {
    display: none;
    position: fixed;
    inset: 0;
    background: rgba(0,0,0,0.55);
    z-index: 100;
    overflow-y: auto;
    padding: 32px 16px;
    align-items: flex-start;
    justify-content: center;
  }
  #replay-overlay.open { display: flex; }
  #replay-modal {
    background: var(--vscode-editor-background);
    border: 1px solid var(--vscode-panel-border);
    border-radius: 6px;
    padding: 20px;
    width: 100%;
    max-width: 560px;
  }
  #replay-modal h2 { font-size: 14px; font-weight: 600; margin-bottom: 4px; }
  #replay-modal .modal-desc {
    font-size: 12px;
    color: var(--vscode-descriptionForeground);
    margin-bottom: 14px;
  }
  .diff-section-label {
    font-size: 11px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    padding: 6px 0 3px;
  }
  .diff-kept-label { color: #a3be8c; }
  .diff-drop-label { color: #bf616a; }
  .diff-step {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 3px 8px;
    border-radius: 3px;
    font-size: 12px;
    margin-bottom: 2px;
  }
  .diff-step-kept {
    background: rgba(163,190,140,0.08);
    border-left: 3px solid #a3be8c;
  }
  .diff-step-kept.fork-point {
    background: rgba(163,190,140,0.18);
    border-left: 3px solid #a3be8c;
    font-weight: 600;
  }
  .diff-step-drop {
    background: rgba(191,97,106,0.08);
    border-left: 3px solid #bf616a;
  }
  .diff-sign { font-weight: 700; min-width: 12px; font-family: monospace; }
  .diff-sign-kept { color: #a3be8c; }
  .diff-sign-drop { color: #bf616a; }
  .diff-step-idx { font-size: 11px; color: var(--vscode-descriptionForeground); min-width: 28px; }
  .diff-fork-tag { font-size: 10px; color: #a3be8c; margin-left: 4px; }
  .diff-empty { font-size: 12px; color: var(--vscode-descriptionForeground); padding: 3px 8px; }
  #replay-modal hr { border: none; border-top: 1px solid var(--vscode-panel-border); margin: 10px 0; }
</style>
</head>
<body>
<div id="header">
  <h1 id="run-title">Loading…</h1>
  <div class="meta" id="run-meta"></div>
</div>
<div id="steps-container"></div>
<div id="input-bar">
  <p>⏸ Agent is waiting for your input</p>
  <textarea id="user-input-text" placeholder="Type your response…"></textarea>
  <div class="btn-row">
    <button id="submit-input-btn" class="btn-primary">Submit</button>
  </div>
</div>

<div id="replay-overlay">
  <div id="replay-modal">
    <h2>Replay Preview</h2>
    <p class="modal-desc">Steps with a green border will be kept. Steps with a red border will be re-run from the fork point.</p>
    <div id="replay-diff-content"></div>
    <hr>
    <div class="btn-row">
      <button class="btn-primary" data-action="confirm-replay">Confirm Replay</button>
      <button class="btn-cancel" data-action="cancel-replay">Cancel</button>
    </div>
  </div>
</div>

<script nonce="${nonce}">
(function() {
  const vscode = acquireVsCodeApi();
  const KIND_COLORS = ${kindColorsJson};

  let currentRun = null;
  let currentSteps = [];
  let pendingReplay = null; // { runId, stepIndex }

  // ── Message from extension host ──────────────────────────────────────────
  window.addEventListener('message', (event) => {
    const msg = event.data;
    if (msg.type === 'update') {
      currentRun = msg.run;
      currentSteps = msg.steps;
      renderHeader(msg.run);
      renderSteps(msg.run, msg.steps);
      renderInputBar(msg.run);
    }
  });

  // ── Header ────────────────────────────────────────────────────────────────
  function renderHeader(run) {
    document.getElementById('run-title').textContent =
      'Run #' + run.id + ' — ' + run.status;
    const meta = [];
    if (run.parent_run_id) {
      meta.push(
        'Forked from <span class="fork-link" data-action="open-run" data-run-id="' +
        run.parent_run_id + '">Run #' + run.parent_run_id +
        '</span> at step ' + run.forked_from_step_index
      );
    }
    if (run.started_at) {
      meta.push('Started: ' + new Date(run.started_at).toLocaleString());
    }
    document.getElementById('run-meta').innerHTML = meta.join(' &nbsp;·&nbsp; ');
  }

  // ── Steps ─────────────────────────────────────────────────────────────────
  function renderSteps(run, steps) {
    const container = document.getElementById('steps-container');
    const openBodies = new Set();
    const openBranches = new Set();
    container.querySelectorAll('.step-body.open').forEach(el => openBodies.add(el.dataset.idx));
    container.querySelectorAll('.branch-editor.open').forEach(el => openBranches.add(el.dataset.idx));

    container.innerHTML = steps.map(step => renderStep(run, step)).join('');

    openBodies.forEach(idx => {
      const el = container.querySelector('.step-body[data-idx="' + idx + '"]');
      if (el) { el.classList.add('open'); }
    });
    openBranches.forEach(idx => {
      const el = container.querySelector('.branch-editor[data-idx="' + idx + '"]');
      if (el) { el.classList.add('open'); }
    });
  }

  function renderStep(run, step) {
    const color = KIND_COLORS[step.kind] || '#d8dee9';
    const statusCls = 'status-' + step.status;

    let extra = '';
    if (step.kind === 'LLM_RESPONSE' && step.output_json && step.output_json.elapsed_ms != null) {
      extra = step.output_json.elapsed_ms + 'ms';
    } else if ((step.kind === 'TOOL_CALL' || step.kind === 'TOOL_DECISION') && step.input_json) {
      extra = step.input_json.tool_name || step.input_json.tool || '';
    } else if (step.kind === 'FINAL' && step.output_json) {
      extra = String(step.output_json.answer || step.output_json.final || '').slice(0, 60);
    } else if ((step.kind === 'WAIT_FOR_USER' || step.kind === 'USER_INPUT') && step.input_json) {
      extra = '"' + String(step.input_json.message || '').slice(0, 50) + '"';
    }

    const canBranch = step.kind === 'USER_INPUT' &&
      step.output_json && typeof step.output_json.message_index === 'number';
    const messageIndex = canBranch ? step.output_json.message_index : 0;
    const branchContent = canBranch && step.input_json ? (step.input_json.message || '') : '';
    const jsonPayload = JSON.stringify({ input: step.input_json, output: step.output_json }, null, 2);

    return \`
      <div class="step" id="step-\${step.step_index}">
        <div class="step-header" data-action="toggle-body" data-idx="\${step.step_index}">
          <span class="step-index">#\${step.step_index}</span>
          <span class="step-kind" style="color:\${color}">\${step.kind}</span>
          <span class="step-status \${statusCls}">\${step.status}</span>
          \${extra ? \`<span class="step-extra">\${esc(extra)}</span>\` : ''}
          <div class="step-actions">
            <button class="btn btn-replay"
              data-action="replay"
              data-run-id="\${run.id}"
              data-step-index="\${step.step_index}">Replay</button>
            \${canBranch ? \`<button class="btn btn-branch"
              data-action="toggle-branch"
              data-idx="\${step.step_index}">Branch</button>\` : ''}
          </div>
        </div>
        <div class="step-body" data-idx="\${step.step_index}">\${esc(jsonPayload)}</div>
        \${canBranch ? \`
        <div class="branch-editor" data-idx="\${step.step_index}">
          <p>Edit message and branch from step \${step.step_index}:</p>
          <textarea class="branch-textarea" data-idx="\${step.step_index}">\${esc(branchContent)}</textarea>
          <div class="btn-row">
            <button class="btn-primary"
              data-action="submit-branch"
              data-run-id="\${run.id}"
              data-step-index="\${step.step_index}"
              data-message-index="\${messageIndex}">Branch</button>
            <button class="btn-cancel"
              data-action="toggle-branch"
              data-idx="\${step.step_index}">Cancel</button>
          </div>
          <div class="branch-error" id="branch-err-\${step.step_index}"></div>
        </div>\` : ''}
      </div>
    \`;
  }

  // ── Input bar ─────────────────────────────────────────────────────────────
  function renderInputBar(run) {
    const bar = document.getElementById('input-bar');
    if (run.status === 'WAITING') {
      bar.classList.add('visible');
    } else {
      bar.classList.remove('visible');
      document.getElementById('user-input-text').value = '';
    }
  }

  document.getElementById('submit-input-btn').addEventListener('click', () => {
    if (!currentRun) { return; }
    const message = document.getElementById('user-input-text').value.trim();
    if (!message) { return; }
    document.getElementById('submit-input-btn').disabled = true;
    vscode.postMessage({ type: 'submitInput', runId: currentRun.id, message });
    document.getElementById('user-input-text').value = '';
    document.getElementById('submit-input-btn').disabled = false;
  });

  // ── Delegated click handler (replaces all onclick attributes) ─────────────
  document.addEventListener('click', (e) => {
    // Walk up to find the element with data-action
    let target = e.target;
    while (target && target !== document) {
      const action = target.dataset && target.dataset.action;
      if (action) {
        e.stopPropagation();
        handleAction(action, target);
        return;
      }
      target = target.parentElement;
    }
  });

  function handleAction(action, el) {
    if (action === 'toggle-body') {
      const idx = el.dataset.idx;
      const body = document.querySelector('.step-body[data-idx="' + idx + '"]');
      if (body) { body.classList.toggle('open'); }

    } else if (action === 'toggle-branch') {
      const idx = el.dataset.idx;
      const editor = document.querySelector('.branch-editor[data-idx="' + idx + '"]');
      if (editor) { editor.classList.toggle('open'); }

    } else if (action === 'replay') {
      const runId = parseInt(el.dataset.runId, 10);
      const stepIndex = parseInt(el.dataset.stepIndex, 10);
      showReplayPreview(runId, stepIndex);

    } else if (action === 'confirm-replay') {
      if (pendingReplay) {
        vscode.postMessage({ type: 'replay', runId: pendingReplay.runId, stepIndex: pendingReplay.stepIndex });
        closeReplayOverlay();
      }

    } else if (action === 'cancel-replay') {
      closeReplayOverlay();

    } else if (action === 'submit-branch') {
      const runId = parseInt(el.dataset.runId, 10);
      const stepIndex = parseInt(el.dataset.stepIndex, 10);
      const messageIndex = parseInt(el.dataset.messageIndex, 10);
      const textarea = document.querySelector('.branch-textarea[data-idx="' + stepIndex + '"]');
      if (!textarea) { return; }
      const errEl = document.getElementById('branch-err-' + stepIndex);
      if (errEl) { errEl.textContent = ''; }
      vscode.postMessage({ type: 'branch', runId, stepIndex, messageIndex, newContent: textarea.value });

    } else if (action === 'open-run') {
      const runId = parseInt(el.dataset.runId, 10);
      vscode.postMessage({ type: 'openRun', runId });
    }
  }

  function showReplayPreview(runId, stepIndex) {
    pendingReplay = { runId, stepIndex };
    const kept    = currentSteps.filter(s => s.step_index <= stepIndex);
    const dropped = currentSteps.filter(s => s.step_index > stepIndex);

    const keptRows = kept.length
      ? kept.map((s, i) => {
          const isFork = i === kept.length - 1;
          return \`<div class="diff-step diff-step-kept\${isFork ? ' fork-point' : ''}">
            <span class="diff-sign diff-sign-kept">+</span>
            <span class="diff-step-idx">#\${s.step_index}</span>
            <span class="diff-step-kind" style="color:\${KIND_COLORS[s.kind]||'#d8dee9'}">\${s.kind}</span>
            \${isFork ? '<span class="diff-fork-tag">← fork point</span>' : ''}
          </div>\`;
        }).join('')
      : '<div class="diff-empty">No prior steps — will start fresh.</div>';

    const dropRows = dropped.length
      ? dropped.map(s => \`<div class="diff-step diff-step-drop">
          <span class="diff-sign diff-sign-drop">−</span>
          <span class="diff-step-idx">#\${s.step_index}</span>
          <span class="diff-step-kind" style="color:\${KIND_COLORS[s.kind]||'#d8dee9'}">\${s.kind}</span>
        </div>\`).join('')
      : '<div class="diff-empty">No steps after fork point.</div>';

    const keptCount = kept.length;
    const dropCount = dropped.length;
    document.getElementById('replay-diff-content').innerHTML =
      \`<div class="diff-section-label diff-kept-label">↓ Kept (\${keptCount} step\${keptCount!==1?'s':''})</div>\${keptRows}\` +
      \`<div class="diff-section-label diff-drop-label" style="margin-top:8px">↺ Will re-run (\${dropCount} step\${dropCount!==1?'s':''})</div>\${dropRows}\`;

    document.getElementById('replay-overlay').classList.add('open');
  }

  function closeReplayOverlay() {
    pendingReplay = null;
    document.getElementById('replay-overlay').classList.remove('open');
  }

  function esc(str) {
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }
})();
</script>
</body>
</html>`;
  }
}

function getNonce(): string {
  let text = '';
  const possible = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789';
  for (let i = 0; i < 32; i++) {
    text += possible.charAt(Math.floor(Math.random() * possible.length));
  }
  return text;
}
