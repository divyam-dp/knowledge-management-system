"use client";

import { useState } from "react";
import { Icon } from "@/components/ui";

const STAGES = [
  "Queued",
  "Extracting",
  "Chunking",
  "Embedding",
  "Indexing",
  "Completed",
] as const;

export type ProcessingJob = {
  id: string;
  name: string;
  stage: (typeof STAGES)[number];
  progress: number | null;
  failed?: boolean;
  error?: string | null;
};

type Props = {
  jobs: ProcessingJob[];
  onCancel: (id: string) => void;
  onRetry?: (id: string) => void;
  onDismiss?: () => void;
  inline?: boolean;
};

function Ring({ value }: { value: number }) {
  const c = 2 * Math.PI * 9;

  return (
    <svg
      viewBox="0 0 24 24"
      className="h-4 w-4 -rotate-90"
      role="progressbar"
      aria-valuenow={value}
      aria-valuemin={0}
      aria-valuemax={100}
    >
      <circle
        cx="12"
        cy="12"
        r="9"
        fill="none"
        strokeWidth="3"
        className="stroke-slate-200"
      />
      <circle
        cx="12"
        cy="12"
        r="9"
        fill="none"
        strokeWidth="3"
        strokeLinecap="round"
        strokeDasharray={c}
        strokeDashoffset={c * (1 - value / 100)}
        className="stroke-amber-400 transition-all duration-500"
      />
    </svg>
  );
}

