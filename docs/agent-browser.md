# Agent Browser Guide

Use this when shell automation reaches a real browser-owned boundary.

## Install and setup
- Keep installation guidance minimal here; browser tooling changes faster than the core agent workflow.
- If your environment already exposes a browser-capable agent or tool, use that first.
- If not, use an authorized native alternative or follow the host's safe installation guidance when installation is within scope.
- For `agent-browser`, start from the upstream project: `https://github.com/vercel-labs/agent-browser`.

## Good fit
- OAuth consent screens and third-party login approval
- Shopify app install, re-auth, or scope upgrade prompts in admin
- Final visual verification after the shell-driven change is already in place

## Bad fit
- Repo edits, searches, validation, or routine CLI workflows
- API calls, background jobs, or state you can inspect faster from shell tooling
- Long exploratory browsing without a clear blocker to clear

## Default pattern
- Try shell-first implementation and validation.
- Switch to the browser only for the narrow blocked step.
- Capture the minimum evidence needed.
- Return to shell tooling immediately for the rest of the flow.
- Use design/image generation separately when the task is concepting rather than validating the implemented UI.

## Evidence to capture
- Exact page or prompt reached
- Action taken and why it was needed
- Resulting state change, token grant, install completion, or visible success/failure
- Any follow-up shell command or URL that confirms the browser step worked

## Shopify re-auth example
- Shell flow hits a missing-scope or expired-session boundary.
- Open the Shopify admin re-auth/install prompt.
- Stop for browser-owned authorization; let the user approve scopes or complete the install when required.
- Return to shell validation and confirm the app can continue the intended API flow.

## GitHub or SaaS OAuth example
- CLI or local app redirects to an OAuth consent screen.
- Stop for browser-owned authorization; let the user approve the requested access.
- Return to the shell or app callback flow and confirm the authenticated operation now succeeds.

## Guardrails
- Keep the browser session scoped to the blocker you are clearing.
- Do not collect secrets or grant access without authorization.
- Do not turn browser work into the primary operating environment.
- Prefer reproducible notes over screenshots unless visuals are the point.
- Do not use browser work as the default path for asset generation, icon drafting, wireframe ideation, or palette exploration; use the design/image workflow for that.
- If the browser step expands beyond a narrow unblock, stop and document the new scope explicitly.
