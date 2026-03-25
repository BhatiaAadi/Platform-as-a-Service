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
- App UI: http://localhost:8000 (after deployment)

The platform UI inspects an uploaded app zip, asks for ports based on the app config, and deploys the app.

To deploy, zip the App folder and upload it in the UI. The deployed app serves its own UI.