export default function ProcessingQueue({
  jobs,
  onCancel,
  onRetry,
  onDismiss,
  inline = false,
}: Props) {
  const [open, setOpen] = useState(!inline);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [dismissedSnapshot, setDismissedSnapshot] = useState<string | null>(
    null,
  );

  if (jobs.length === 0) return null;

  const snapshot = jobs
    .map((job) => `${job.id}:${job.stage}:${job.progress}:${job.failed}:${job.error ?? ""}`)
    .join("|");
  if (dismissedSnapshot === snapshot) return null;

  const active = jobs.filter(
    (job) => !job.failed && job.stage !== "Completed",
  ).length;
  const failed = jobs.filter((job) => job.failed).length;

  return (
    <section
      className={`${
        inline
          ? "relative z-50 w-56 max-w-[calc(100vw-2rem)]"
          : "fixed bottom-4 right-4 z-50 w-80 max-w-[calc(100vw-2rem)] overflow-hidden"
      } rounded-xl border border-slate-200 bg-white shadow-md`}
    >
      <header
        className={`flex items-center gap-2 px-3 py-2 ${
          open || !inline ? "border-b border-slate-100" : ""
        }`}
      >
        <Icon name="doc" className="h-4 w-4 shrink-0 text-amber-500" />
        <h3
          title={inline ? "Processing Documents" : undefined}
          className="min-w-0 flex-1 truncate text-sm font-semibold text-slate-900"
        >
          {inline ? "Processing" : "Processing Documents"}
        </h3>
        <span className="shrink-0 rounded-full bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-700">
          {active} active
        </span>
        <button
          type="button"
          onClick={() => setOpen(!open)}
          aria-label={open ? "Collapse" : "Expand"}
          className="rounded-full p-1 text-slate-500 hover:bg-slate-100"
        >
          <Icon
            name="down"
            className={`h-4 w-4 transition-transform ${open ? "rotate-180" : ""}`}
          />
        </button>
        {!active && (failed > 0 || jobs.length > 0) && (
          <button
            type="button"
            onClick={() => {
              setDismissedSnapshot(snapshot);
              onDismiss?.();
            }}
            aria-label="Dismiss processing panel"
            className="rounded-full p-1 text-slate-500 hover:bg-slate-100"
          >
            <Icon name="x" className="h-4 w-4" />
          </button>
        )}
      </header>

      {open && (
        <ul
          className={`divide-y divide-slate-100 overflow-y-auto ${
            inline
              ? "absolute bottom-full right-0 z-[70] mb-1 max-h-32 w-72 max-w-[calc(100vw-2rem)] rounded-xl border border-slate-200 bg-white shadow-lg"
              : "max-h-56"
          }`}
        >
          {jobs.map((job) => {
            const done = job.stage === "Completed";
            const current = STAGES.indexOf(job.stage);
            const isExpanded = expanded === job.id;
            const progress =
              typeof job.progress === "number" && Number.isFinite(job.progress)
                ? Math.max(0, Math.min(100, job.progress))
                : null;

            return (
              <li key={job.id} className="px-3 py-2">
                <div className="flex min-w-0 items-center gap-2">
                  <button
                    type="button"
                    aria-expanded={isExpanded}
                    onClick={() =>
                      setExpanded(isExpanded ? null : job.id)
                    }
                    className="flex min-w-0 flex-1 items-center gap-2 text-left"
                  >
                    <Icon
                      name="doc"
                      className="h-4 w-4 shrink-0 text-red-600"
                    />
                    <span className="min-w-0 flex-1">
                      <span
                        className="block truncate text-xs font-medium text-slate-900"
                        title={job.name}
                      >
                        {job.name}
                      </span>
                      <span
                        className={`block truncate text-[11px] ${
                          job.failed ? "text-red-600" : "text-slate-500"
                        }`}
                      >
                        {job.failed
                          ? job.stage === "Queued"
                            ? "Failed"
                            : `Failed at ${job.stage.toLowerCase()}`
                          : done
                            ? "Completed"
                            : `${job.stage}${progress === null ? "" : ` · ${progress}%`}`}
                      </span>
                    </span>
                  </button>

                  {progress !== null && !job.failed && (
                    <span className="shrink-0 text-[11px] font-semibold text-slate-700">
                      {progress}%
                    </span>
                  )}

                  {job.failed ? (
                    <>
                      <span
                        className="grid h-5 w-5 shrink-0 place-items-center rounded-full bg-red-50 text-xs font-bold text-red-600"
                        aria-label="Failed"
                      >
                        !
                      </span>
                      {onRetry && (
                        <button
                          type="button"
                          onClick={() => onRetry(job.id)}
                          className="rounded-md px-2 py-1 text-[11px] font-medium text-blue-700 hover:bg-blue-50"
                        >
                          Retry
                        </button>
                      )}
                    </>
                  ) : done ? (
                    <span
                      className="grid h-5 w-5 shrink-0 place-items-center rounded-full bg-green-600 text-xs text-white"
                      aria-label="Completed"
                    >
                      ✓
                    </span>
                  ) : (
                    <>
                      {progress !== null && <Ring value={progress} />}
                      <button
                        type="button"
                        onClick={() => onCancel(job.id)}
                        aria-label={`Cancel ${job.name}`}
                        className="rounded-full p-1 text-slate-400 hover:bg-red-50 hover:text-red-600"
                      >
                        <Icon name="x" className="h-4 w-4" />
                      </button>
                    </>
                  )}
                </div>

                {job.error && (
                  <p className="ml-6 mt-1 break-words text-[11px] text-red-600">
                    {job.error}
                  </p>
                )}

                {!job.failed && !done && progress !== null && (
                  <div className="ml-6 mt-1.5 h-1 overflow-hidden rounded-full bg-slate-100">
                    <div
                      className="h-full rounded-full bg-amber-400 transition-all duration-500"
                      style={{ width: `${progress}%` }}
                    />
                  </div>
                )}

                <div className="ml-6 mt-1.5 flex gap-1">
                  {STAGES.slice(0, -1).map((stage, index) => (
                    <span
                      key={stage}
                      title={stage}
                      className={`h-1 flex-1 rounded-full ${
                        done || index < current
                          ? "bg-green-600"
                          : index === current
                            ? job.failed
                              ? "bg-red-600"
                              : "animate-pulse bg-amber-400"
                            : "bg-slate-200"
                      }`}
                    />
                  ))}
                </div>

                {isExpanded && (
                  <ol className="ml-6 mt-2 grid grid-cols-2 gap-1.5 rounded-lg bg-slate-50 p-2 text-[10px] sm:grid-cols-3">
                    {STAGES.map((stage, index) => (
                      <li
                        key={stage}
                        className={
                          done || index < current
                            ? "text-green-700"
                            : index === current
                              ? "font-semibold text-slate-900"
                              : "text-slate-400"
                        }
                      >
                        {done || index < current
                          ? "✓"
                          : index === current
                            ? "●"
                            : "○"}{" "}
                        {stage}
                      </li>
                    ))}
                  </ol>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
