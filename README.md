# InboxPilot Agentic AI

Minimal demo platform and app for agentic orchestration.

## Structure

- App/: agent services, tools, orchestrator, Docker compose
- Platform/: UI and deployment controller

## Quick start

```bash
bash run.sh
```

- Platform UI: http://localhost:8080
- Orchestrator API: http://localhost:8000 (after deployment)

The platform UI lets you upload the App zip, configure ports, deploy the app, and run a demo email flow.

To deploy, zip the App folder and upload it in the UI.
