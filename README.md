# InboxPilot Agentic AI

Minimal demo platform and app for agentic orchestration.

## Structure

- App/: agent/services/tool/model code + config.yaml + requirements.txt (no Docker artifacts)
- Platform/: UI and deployment controller

## Quick start

```bash
bash run.sh
```

- Platform UI: http://localhost:8080
- App UI: http://localhost:8000 (after deployment)

The platform UI inspects an uploaded app zip, asks for ports based on the app config, builds images, stores artifacts in MongoDB, and deploys from the repository.

Set `MONGODB_URI` (default: `mongodb://localhost:27017`) before starting platform.

To deploy, zip the App folder and upload it in the UI. The deployed app serves its own UI.
