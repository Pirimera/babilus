import { Alert, AlertDescription, Button, Field, FieldLabel, Input, PasswordInput } from "@publikit/ui";
import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { signIn, type Session } from "./api";
import { AuthPage, CodeField, explain, FormError } from "./auth-form";

const MESSAGES = {
  INVALID_CREDENTIALS: "The username, password or code is wrong. Each code works once, so wait for a new one.",
  INVALID_REQUEST: "Check the username, password and code.",
};

export function SignIn({ ready, onSignedIn }: { ready?: string; onSignedIn: (session: Session) => Promise<void> }) {
  const [code, setCode] = useState("");
  const attempt = useMutation({
    networkMode: "always",
    gcTime: 0,
    retry: false,
    mutationFn: signIn,
    onSuccess: onSignedIn,
    onError: () => setCode(""),
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    attempt.mutate({
      username: String(form.get("username")).trim().toLowerCase(),
      password: String(form.get("password")),
      code,
    });
  }

  return (
    <AuthPage title="Sign in" description="Use your console account and authenticator app.">
      {ready && !attempt.isError && (
        <Alert role="status">
          <AlertDescription>
            The account {ready} is ready. Sign in with the next code your app shows. It can take 30 seconds.
          </AlertDescription>
        </Alert>
      )}
      {attempt.isError && <FormError>{explain(attempt.error, MESSAGES)}</FormError>}
      <form className="grid gap-4" onSubmit={submit}>
        <Field>
          <FieldLabel>Username</FieldLabel>
          <Input
            name="username"
            autoComplete="username"
            autoCapitalize="none"
            spellCheck={false}
            defaultValue={ready}
            required
          />
        </Field>
        <Field>
          <FieldLabel>Password</FieldLabel>
          <PasswordInput name="password" autoComplete="current-password" required />
        </Field>
        <CodeField value={code} onChange={setCode} description="The six digits in your authenticator app." />
        <Button type="submit" disabled={attempt.isPending || code.length !== 6}>
          {attempt.isPending ? "Signing in…" : "Sign in"}
        </Button>
      </form>
      <a className="text-sm text-muted-foreground underline underline-offset-4" href="#setup">
        Set up an account with a token
      </a>
    </AuthPage>
  );
}
