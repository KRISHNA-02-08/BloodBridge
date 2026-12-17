# BloodBridge

BloodBridge is a professional role-based blood bank management application built with Flask, SQLite for local development, and DynamoDB/SNS integration for AWS production deployment.

## Features

- Administrator, donor, and recipient dashboards
- Every member account can access both donor and recipient features
- Password hashing and Flask-Login sessions
- CSRF protection and role-based route authorization
- Donor profiles and availability
- Blood inventory and inventory transactions
- Blood requests, emergency priority, approvals and fulfillment
- Nearby request matching by city and blood group with donor notifications
- Donation records and audit logs
- In-app notifications and optional SNS publishing
- Chart.js analytics
- Persistent light and dark themes
- Responsive Bootstrap healthcare interface

> Blood compatibility and eligibility are coordination aids only. Clinical eligibility and blood issuance require qualified medical personnel.

## Architecture

```text
Browser -> Flask routes -> reusable database service -> SQLite/DynamoDB
                              |
                         SNS / CloudWatch
```

For production, EC2 runs Gunicorn behind Nginx. DynamoDB stores application records. The EC2 instance role grants DynamoDB and SNS permissions instead of embedding AWS credentials.

## Folder structure

```text
BloodBridge/
├── app/
│   ├── auth/ admin/ donor/ recipient/ main/ notifications/
│   ├── services/ static/ templates/
│   ├── database.py extensions.py models.py __init__.py
├── aws/
├── deployment/
├── tests/
├── requirements.txt
├── run.py
└── README.md
```

## Windows 11 setup

Install Python 3.11+ and VS Code. Open this folder in VS Code, then run:

```powershell
python -m venv venv
venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
if (-not (Test-Path .env)) {
    Copy-Item .env.example .env
    python -c "from pathlib import Path; import secrets; p=Path('.env'); p.write_text(p.read_text().replace('SECRET_KEY=', 'SECRET_KEY=' + secrets.token_urlsafe(48)))"
}
npm run dev
```

Open `http://127.0.0.1:5000`.
The generated `.env` file is local-only and ignored by Git. Keep it private, and
set a strong `SECRET_KEY` in the deployment environment before running in production.

The npm `dev` script is a lightweight launcher for the Flask app; it uses the
project virtual environment (`.venv` or `venv`) when present. No npm packages
need to be installed.

When opening this folder in VS Code, allow the `BloodBridge: Start server`
automatic task to start Flask and show its output in the integrated terminal.
If automatic tasks are disabled, run `Terminal: Run Task` and select
`BloodBridge: Start server`.

If PowerShell blocks activation, run:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

## Demo accounts

Development-only accounts are seeded automatically:

| Role | Email | Password |
|---|---|---|
| Administrator | admin@bloodbridge.demo | Admin@123 |
| Donor | donor@bloodbridge.demo | Donor@123 |
| Recipient | recipient@bloodbridge.demo | Recipient@123 |

Change or remove demo accounts before public deployment.

Every account, including administrators, has both a donor profile and a recipient profile. The registration choice only selects the first dashboard after login. Use the sidebar to switch between donating/responding to requests and submitting/tracking blood requests. Existing accounts receive any missing profile automatically at startup; accounts without a known blood group start unavailable as donors until they update their donor profile.

## Test three accounts at the same time

Normal browser tabs share the same session cookie, so logging in as a different user in a second tab changes the account in both tabs. This is correct web-session behavior.

Use an independent cookie session for each role:

1. Use one normal browser window for the administrator account.
2. Open a new **InPrivate/Incognito window** for the donor account.
3. Open another **InPrivate/Incognito window** or a separate browser profile for the recipient account.
4. Sign in to one role in each window.

In VS Code's browser preview, an independent Playwright context or a separate browser process is also required. Do not share sessions through application code or bypass login cookies; that would weaken role-based security.

## Appearance

Use the theme button on the landing page, sign-in/sign-up forms, or dashboard header to switch between light and dark. Your selection is saved in that browser's local storage and stays active when navigating between pages.

## AWS setup

AWS is not needed for local SQLite use.

1. Create an EC2 instance role with `aws/iam_policy.json`.
2. Configure region and DynamoDB prefix in `.env`.
3. Set `DATABASE_MODE=dynamodb` for production.
4. Run `python aws/create_tables.py` from an authenticated AWS CLI environment or EC2 role.
5. Run `python aws/sns_setup.py` to create an SNS topic and copy its ARN into `SNS_TOPIC_ARN`.
6. Never put AWS access keys in `.env`, source files, or the repository.

The EC2 role is the recommended credential mechanism. DynamoDB table definitions use pay-per-request billing. The production DynamoDB adapter is in `app/services/dynamo_service.py`; route operations use the SQLite local implementation unless a production repository is connected.

## Database design

| Entity | Partition key pattern | Relationships |
|---|---|---|
| users | `id` | Links to donor or recipient profile |
| donors | `id` / `user_id` | One profile per user |
| recipients | `id` / `user_id` | One profile per user |
| inventory | `blood_group` | Stock and expiry |
| blood_requests | `id` | `recipient_id` |
| donations | `id` | `donor_id` |
| notifications | `id` | `user_id` |
| audit_logs | `id` | acting `user_id` |

Production DynamoDB key design:

- Users: `PK=USER#<id>`
- Donors: `PK=DONOR#<id>`, `SK=PROFILE`
- Recipients: `PK=RECIPIENT#<id>`, `SK=PROFILE`
- Inventory: `PK=INVENTORY`, `SK=GROUP#<blood-group>`
- Requests: `PK=REQUEST#<id>`, GSI on recipient and status
- Donations: `PK=DONATION#<id>`, GSI on donor and date
- Notifications: `PK=USER#<id>`, `SK=NOTIFICATION#<timestamp>#<id>`
- AuditLogs: `PK=AUDIT`, `SK=<timestamp>#<id>`

Avoid scans for normal request flows. Use queries on partition keys and targeted GSIs.

## Testing

```powershell
pytest -q
```

## EC2 deployment

```bash
sudo apt update
sudo apt install -y python3 python3-venv nginx
sudo mkdir -p /opt/bloodbridge
cd /opt/bloodbridge
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
gunicorn --workers 3 --bind 127.0.0.1:8000 run:app
```

Copy `deployment/gunicorn.service` to `/etc/systemd/system/bloodbridge.service`, enable it, and copy `deployment/nginx.conf` to `/etc/nginx/sites-available/bloodbridge`. Use a real domain.

For HTTPS:

```bash
sudo apt install certbot python3-certbot-nginx
sudo certbot --nginx -d bloodbridge.example.com
```

## Monitoring

Send Gunicorn/application logs to CloudWatch through the CloudWatch Agent or standard EC2 logging. CloudWatch should monitor CPU, memory/disk, 5xx errors, Gunicorn restarts, and DynamoDB/SNS errors.

## Presentation summary

BloodBridge separates public pages, authentication, role dashboards, database operations, and AWS integrations. Users register, staff maintain inventory and process requests, and donors and recipients interact through authorized views. SQLite demonstrates the complete application locally; DynamoDB and SNS are production integrations activated through configuration and AWS credentials supplied by an IAM role.
