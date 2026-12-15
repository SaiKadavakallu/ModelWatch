# Backend operations

## Automatic retirement reminders

The Windows scheduled task `ModelLifecycleMonitor-RetirementReminders` runs
`send_retirement_reminders` hourly. It sends an automatic email to each due
deployment's `rep_email` while its retirement date is between today and 60
days away, including the exact number of days remaining. A unique
deployment/retirement-date record prevents successful reminders from being
sent twice; failed or interrupted attempts are retried while the retirement
date is still in the future.
Each email also includes relevant retirement/successor details and matching
Breaking or Warning API parameter changes for deployments in the same project.

The task uses Microsoft Graph configuration from `backend/.env`:
`TENANT_ID` or `AZURE_TENANT_ID`, `CLIENT_ID` or `AZURE_CLIENT_ID`,
`CLIENT_SECRET` or `AZURE_CLIENT_SECRET`, and `GRAPH_SENDER_EMAIL` (with the
existing sender aliases also accepted). Keep these values private.

The task starts when the computer is available after a missed schedule, but it
runs under the current Windows user and therefore requires that user to be
signed in. To register the task on this machine, run
`.\register_retirement_reminder_task.ps1` from the backend directory.
