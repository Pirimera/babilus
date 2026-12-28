import {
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
  FieldLabel,
  RadioGroup,
  RadioGroupItem,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@publikit/ui";
import { useQuery } from "@tanstack/react-query";
import { Play } from "lucide-react";
import { useState } from "react";

import {
  getEvaluationRuns,
  getEvaluationSets,
  getGlossaries,
  PLAYGROUND,
  previewProofread,
  VERSIONS,
  type Session,
} from "./api";
import { explain, FormError } from "./auth-form";
import { named, reason, settings } from "./reasons";
import { link, person, startError, STATES, useStart, when } from "./runs";
import { StoredRun } from "./StoredRun";

const REPEATS = ["1", "2", "3"];

export function Comparisons({ session, runId }: { session: Session; runId?: string }) {
  return (
    <>
      <p className="text-sm text-muted-foreground">
        Run a fixed set of synthetic texts with one or two local models and compare the answers with the expected
        results. Only these synthetic texts, the answers and your marks are stored. A text from Single text is never
        stored, and own texts cannot be added here.
      </p>
      {runId ? <StoredRun key={runId} id={runId} session={session} /> : <Start session={session} />}
      <Runs current={runId} />
    </>
  );
}

function Start({ session }: { session: Session }) {
  const [setKey, setSetKey] = useState<string>();
  const [selectedVersion, setSelectedVersion] = useState(VERSIONS[0]!);
  const [reference, setReference] = useState<string>();
  const [picked, setPicked] = useState<string[]>();
  const [repeats, setRepeats] = useState("1");
  const sets = useQuery({
    queryKey: ["evaluate", "sets"],
    queryFn: ({ signal }) => getEvaluationSets(signal),
    retry: false,
  });
  const key = (item: { id: string; version: string }) => `${item.id}@${item.version}`;
  const set = sets.data?.find((item) => key(item) === setKey) ?? sets.data?.[0];
  const supported = VERSIONS.filter((v) => set?.capability_versions.includes(v));
  const version = supported.includes(selectedVersion) ? selectedVersion : supported[0];
  const withTerms = version === "0.2.0";
  const glossaries = useQuery({
    queryKey: ["glossary", "versions", PLAYGROUND],
    queryFn: ({ signal }) => getGlossaries(PLAYGROUND, signal),
    enabled: withTerms,
    retry: false,
  });
  const published = glossaries.data?.versions.filter(
    (v) => v.status === "published" && v.language === set?.locale,
  ) ?? [];
  const glossary = published.find((v) => v.glossary === (reference ?? glossaries.data?.active))?.glossary;
  const targets = useQuery({
    queryKey: ["evaluate", version],
    queryFn: ({ signal }) => previewProofread(version!, signal),
    enabled: !!version,
    retry: false,
  });
  const start = useStart(session);

  const listed = targets.data?.targets ?? [];
  const allowed = listed.filter((target) => target.allowed).map((target) => target.model);
  const chosen = picked?.filter((name) => allowed.includes(name)) ?? allowed.slice(0, 1);
  const planned = set ? set.cases * chosen.length * Number(repeats) : 0;
  const failed = sets.error ?? targets.error;

  function choose(model: string, on: boolean) {
    const next = new Set(on ? [...chosen, model] : chosen.filter((other) => other !== model));
    setPicked(listed.map((target) => target.model).filter((other) => next.has(other)));
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>New run</CardTitle>
        <CardDescription>
          The plan is fixed when the run starts. The run continues when you close this page, and it lets normal work go
          first.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-6">
        {failed && <FormError>The choices could not be loaded. {explain(failed)}</FormError>}
        {(sets.isPending || targets.isLoading) && <p role="status">Loading the sets and models…</p>}
        {set && (
          <section aria-labelledby="set" className="grid gap-2">
            <h3 id="set" className="text-sm font-medium">
              Example set
            </h3>
            <RadioGroup aria-labelledby="set" value={key(set)} onValueChange={setSetKey}>
              {sets.data!.map((item) => (
                <Field key={key(item)} className="grid-cols-[auto_1fr] items-start gap-x-3 gap-y-1">
                  <RadioGroupItem value={key(item)} className="border-muted-foreground" />
                  <FieldLabel className="wrap-anywhere">
                    {item.title}, version {item.version}
                  </FieldLabel>
                  <FieldDescription className="col-start-2">
                    {item.cases} synthetic texts for {item.capability_id}: {item.clean} clean, {item.contradictory} with{" "}
                    {item.expected_errors} expected errors, {item.ambiguous} ambiguous and not scored.
                  </FieldDescription>
                </Field>
              ))}
            </RadioGroup>
            {supported.length === 0 && <FormError>No supported proofreading version is available.</FormError>}
            {supported.length > 1 && (
              <div className="mt-4 grid gap-2">
                <h3 id="comparison-version" className="text-sm font-medium">Capability version</h3>
                <RadioGroup aria-labelledby="comparison-version" value={version} onValueChange={setSelectedVersion}>
                  {supported.map((v) => (
                    <Field key={v} className="grid-cols-[auto_1fr] items-center gap-x-3">
                      <RadioGroupItem value={v} className="border-muted-foreground" />
                      <FieldLabel>{v} {v === "0.2.0" ? "with terminology" : "contradictions only"}</FieldLabel>
                    </Field>
                  ))}
                </RadioGroup>
              </div>
            )}
            {withTerms && (
              <Field className="mt-3">
                <FieldLabel>Evaluate glossary</FieldLabel>
                <Select value={glossary ?? null} onValueChange={(value) => setReference(String(value))}>
                  <SelectTrigger className="max-w-md" disabled={!published.length}>
                    <SelectValue placeholder="Choose a published version" />
                  </SelectTrigger>
                  <SelectContent>
                    {published.map((v) => (
                      <SelectItem key={v.glossary} value={v.glossary}>{v.glossary}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                {glossaries.isError && <FormError>{explain(glossaries.error)}</FormError>}
                <FieldDescription>
                  {glossaries.isPending ? "Loading versions…" : published.length
                    ? "Every repeat uses this version. Review term matches separately from contradictions."
                    : "Publish a glossary for Evaluate in the language of this set under Resources."}
                </FieldDescription>
              </Field>
            )}
          </section>
        )}
        {targets.isSuccess && (
          <section role="group" aria-labelledby="models" className="grid gap-3">
            <h3 id="models" className="text-sm font-medium">
              One or two local models
            </h3>
            {listed.length === 0 && <p>This device has no local text model, so there is nothing to run here.</p>}
            {listed.map((target) => {
              const on = chosen.includes(target.model);
              return (
                <Field key={target.model} className="grid-cols-[auto_1fr] items-start gap-x-3 gap-y-1">
                  <Checkbox
                    checked={on}
                    disabled={!target.allowed || (!on && chosen.length === 2)}
                    onCheckedChange={(checked) => choose(target.model, checked === true)}
                  />
                  <FieldLabel className="wrap-anywhere">{named(target)}</FieldLabel>
                  <FieldDescription className="col-start-2">
                    {target.default && "The device's own model. "}
                    {settings(target.thinking)}
                    {target.allowed ? "Allowed." : `Not allowed. ${reason(target.reason)}`}
                  </FieldDescription>
                </Field>
              );
            })}
          </section>
        )}
        <section aria-labelledby="repeats" className="grid gap-2">
          <h3 id="repeats" className="text-sm font-medium">
            Repeats
          </h3>
          <RadioGroup aria-labelledby="repeats" className="flex flex-wrap gap-6" value={repeats} onValueChange={setRepeats}>
            {REPEATS.map((value) => (
              <Field key={value} className="grid-cols-[auto_1fr] items-center gap-x-2">
                <RadioGroupItem value={value} className="border-muted-foreground" />
                <FieldLabel>{value}</FieldLabel>
              </Field>
            ))}
          </RadioGroup>
          <p className="text-sm text-muted-foreground">Repeats show how much the answers of one model vary.</p>
        </section>
        <div className="grid gap-3">
          {set && (
            <p role="status">
              {planned > 0
                ? `${planned} model calls planned: ${set.cases} texts × ${chosen.length} ${chosen.length === 1 ? "model" : "models"} × ${repeats} ${repeats === "1" ? "repeat" : "repeats"}. They run one at a time.`
                : "Choose at least one model."}
            </p>
          )}
          {start.isError && <FormError>{startError(start.error)}</FormError>}
          <Button
            className="justify-self-start"
            disabled={planned === 0 || !version || !!failed || (withTerms && (!glossary || glossaries.isError)) || start.isPending}
            onClick={() =>
              start.mutate({
                set_id: set!.id,
                set_version: set!.version,
                capability_version: version!,
                ...(withTerms && { glossary }),
                models: chosen,
                repeats: Number(repeats),
              })
            }
          >
            <Play aria-hidden /> Start run
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}

function Runs({ current }: { current?: string }) {
  const runs = useQuery({
    queryKey: ["evaluate", "runs"],
    queryFn: ({ signal }) => getEvaluationRuns(signal),
    retry: false,
    refetchInterval: (query) => (query.state.data?.some((run) => run.state === "running") ? 5_000 : false),
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>Earlier runs</CardTitle>
        <CardDescription>The latest 100 runs of all people on this site. The address of a run stays the same.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        {runs.isPending && <p role="status">Loading the runs…</p>}
        {runs.isError && <FormError>The runs could not be loaded. {explain(runs.error)}</FormError>}
        {runs.data?.length === 0 && <p>No run has been started yet.</p>}
        {runs.data && runs.data.length > 0 && (
          <div className="overflow-x-auto">
            <table aria-label="Earlier runs" className="w-full min-w-2xl text-start text-sm">
              <thead>
                <tr className="border-b">
                  {["Started", "State", "Models confirmed by the engine", "Set version", "Capability version", "Repeats"].map((name) => (
                    <th key={name} scope="col" className="py-2 pe-4 text-start font-medium">
                      {name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {runs.data.map((run) => (
                  <tr key={run.id} className="border-b align-top last:border-0">
                    <th scope="row" className="py-2 pe-4 text-start font-normal">
                      <a
                        href={link(run.id)}
                        aria-current={run.id === current ? "true" : undefined}
                        className="underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-ring aria-[current=true]:font-semibold"
                      >
                        {when(run.created_at)}
                      </a>
                      <span className="block text-muted-foreground">by {person(run.created_by)}</span>
                    </th>
                    <td className="py-2 pe-4">
                      <Badge variant="outline">{STATES[run.state]}</Badge>
                      <span className="mt-1 block text-muted-foreground tabular-nums">
                        {run.finished} of {run.planned}
                      </span>
                    </td>
                    <td className="wrap-anywhere py-2 pe-4">
                      {run.targets.map((target) => (
                        <span key={target.slot} className="block">
                          {target.slot}: {named(target)}{" "}
                          <span className="text-muted-foreground">
                            ({target.confirmed_models.join(", ") || "not confirmed yet"})
                          </span>
                        </span>
                      ))}
                    </td>
                    <td className="py-2 pe-4">{run.set.version}</td>
                    <td className="wrap-anywhere py-2 pe-4">
                      {run.capability_version}
                      {run.glossary && <span className="block text-muted-foreground">{run.glossary}</span>}
                    </td>
                    <td className="py-2 pe-4">{run.repeats}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
