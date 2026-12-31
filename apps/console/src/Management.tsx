import type { Session } from "./api";
import { Account, Users, Workspaces } from "./Access";
import { Models, Providers } from "./Catalog";
import { Playground, PromptLibrary, Routing, VoiceCatalog } from "./Configuration";
import { Hub } from "./Hub";
import { Audit, Jobs, Logs, System } from "./Operations";

export function Management({ page, session }: { page: string; session: Session }) {
  switch (page) {
    case "workspaces":
      return <Workspaces session={session} />;
    case "models":
      return <Models session={session} />;
    case "providers":
      return <Providers session={session} />;
    case "hub":
      return <Hub session={session} />;
    case "routing":
      return <Routing session={session} />;
    case "prompts":
      return <PromptLibrary session={session} />;
    case "voices":
      return <VoiceCatalog session={session} />;
    case "account":
      return <Account session={session} />;
    case "system":
      return <System session={session} />;
    case "jobs":
      return <Jobs session={session} />;
    case "users":
      return session.user.role === "admin" && <Users session={session} />;
    case "logs":
      return session.user.role !== "viewer" && <Logs />;
    case "audit":
      return session.user.role !== "viewer" && <Audit session={session} />;
    case "playground":
      return session.user.role !== "viewer" && <Playground session={session} />;
    default:
      return null;
  }
}
