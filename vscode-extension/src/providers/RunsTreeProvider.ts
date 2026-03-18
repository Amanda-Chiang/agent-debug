import * as vscode from 'vscode';
import { AgentDebuggerClient } from '../api/client';
import { Task, Run } from '../types';

const STATUS_ICONS: Record<string, vscode.ThemeIcon> = {
  RUNNING: new vscode.ThemeIcon('loading~spin', new vscode.ThemeColor('charts.blue')),
  WAITING: new vscode.ThemeIcon('bell', new vscode.ThemeColor('charts.yellow')),
  COMPLETED: new vscode.ThemeIcon('check', new vscode.ThemeColor('charts.green')),
  FAILED: new vscode.ThemeIcon('error', new vscode.ThemeColor('charts.red')),
  CREATED: new vscode.ThemeIcon('circle-outline'),
};

/** Build a map from run.id → 1-based sequence number within its task (ascending by id). */
function buildRunSeqMap(tasks: Task[], runs: Run[]): Map<number, number> {
  const map = new Map<number, number>();
  for (const task of tasks) {
    const taskRuns = runs
      .filter(r => r.task_id === task.id)
      .sort((a, b) => a.id - b.id);
    taskRuns.forEach((r, i) => map.set(r.id, i + 1));
  }
  return map;
}

type TreeNode = TaskNode | RunNode;

export class TaskNode extends vscode.TreeItem {
  constructor(public readonly task: Task) {
    const label = task.prompt.length > 50
      ? task.prompt.slice(0, 47) + '…'
      : task.prompt;
    super(label, vscode.TreeItemCollapsibleState.Expanded);
    this.description = `task`;
    this.iconPath = new vscode.ThemeIcon('folder');
    this.contextValue = 'task';
  }
}

export class RunNode extends vscode.TreeItem {
  constructor(public readonly run: Run, hasChildren: boolean, seq: number) {
    const label = run.parent_run_id
      ? `Run #${seq} (fork from step ${run.forked_from_step_index})`
      : `Run #${seq}`;
    super(label, hasChildren
      ? vscode.TreeItemCollapsibleState.Collapsed
      : vscode.TreeItemCollapsibleState.None);
    this.description = run.status;
    this.iconPath = STATUS_ICONS[run.status] ?? new vscode.ThemeIcon('circle-outline');
    this.command = {
      command: 'agentDebugger.openRun',
      title: 'Open Run',
      arguments: [run.id],
    };
    this.contextValue = 'run';
    this.tooltip = [
      `Run #${seq} (id=${run.id})`,
      `Status: ${run.status}`,
      run.started_at ? `Started: ${run.started_at}` : '',
      run.ended_at ? `Ended: ${run.ended_at}` : '',
      run.parent_run_id ? `Forked from run id=${run.parent_run_id} at step ${run.forked_from_step_index}` : '',
    ].filter(Boolean).join('\n');
  }
}

export class RunsTreeProvider implements vscode.TreeDataProvider<TreeNode> {
  private _onDidChangeTreeData = new vscode.EventEmitter<TreeNode | undefined | void>();
  readonly onDidChangeTreeData = this._onDidChangeTreeData.event;

  private _tasks: Task[] = [];
  private _runs: Run[] = [];
  private _runSeqMap = new Map<number, number>();
  private _pollTimer?: ReturnType<typeof setTimeout>;
  private _isPolling = false;

  constructor(private readonly client: AgentDebuggerClient) {}

  refresh(): void {
    this._fetchAndRefresh();
  }

  getTreeItem(element: TreeNode): vscode.TreeItem {
    return element;
  }

  getChildren(element?: TreeNode): vscode.ProviderResult<TreeNode[]> {
    if (!element) {
      return this._tasks.map(t => new TaskNode(t));
    }

    if (element instanceof TaskNode) {
      const topRuns = this._runs.filter(
        r => r.task_id === element.task.id && r.parent_run_id === null
      );
      return topRuns.map(r => {
        const seq = this._runSeqMap.get(r.id) ?? r.id;
        const hasChildren = this._runs.some(c => c.parent_run_id === r.id);
        return new RunNode(r, hasChildren, seq);
      });
    }

    if (element instanceof RunNode) {
      const children = this._runs.filter(r => r.parent_run_id === element.run.id);
      return children.map(r => {
        const seq = this._runSeqMap.get(r.id) ?? r.id;
        const hasChildren = this._runs.some(c => c.parent_run_id === r.id);
        return new RunNode(r, hasChildren, seq);
      });
    }

    return [];
  }

  startPolling(): void {
    this._fetchAndRefresh();
  }

  stopPolling(): void {
    if (this._pollTimer) {
      clearTimeout(this._pollTimer);
      this._pollTimer = undefined;
    }
  }

  dispose(): void {
    this.stopPolling();
    this._onDidChangeTreeData.dispose();
  }

  private async _fetchAndRefresh(): Promise<void> {
    if (this._isPolling) { return; }
    this._isPolling = true;
    try {
      const [tasks, runs] = await Promise.all([
        this.client.listTasks(),
        this.client.listRuns(),
      ]);
      this._tasks = tasks;
      this._runs = runs;
      this._runSeqMap = buildRunSeqMap(tasks, runs);
      this._onDidChangeTreeData.fire();
    } catch {
      // Backend not reachable — keep showing stale data silently
    } finally {
      this._isPolling = false;
      this._scheduleNextPoll();
    }
  }

  private _scheduleNextPoll(): void {
    const intervalMs = vscode.workspace
      .getConfiguration('agentDebugger')
      .get<number>('pollIntervalMs', 2000);
    this._pollTimer = setTimeout(() => this._fetchAndRefresh(), intervalMs);
  }
}
