# CAPA reminder scheduler

The LIMS API creates deduplicated **in-app** reminders at
`POST /api/capa-reminders/sweep`. The API does not start its own scheduler.
Run the standalone client `backend/scripts/run_capa_reminder_sweep.py` from
an external scheduler. This avoids duplicate in-process schedulers in
multi-worker deployments.

## Credentials and network

- Use an HTTPS LIMS URL.
- Create a dedicated service account with only the permissions needed to call
  the sweep endpoint (`nonconformities.manage`).
- Supply its short-lived/rotatable bearer token through the scheduler's secret
  environment facility. Never commit the token or put it in command-line args.
- Restrict outbound network access to the LIMS host and protect scheduler logs.

## Linux cron example

Install Python 3 on the scheduler host, then configure the following environment
variables in a root-/service-account-readable environment file (mode 0600):
`LIMS_BASE_URL` and `LIMS_ACCESS_TOKEN`.

Run every day at 08:00 local server time:

```cron
0 8 * * * . /etc/lims/capa-reminder.env && /usr/bin/python3 /opt/lims/backend/scripts/run_capa_reminder_sweep.py >> /var/log/lims-capa-reminder.log 2>&1
```

## Windows Task Scheduler

Create a daily task at 08:00 on the application/scheduler host:
- Program: the installed Python executable
- Arguments: the full path to `backend/scripts/run_capa_reminder_sweep.py`
- Start in: the repository root
- Configure `LIMS_BASE_URL` and `LIMS_ACCESS_TOKEN` as protected environment
  variables for the task's service account (do not save the token in a shared
  script or repository file).
- Enable task history and alert on non-zero exit codes.

The examples are deployment templates. Set the real internal URL, service
account, secret storage and schedule according to the site's validated
operating procedure. The sweep currently creates in-app reminders only; it
does not send email or SMS.
