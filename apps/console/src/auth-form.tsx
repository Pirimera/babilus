import {
  Alert,
  AlertDescription,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Field,
  FieldDescription,
  FieldLabel,
  OTPInput,
  OTPInputGroup,
  OTPInputSlot,
} from "@publikit/ui";
import type { ReactNode } from "react";

import { ApiError } from "./api";

export function AuthPage({ title, description, children }: { title: string; description: ReactNode; children: ReactNode }) {
  return (
    <main className="mx-auto flex min-h-dvh max-w-md flex-col justify-center gap-6 p-6">
      <h1 className="text-center text-2xl font-semibold">Babilus console</h1>
      <Card>
        <CardHeader>
          <CardTitle>{title}</CardTitle>
          <CardDescription>{description}</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4">{children}</CardContent>
      </Card>
    </main>
  );
}

export function CodeField({
  value,
  onChange,
  description,
}: {
  value: string;
  onChange: (code: string) => void;
  description: string;
}) {
  return (
    <Field>
      <FieldLabel>Authenticator code</FieldLabel>
      <OTPInput
        maxLength={6}
        pattern="digits"
        passwordManagerPolicy="allow"
        value={value}
        onValueChange={(code) => onChange(code)}
        required
      >
        <OTPInputGroup>
          {Array.from({ length: 6 }, (_, index) => (
            <OTPInputSlot key={index} index={index} />
          ))}
        </OTPInputGroup>
      </OTPInput>
      <FieldDescription>{description}</FieldDescription>
    </Field>
  );
}

export function FormError({ children }: { children: ReactNode }) {
  return (
    <Alert variant="destructive" role="alert">
      <AlertDescription>{children}</AlertDescription>
    </Alert>
  );
}

function wait(seconds = 60) {
  if (seconds < 60) return `${seconds} seconds`;
  const minutes = Math.ceil(seconds / 60);
  return minutes === 1 ? "a minute" : `${minutes} minutes`;
}

/** Explains failures that sign-in and setup share. `messages` covers the codes of one form. */
export function explain(error: Error, messages: Record<string, string> = {}): string {
  if (!(error instanceof ApiError)) return "The gateway cannot be reached. Check the connection and try again.";
  const specific = error.code && messages[error.code];
  if (specific) return specific;
  switch (error.code) {
    case "SIGN_IN_LIMITED":
      return `Too many attempts. Try again in ${wait(error.retryAfter)}.`;
    case "ORIGIN_REJECTED":
      return `The gateway does not accept this address. Add ${window.location.origin} to CONSOLE_ORIGIN.`;
    case "AUTH_BACKEND_UNAVAILABLE":
      return "Sign-in is unavailable right now. Try again shortly.";
    default:
      return error.message;
  }
}
