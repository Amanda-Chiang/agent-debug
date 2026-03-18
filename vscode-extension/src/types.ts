export interface Task {
  id: number;
  prompt: string;
  created_at: string | null;
}

export interface Run {
  id: number;
  task_id: number;
  status: 'CREATED' | 'RUNNING' | 'WAITING' | 'COMPLETED' | 'FAILED';
  started_at: string | null;
  ended_at: string | null;
  parent_run_id: number | null;
  forked_from_step_index: number | null;
}

export interface Step {
  id: number;
  run_id: number;
  step_index: number;
  kind: string;
  input_json: Record<string, unknown> | null;
  output_json: Record<string, unknown> | null;
  status: string;
  created_at: string | null;
}
