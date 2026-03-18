import * as http from 'http';
import * as https from 'https';
import * as vscode from 'vscode';
import { Task, Run, Step } from '../types';

function getBaseUrl(): string {
  return vscode.workspace
    .getConfiguration('agentDebugger')
    .get<string>('backendUrl', 'http://127.0.0.1:8000');
}

function getWorkspacePath(): string {
  return vscode.workspace.workspaceFolders?.[0]?.uri.fsPath ?? '';
}

function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  return new Promise((resolve, reject) => {
    const base = getBaseUrl();
    const fullUrl = `${base}${path}`;
    let parsed: URL;
    try {
      parsed = new URL(fullUrl);
    } catch {
      return reject(new Error(`Invalid URL: ${fullUrl}`));
    }

    const bodyStr = body !== undefined ? JSON.stringify(body) : undefined;
    const options: http.RequestOptions = {
      hostname: parsed.hostname,
      port: parsed.port ? parseInt(parsed.port) : (parsed.protocol === 'https:' ? 443 : 80),
      path: parsed.pathname + parsed.search,
      method,
      headers: bodyStr
        ? { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(bodyStr) }
        : {},
    };

    const transport = parsed.protocol === 'https:' ? https : http;
    const req = transport.request(options, (res) => {
      let data = '';
      res.on('data', (chunk: string) => { data += chunk; });
      res.on('end', () => {
        const status = res.statusCode ?? 0;
        if (status >= 400) {
          reject(new Error(`${method} ${path} → ${status}: ${data}`));
        } else {
          try {
            resolve(JSON.parse(data) as T);
          } catch {
            reject(new Error(`Failed to parse JSON from ${path}: ${data}`));
          }
        }
      });
    });

    req.on('error', reject);
    if (bodyStr) { req.write(bodyStr); }
    req.end();
  });
}

export class AgentDebuggerClient {
  listTasks(): Promise<Task[]> {
    const wp = encodeURIComponent(getWorkspacePath());
    return request('GET', wp ? `/tasks?workspace_path=${wp}` : '/tasks');
  }

  listRuns(taskId?: number): Promise<Run[]> {
    const q = taskId !== undefined ? `?task_id=${taskId}` : '';
    return request('GET', `/runs${q}`);
  }

  getRun(id: number): Promise<Run> {
    return request('GET', `/runs/${id}`);
  }

  getSteps(runId: number): Promise<Step[]> {
    return request('GET', `/runs/${runId}/steps`);
  }

  createTask(prompt: string): Promise<Task> {
    return request('POST', '/tasks', { prompt, workspace_path: getWorkspacePath() });
  }

  startRun(taskId: number): Promise<{ run_id: number; status: string }> {
    return request('POST', `/tasks/${taskId}/runs`, {});
  }

  submitInput(runId: number, message: string): Promise<{ run_id: number; status: string }> {
    return request('POST', `/runs/${runId}/input`, { message });
  }

  replay(runId: number, fromStep: number): Promise<{ child_run_id: number; status: string }> {
    return request('POST', `/runs/${runId}/replay?from_step=${fromStep}`);
  }

  branch(
    runId: number,
    fromStep: number,
    messageIndex: number,
    newContent: string,
  ): Promise<{ child_run_id: number; status: string }> {
    return request('POST', `/runs/${runId}/branch?from_step=${fromStep}`, {
      message_index: messageIndex,
      new_content: newContent,
    });
  }
}
