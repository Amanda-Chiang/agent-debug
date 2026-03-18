import * as vscode from 'vscode';
import { AgentDebuggerClient } from '../api/client';
import { RunDetailPanel } from '../panels/RunDetailPanel';
import { RunsTreeProvider } from '../providers/RunsTreeProvider';
import { ClaudeCodeObserver } from '../observers/ClaudeCodeObserver';

export function registerCommands(
  context: vscode.ExtensionContext,
  client: AgentDebuggerClient,
  treeProvider: RunsTreeProvider,
  observer: ClaudeCodeObserver,
): void {
  context.subscriptions.push(
    vscode.commands.registerCommand('agentDebugger.refresh', () => {
      treeProvider.refresh();
    }),

    vscode.commands.registerCommand('agentDebugger.openRun', (runId: number) => {
      RunDetailPanel.createOrShow(runId);
    }),

    vscode.commands.registerCommand('agentDebugger.newTask', async () => {
      const prompt = await vscode.window.showInputBox({
        prompt: 'Enter a task prompt for the agent',
        placeHolder: 'e.g. Calculate the compound interest on $1000 at 5% for 10 years',
        ignoreFocusOut: true,
      });
      if (!prompt) { return; }

      try {
        const task = await client.createTask(prompt);
        vscode.window.showInformationMessage(`Created task #${task.id}. Starting run…`);

        const result = await client.startRun(task.id);
        treeProvider.refresh();
        RunDetailPanel.createOrShow(result.run_id);
      } catch (err) {
        vscode.window.showErrorMessage(`Agent Debugger: ${String(err)}`);
      }
    }),

    vscode.commands.registerCommand('agentDebugger.startObserving', () => {
      observer.start();
    }),
  );
}
