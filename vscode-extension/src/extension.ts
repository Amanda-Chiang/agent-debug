import * as vscode from 'vscode';
import { AgentDebuggerClient } from './api/client';
import { RunsTreeProvider } from './providers/RunsTreeProvider';
import { RunDetailPanel } from './panels/RunDetailPanel';
import { ClaudeCodeObserver } from './observers/ClaudeCodeObserver';
import { registerCommands } from './commands/index';

export function activate(context: vscode.ExtensionContext): void {
  const client = new AgentDebuggerClient();

  // Wire the static context/client into RunDetailPanel once
  RunDetailPanel.init(context, client);

  // Sidebar tree
  const treeProvider = new RunsTreeProvider(client);
  const treeView = vscode.window.createTreeView('agentDebugger.runs', {
    treeDataProvider: treeProvider,
    showCollapseAll: true,
  });
  context.subscriptions.push(treeView, treeProvider);

  // Claude Code observer
  const observer = new ClaudeCodeObserver(client);
  context.subscriptions.push(observer);

  // Refresh tree whenever observer detects a new session
  observer.onSessionDetected(() => treeProvider.refresh());

  // Register all commands
  registerCommands(context, client, treeProvider, observer);

  // Start polling / auto-observe
  treeProvider.startPolling();

  const autoObserve = vscode.workspace
    .getConfiguration('agentDebugger')
    .get<boolean>('observeClaudeCode', true);
  if (autoObserve) {
    observer.start();
  }
}

export function deactivate(): void {
  // Disposables registered on context.subscriptions are cleaned up automatically.
}
