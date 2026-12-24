import {
  Alert,
  AlertDescription,
  AlertTitle,
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Checkbox,
  Field,
  FieldDescription,
  FieldError,
  FieldLabel,
  Input,
  Textarea,
} from "@publikit/ui";
import { useQuery } from "@tanstack/react-query";
import { Eye, Play } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { ApiError, previewProofread, runProofread, type Preview, type Text } from "./api";
import { explain, FormError } from "./auth-form";
import { examples } from "./examples";
import { points, type Letter } from "./findings";
import { Results, type Outcome, type Run } from "./Results";

const MAX_TITLE = 512;
const MAX_BODY = 16384;
const LETTERS: Letter[] = ["A", "B"];

const REFUSED: Record<string, string> = {
  NOT_APPROVED: "The operator has not approved this model for capabilities.",
  TASK_NOT_APPROVED: "The operator has not approved this model for text generation, which this capability needs.",
  STRUCTURED_OUTPUT_REQUIRED: "The operator has not confirmed that this model can return structured output.",
  TOOLS_NOT_ALLOWED: "This model is set up with tools, and this capability allows none.",
  NOT_REGISTERED: "This model is not in the registry as a text model.",
};

const FAILED: Record<string, string> = {
  INFERENCE_FAILED: "The model did not return an answer.",
  INVALID_REQUEST: "The gateway refused this text. Check the title and body.",
  MODEL_MISMATCH: "The gateway could not confirm that this model answered, so the answer was dropped.",
  MODEL_UNAVAILABLE: "This model is paused after repeated failures. Try again in a few minutes.",
  SCHEMA_VALIDATION_FAILED: "The model answered, but the answer broke the rules of the capability and was refused.",
  TARGET_NOT_ALLOWED: "The operator no longer allows this model. Nothing was sent to it.",
  TIMEOUT: "The model did not answer in time.",
};

