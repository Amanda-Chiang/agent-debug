"use client";

import { useState } from "react";

type Step = {
  id: number;
  step_index: number;
  kind: string;
  input_json: Record<string, unknown> | null;
  output_json: Record<string, unknown> | null;
  status: string;
};

// Steps the user can edit and branch from.
const BRANCHABLE_KINDS = new Set(["USER_INPUT"]);

/**
 * Returns the edit context for a branchable step, or null if not applicable.
 * message_index is stored in output_json so the branch endpoint knows which
 * slot in the messages array to patch.
 */
function getBranchContext(
  step: Step
): { content: string; messageIndex: number } | null {
  if (step.kind === "USER_INPUT") {
    const content = step.input_json?.message;
    const messageIndex = step.output_json?.message_index;
    if (typeof content === "string" && typeof messageIndex === "number") {
      return { content, messageIndex };
    }
  }
  return null;
}

function StatusBadge({ status }: { status: string }) {
  const base =
    "inline-flex items-center rounded-full px-2 py-0.5 text-xs font-semibold";
  if (status === "OK" || status === "COMPLETED")
    return <span className={`${base} bg-green-100 text-green-800`}>{status}</span>;
  if (status === "ERROR" || status === "FAILED")
    return <span className={`${base} bg-red-100 text-red-800`}>{status}</span>;
  if (status === "RUNNING")
    return <span className={`${base} bg-blue-100 text-blue-800`}>{status}</span>;
  return <span className={`${base} bg-gray-100 text-gray-700`}>{status}</span>;
}

export default function StepItem({
  step,
  runId,
}: {
  step: Step;
  runId: string;
}) {
  const [expanded, setExpanded] = useState(false);
  const [branching, setBranching] = useState(false);
  const [editContent, setEditContent] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [branchError, setBranchError] = useState<string | null>(null);
  const [childRunId, setChildRunId] = useState<number | null>(null);

  const branchCtx = getBranchContext(step);
  const canBranch = BRANCHABLE_KINDS.has(step.kind) && branchCtx !== null;

  function openBranch() {
    if (!branchCtx) return;
    setEditContent(branchCtx.content);
    setBranchError(null);
    setChildRunId(null);
    setBranching(true);
  }

  async function submitBranch() {
    if (!branchCtx) return;
    setSubmitting(true);
    setBranchError(null);
    try {
      const res = await fetch(
        `http://127.0.0.1:8000/runs/${runId}/branch?from_step=${step.step_index}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            message_index: branchCtx.messageIndex,
            new_content: editContent,
          }),
        }
      );
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: res.statusText }));
        setBranchError(typeof err.detail === "string" ? err.detail : JSON.stringify(err.detail));
      } else {
        const data = await res.json();
        setChildRunId(data.child_run_id);
        setBranching(false);
      }
    } catch (e) {
      setBranchError(String(e));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="mb-4 rounded-lg border border-gray-200 p-3 hover:bg-gray-50/50">
      {/* Header row */}
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-2">
          <h3 className="text-sm font-medium text-gray-900">
            {step.step_index}: {step.kind}
          </h3>
          <StatusBadge status={step.status} />
        </div>
        <div className="flex items-center gap-2">
          {canBranch && !branching && (
            <button
              onClick={openBranch}
              className="text-xs font-medium text-purple-600 hover:underline"
            >
              Branch
            </button>
          )}
          <button
            onClick={() => setExpanded((v) => !v)}
            className="text-xs font-medium text-blue-600 hover:underline"
          >
            {expanded ? "Hide JSON" : "Show JSON"}
          </button>
        </div>
      </div>

      {/* Expanded JSON */}
      {expanded && (
        <pre className="mt-2 overflow-x-auto rounded-md bg-gray-50 p-2 text-xs text-gray-800">
          {JSON.stringify(
            { input: step.input_json, output: step.output_json },
            null,
            2
          )}
        </pre>
      )}

      {/* Inline branch editor */}
      {branching && (
        <div className="mt-3 space-y-2 border-t border-purple-100 pt-3">
          <p className="text-xs text-gray-500">
            Edit message and branch from step {step.step_index}:
          </p>
          <textarea
            className="w-full rounded-md border border-gray-300 p-2 font-mono text-sm focus:outline-none focus:ring-2 focus:ring-purple-400"
            rows={4}
            value={editContent}
            onChange={(e) => setEditContent(e.target.value)}
          />
          <div className="flex gap-2">
            <button
              onClick={submitBranch}
              disabled={submitting}
              className="rounded bg-purple-600 px-3 py-1 text-xs font-medium text-white hover:bg-purple-700 disabled:opacity-50"
            >
              {submitting ? "Branching…" : "Branch"}
            </button>
            <button
              onClick={() => setBranching(false)}
              className="rounded border border-gray-300 px-3 py-1 text-xs font-medium text-gray-600 hover:bg-gray-50"
            >
              Cancel
            </button>
          </div>
          {branchError && (
            <p className="text-xs text-red-600">{branchError}</p>
          )}
        </div>
      )}

      {/* Success: link to child run */}
      {childRunId !== null && (
        <div className="mt-2 border-t border-purple-100 pt-2">
          <a
            href={`/run/${childRunId}`}
            className="text-xs font-medium text-purple-700 underline hover:text-purple-900"
          >
            → View child run #{childRunId}
          </a>
        </div>
      )}
    </div>
  );
}
