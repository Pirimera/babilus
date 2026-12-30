# Maintaining Babilus's coding agent instructions

[AGENTS.md](../../AGENTS.md) is the shared project guide. It covers decisions that apply across tasks. Each task has one playbook in [.agents/skills/](../../.agents/skills/). The repository's contributing instructions are separate from the proposed [capabilities](../capabilities/PACK.md) that Babilus will run for tenants.

## How clients find the instructions

| Client | Entry point in this repository | Workflow selection |
| --- | --- | --- |
| [Codex](https://learn.chatgpt.com/docs/agent-configuration/agents-md) | [AGENTS.md](../../AGENTS.md) from the repository root | [Project skills](https://learn.chatgpt.com/docs/build-skills) are discoverable in `.agents/skills/`. A matching local override can replace the guide for that directory. |
| [Claude Code](https://code.claude.com/docs/en/memory) | [CLAUDE.md](../../CLAUDE.md) imports the root guide. This also covers clients without native support for the shared filename. | Follow the relevant section of the guide and open its linked workflow. No duplicated Claude command library is required. |
| [Cursor](https://cursor.com/docs/context/rules) | [AGENTS.md](../../AGENTS.md) from the repository root | Use [Rules by change](../../AGENTS.md#rules-by-change) to select the relevant [project skills](https://cursor.com/docs/context/skills) in `.agents/skills/`. |
| [Gemini CLI](https://geminicli.com/docs/cli/gemini-md/) | [GEMINI.md](../../GEMINI.md) imports the root guide. | [Agent Skills](https://geminicli.com/docs/cli/skills/) supports the shared directory. |
| [GitHub Copilot](https://docs.github.com/en/copilot/reference/custom-instructions-support) | [Repository instructions](../../.github/copilot-instructions.md) point to the root guide. Agent file support varies by client. | Use [project skills](https://docs.github.com/en/copilot/concepts/customizations/agent-skills) where available. In a chat surface without file access, attach the guide and relevant workflow yourself. |
| Other coding clients | Give the client the repository root and `AGENTS.md` explicitly if needed. | Ask it to open the linked workflow. File discovery is a client feature, independent of the underlying model. |

Open a new session at the repository root after changing the guide. For a quick read-only check, ask the client to identify the default gateway, the planned runtime, the workflow for changing an API response, and whether selecting `vps-cpu` is sufficient for production. It should distinguish the Rust control plane from the Python workers, find [the API workflow](../../.agents/skills/add-api-endpoint/SKILL.md) and identify the current launcher constraint. No credentials or live services are needed.

## Where to edit

- For a cross-cutting invariant, change [AGENTS.md](../../AGENTS.md). For an implementation fact, prefer a link to the owning contract, config, CI workflow or runbook. Keep planned changes in the [roadmap](../roadmap/README.md).
- For a reusable procedure, edit or add `.agents/skills/<name>/SKILL.md` using the [Agent Skills format](https://agentskills.io/specification). Give it a matching lowercase name, a specific trigger description and a link from the guide's matching section. Use file-relative Markdown links and root-relative shell commands.
- Skills listed in [skills-lock.json](../../.agents/skills-lock.json) are shared across Pirimera projects and maintained in `Pirimera/agent-skills`. Change them there and install the new release with its `update` command. [skills.json](../../.agents/skills.json) selects them. The tests reject local edits. Put Babilus rules in the guide or a separate skill.
- Put area-specific requirements in [Rules by change](../../AGENTS.md#rules-by-change). Describe when each section applies so all clients can select it directly. Keep client entry points limited to importing or linking the shared guide.
- Keep private notes and local tool permissions outside tracked guidance. A personal `AGENTS.override.md` can shadow this guide. Check for overrides when diagnosing unexpected behavior. Repository text does not grant tool permissions.

## Validation

From the root with Python and PyYAML available, run

```bash
python3 -m unittest discover -s tools/ci -p 'test_agent_guidance.py' -v
```

[CI](../../.github/workflows/ci.yml) also discovers these tests through [validate-config.sh](../../tools/ci/validate-config.sh). They check the import files, skill catalog, links to guide sections and local paths. They do not execute the instructions or connect to a model. For changes to a workflow, also check its commands against the current source and test the relevant safe path.
