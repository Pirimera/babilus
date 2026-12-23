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
} from "@publikit/ui";
import { useQuery } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";

import { getReady } from "./api";

export function App() {
  const ready = useQuery({
    queryKey: ["ready"],
    queryFn: ({ signal }) => getReady(signal),
    retry: false,
  });

  return (
    <main className="mx-auto flex max-w-3xl flex-col gap-6 p-6">
      <header className="flex items-center justify-between gap-4">
        <h1 className="text-2xl font-semibold">Babilus console</h1>
        <Button variant="outline" disabled={ready.isFetching} onClick={() => void ready.refetch()}>
          <RefreshCw aria-hidden /> Refresh
        </Button>
      </header>
      {ready.isPending && <p role="status">Checking the gateway…</p>}
      {ready.isError && (
        <Alert variant="destructive" role="alert">
          <AlertTitle>Gateway status unavailable</AlertTitle>
          <AlertDescription>{ready.error.message}</AlertDescription>
        </Alert>
      )}
      {ready.isSuccess && (
        <Card>
          <CardHeader>
            <CardTitle>{ready.data.ready ? "Gateway is ready" : "Gateway is not ready"}</CardTitle>
            <CardDescription>
              Profile {ready.data.device_profile}
              {ready.data.maintenance_mode && ", maintenance mode is on"}
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-2">
            {Object.entries(ready.data.dependencies).map(([name, state]) => (
              <Badge key={name}>{`${name}: ${state}`}</Badge>
            ))}
          </CardContent>
        </Card>
      )}
    </main>
  );
}