export function Evaluate({ csrf }: { csrf: string }) {
  const [text, setText] = useState<Text>({ title: "", body: "" });
  // Undefined until someone changes the selection. The device's own model is chosen first.
  const [picked, setPicked] = useState<string[]>();
  const [plan, setPlan] = useState<Preview>();
  const [run, setRun] = useState<Run>();
  const [running, setRunning] = useState(false);
  const stop = useRef<AbortController>(undefined);
  const targets = useQuery({
    queryKey: ["evaluate"],
    queryFn: ({ signal }) => previewProofread(signal),
    retry: false,
    refetchOnWindowFocus: false,
  });

  useEffect(() => () => stop.current?.abort(), []);

  const listed = targets.data?.targets ?? [];
  const allowed = listed.filter((target) => target.allowed);
  const chosen = picked ?? allowed.slice(0, 1).map((target) => target.model);
  const long = {
    title: points(text.title).length > MAX_TITLE,
    body: points(text.body).length > MAX_BODY,
  };
  const ready = text.body.trim() !== "" && !long.title && !long.body && chosen.length > 0;

  // A preview describes one text and one choice of models. Any change makes it outdated.
  function edit(next: Text) {
    setText(next);
    setPlan(undefined);
  }

  function choose(model: string, on: boolean) {
    // Keep the listed order, so A and B do not depend on the order of the clicks.
    const next = new Set(on ? [...chosen, model] : chosen.filter((other) => other !== model));
    setPicked(listed.map((target) => target.model).filter((other) => next.has(other)));
    setPlan(undefined);
  }

  async function preview() {
    // After a failed reload the query still holds the old list, which must not pass as a preview.
    const { data, isError } = await targets.refetch();
    setPlan(isError ? undefined : data);
  }

  async function start(current: Preview) {
    const controller = new AbortController();
    stop.current = controller;
    const outcomes = chosen.map((model): Outcome => {
      const target = current.targets.find((item) => item.model === model);
      if (target?.allowed) return { model, state: "waiting" };
      return { model, state: "refused", message: reason(target?.reason) };
    });
    // Marks belong to the answers of one run, so a repeated run starts without them.
    const next: Run = { id: (run?.id ?? 0) + 1, text, version: current.version, outcomes };
    setRun(next);
    setPlan(undefined);
    setRunning(true);
    // One after the other. Together they would wait for the same device and distort both durations.
    for (const [index, { model, state }] of outcomes.entries()) {
      if (state !== "waiting") continue;
      const settle = (outcome: Outcome) => {
        outcomes[index] = outcome;
        if (!controller.signal.aborted) setRun({ ...next, outcomes: [...outcomes] });
      };
      settle({ model, state: "running" });
      try {
        const { result, duration_ms } = await runProofread(model, text, csrf, controller.signal);
        settle({ model, state: "done", version: result.version, findings: result.output.findings, duration_ms });
      } catch (error) {
        const code = error instanceof ApiError ? error.code : undefined;
        settle({ model, state: "failed", code, message: explain(error as Error, FAILED) });
      }
      if (controller.signal.aborted) return;
    }
    setRunning(false);
  }

  return (
    <>
      <div className="grid gap-1">
        <h2 className="text-lg font-semibold">Evaluate</h2>
        <p className="text-sm text-muted-foreground">
          See which contradictions <code>publishing.proofread</code> finds in one Turkish text, with one or two local
          models. Results and marks stay on this page and are lost when you reload or sign out.
        </p>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Text</CardTitle>
          <CardDescription>Write a text or load a synthetic example from the capability package.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4">
          <div role="group" aria-label="Examples" className="flex flex-wrap gap-2">
            {examples.map((example) => (
              <Button
                key={example.id}
                variant="outline"
                size="sm"
                className="h-auto min-h-9 whitespace-normal py-1.5 text-start"
                disabled={running}
                onClick={() => edit(example.text)}
              >
                {example.id}: {example.label}
              </Button>
            ))}
          </div>
          <Field invalid={long.title}>
            <FieldLabel>Title (optional)</FieldLabel>
            <Input
              lang="tr"
              autoComplete="off"
              value={text.title}
              disabled={running}
              onChange={(event) => edit({ ...text, title: event.target.value })}
            />
            <FieldError match={long.title}>Use at most {MAX_TITLE} characters.</FieldError>
          </Field>
          <Field invalid={long.body}>
            <FieldLabel>Body</FieldLabel>
            <Textarea
              lang="tr"
              autoComplete="off"
              className="min-h-40"
              value={text.body}
              disabled={running}
              onChange={(event) => edit({ ...text, body: event.target.value })}
            />
            <FieldDescription>
              {points(text.body).length} of {MAX_BODY} characters
            </FieldDescription>
            <FieldError match={long.body}>Use at most {MAX_BODY} characters.</FieldError>
          </Field>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Models</CardTitle>
          <CardDescription>Choose one or two local models. Both receive the same text.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4">
          {targets.isPending && <p role="status">Loading the local models…</p>}
          {targets.isError && <FormError>The models could not be loaded. {explain(targets.error)}</FormError>}
          {targets.isLoadingError && (
            <Button variant="outline" className="justify-self-start" onClick={() => void targets.refetch()}>
              Try again
            </Button>
          )}
          {targets.isSuccess && listed.length === 0 && (
            <p>This device has no local text model, so there is nothing to run here.</p>
          )}
          {listed.map((target) => {
            const on = chosen.includes(target.model);
            return (
              <Field key={target.model} className="grid-cols-[auto_1fr] items-start gap-x-3 gap-y-1">
                <Checkbox
                  checked={on}
                  disabled={running || (!on && chosen.length === 2)}
                  onCheckedChange={(checked) => choose(target.model, checked === true)}
                />
                <FieldLabel className="wrap-anywhere">{target.model}</FieldLabel>
                <FieldDescription className="col-start-2">
                  {target.default && "The device's own model. "}
                  {target.allowed ? "Allowed." : `Not allowed. ${reason(target.reason)}`}
                </FieldDescription>
              </Field>
            );
          })}
          {targets.isSuccess && allowed.length === 1 && (
            <p className="text-sm">
              There is no second model to compare with, because the operator has approved only one local model for this
              capability. You can still run it and mark its findings.
            </p>
          )}
          <div className="flex flex-wrap items-center gap-3">
            <Button variant="outline" disabled={!ready || running || targets.isFetching} onClick={() => void preview()}>
              <Eye aria-hidden /> Preview
            </Button>
            <p className="text-sm text-muted-foreground">A preview calls no model.</p>
          </div>
          {plan && <Plan plan={plan} chosen={chosen} onRun={() => void start(plan)} />}
        </CardContent>
      </Card>

      {run && <Results key={run.id} run={run} />}
    </>
  );
}

const reason = (code = "") => REFUSED[code] ?? "The operator has not approved this model.";

function Plan({ plan, chosen, onRun }: { plan: Preview; chosen: string[]; onRun: () => void }) {
  const rows = chosen.map((model) => plan.targets.find((target) => target.model === model) ?? { model, allowed: false, reason: "" });
  const count = rows.filter((row) => row.allowed).length;
  return (
    <Alert role="status">
      <AlertTitle>
        Preview of {plan.capability_id} {plan.version}
      </AlertTitle>
      <AlertDescription className="grid gap-3">
        <ul className="grid gap-1">
          {rows.map((row, index) => (
            <li key={row.model} className="wrap-anywhere">
              <Badge variant="outline" size="md">
                {LETTERS[index]}
              </Badge>{" "}
              {row.model}: {row.allowed ? "allowed, receives the text once" : `not allowed, receives nothing. ${reason(row.reason)}`}
            </li>
          ))}
        </ul>
        <p>
          Nothing leaves this site. Fallback to another model and saved answers are off. No model has been called yet.
        </p>
        {plan.limitations.length > 0 && (
          <ul className="list-disc ps-5" lang="tr">
            {plan.limitations.map((limit) => (
              <li key={limit}>{limit}</li>
            ))}
          </ul>
        )}
        <div>
          <Button disabled={count === 0} onClick={onRun}>
            <Play aria-hidden /> Run {count === 2 ? "both models" : "one model"}
          </Button>
        </div>
      </AlertDescription>
    </Alert>
  );
}