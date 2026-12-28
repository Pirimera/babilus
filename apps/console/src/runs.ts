import { useMutation, useQueryClient } from "@tanstack/react-query";

import { startEvaluation, type EvaluationPlan, type EvaluationRun, type Session } from "./api";
import { explain } from "./auth-form";

export const STATES: Record<EvaluationRun["state"], string> = {
  running: "Running",
  completed: "Completed",
  incomplete: "Incomplete",
  cancelled: "Cancelled",
};

const START: Record<string, string> = {
  EVALUATION_RUNNING: "Another run is active. Wait until it ends or cancel it.",
  GLOSSARY_NOT_FOUND: "Choose a published Evaluate glossary in the language of this set.",
  EVALUATION_SET_NOT_FOUND: "This gateway no longer has that set version, so the plan cannot run again.",
  CAPABILITY_NOT_FOUND: "This gateway no longer has that capability version, so the plan cannot run again.",
  TARGET_NOT_ALLOWED: "The operator no longer allows one of these models. No run was started.",
};

export const when = (time: string) =>
  new Date(time).toLocaleString("en", { dateStyle: "medium", timeStyle: "short" });

/** Audit names of console accounts start with `user:`. */
export const person = (actor: string) => actor.replace(/^user:/, "");

export const link = (id: string) => `#evaluate/comparisons/${id}`;

export function useStart(session: Session) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (plan: EvaluationPlan) => startEvaluation(plan, session.csrf_token),
    onSuccess: async (run) => {
      await client.invalidateQueries({ queryKey: ["evaluate", "runs"] });
      window.location.hash = link(run.id);
    },
  });
}

export const startError = (error: Error) => explain(error, START);
