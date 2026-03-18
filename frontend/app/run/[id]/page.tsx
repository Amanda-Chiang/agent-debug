import StepItem from "./StepItem";

type Step = {
  id: number;
  step_index: number;
  kind: string;
  input_json: Record<string, unknown> | null;
  output_json: Record<string, unknown> | null;
  status: string;
};

type RunInfo = {
  id: number;
  task_id: number;
  status: string;
  parent_run_id: number | null;
  forked_from_step_index: number | null;
};

export default async function RunPage(props: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await props.params;
  const base = "http://127.0.0.1:8000";

  const [runRes, stepsRes] = await Promise.all([
    fetch(`${base}/runs/${id}`, { cache: "no-store" }),
    fetch(`${base}/runs/${id}/steps`, { cache: "no-store" }),
  ]);

  if (!runRes.ok || !stepsRes.ok) {
    return (
      <div className="min-h-screen p-6">
        <div className="mx-auto max-w-3xl space-y-2">
          <h1 className="text-2xl font-semibold tracking-tight">Run {id}</h1>
          <p className="text-sm text-gray-600">
            Failed to load run (HTTP {runRes.ok ? stepsRes.status : runRes.status}).
          </p>
        </div>
      </div>
    );
  }

  const run: RunInfo = await runRes.json();
  const steps: Step[] = await stepsRes.json();

  return (
    <div className="min-h-screen p-6">
      <div className="mx-auto max-w-3xl space-y-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Run {id}</h1>
          <p className="text-sm text-gray-500">Status: {run.status}</p>
          {run.parent_run_id !== null && (
            <p className="text-sm text-purple-700">
              Forked from{" "}
              <a
                href={`/run/${run.parent_run_id}`}
                className="underline hover:text-purple-900"
              >
                run #{run.parent_run_id}
              </a>{" "}
              at step {run.forked_from_step_index}
            </p>
          )}
        </div>

        {steps.map((step) => (
          <StepItem key={step.id} step={step} runId={id} />
        ))}
      </div>
    </div>
  );
}
