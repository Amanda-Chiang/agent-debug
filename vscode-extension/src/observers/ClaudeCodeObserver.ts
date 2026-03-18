import * as vscode from 'vscode';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import { AgentDebuggerClient } from '../api/client';

/**
 * Watches ~/.claude/projects/ for JSONL session files written by Claude Code.
 * When a new session is detected, it creates a task + run in the backend so
 * the session appears in the sidebar alongside manually-started runs.
 *
 * Each JSONL line is expected to be a Claude Code event object. We map:
 *   { type: "assistant", message: { content: [...] } }  → LLM_RESPONSE
 *   { type: "tool_use", ... }                           → TOOL_CALL
 *   { type: "tool_result", ... }                        → TOOL_RESULT
 *   { type: "user", message: { content: [...] } }       → USER_INPUT
 *
 * If the JSONL format differs, events are stored as-is for inspection.
 */
export class ClaudeCodeObserver implements vscode.Disposable {
  private _watcher?: vscode.FileSystemWatcher;
  private _sessionRunMap = new Map<string, number>(); // filePath → run_id
  private _running = false;
  private readonly _sessionDir: string;

  private _onSessionDetectedEmitter = new vscode.EventEmitter<{ filePath: string; runId: number }>();
  readonly onSessionDetected = this._onSessionDetectedEmitter.event;

  constructor(private readonly client: AgentDebuggerClient) {
    this._sessionDir = path.join(os.homedir(), '.claude', 'projects');
  }

  isAvailable(): boolean {
    return fs.existsSync(this._sessionDir);
  }

  start(): void {
    if (this._running) { return; }
    if (!this.isAvailable()) {
      vscode.window.showInformationMessage(
        'Agent Debugger: Claude Code session directory not found at ~/.claude/projects/. ' +
        'Start Claude Code first, then try again.'
      );
      return;
    }

    // Watch for new or changed JSONL files anywhere under ~/.claude/projects/
    const pattern = new vscode.RelativePattern(
      vscode.Uri.file(this._sessionDir),
      '**/*.jsonl',
    );
    this._watcher = vscode.workspace.createFileSystemWatcher(pattern);
    this._watcher.onDidCreate(uri => this._handleFile(uri.fsPath));
    this._watcher.onDidChange(uri => this._handleFile(uri.fsPath));

    this._running = true;
    vscode.window.showInformationMessage(
      'Agent Debugger: Now observing Claude Code sessions in ~/.claude/projects/'
    );
  }

  stop(): void {
    this._watcher?.dispose();
    this._watcher = undefined;
    this._running = false;
  }

  dispose(): void {
    this.stop();
    this._onSessionDetectedEmitter.dispose();
  }

  private async _handleFile(filePath: string): Promise<void> {
    try {
      const runId = this._sessionRunMap.get(filePath) ?? await this._ensureRun(filePath);
      if (runId === null) { return; }
      // Future: parse and forward individual JSONL events as steps.
      // For now just refresh the sidebar so the run appears.
      this._onSessionDetectedEmitter.fire({ filePath, runId });
    } catch {
      // Ignore transient errors (file not ready yet, backend down, etc.)
    }
  }

  private async _ensureRun(filePath: string): Promise<number> {
    // Derive a readable task prompt from the file path
    const rel = path.relative(this._sessionDir, filePath);
    const prompt = `[Claude Code] ${rel}`;

    const task = await this.client.createTask(prompt);
    const result = await this.client.startRun(task.id);
    const runId = result.run_id;

    this._sessionRunMap.set(filePath, runId);
    this._onSessionDetectedEmitter.fire({ filePath, runId });
    return runId;
  }
}
