<<<<<<< HEAD
<div align="center">

# Maintenora

**Equipment maintenance and breakdown reporting for clinics, built mobile-first.**

![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)
![Django](https://img.shields.io/badge/Django-6.1-092E20?logo=django&logoColor=white)
![Tests](https://img.shields.io/badge/tests-30%20passing-brightgreen)
![License](https://img.shields.io/badge/license-MIT-blue)

</div>

Maintenora keeps track of a clinic's medical equipment and gives it a clear, measured path from
*"something is broken"* to *"it works again"*:

1. A nurse or doctor reports a breakdown from their phone in a few seconds.
2. A Telegram bot tags a technician in the technicians' group.
3. The technician accepts or refuses the job, follows the repair with notes, and closes it.
4. The app records how long it took to react and how long it took to fix.

> The user interface is in French. Code and documentation are in English.

<!--
Add screenshots to docs/screenshots/ and uncomment:

| Dashboard | Report a breakdown (phone) | Technician inbox (phone) |
|---|---|---|
| ![Dashboard](docs/screenshots/dashboard.png) | ![Report](docs/screenshots/report.png) | ![Inbox](docs/screenshots/inbox.png) |
-->

## Features

**Breakdown workflow**

- **Mobile-first report form**: equipment, priority (low / normal / urgent) and a description. The form accepts `?equipment=<id>`, so a QR code on a device can open it pre-filled.
- **Telegram notification** with a link to the ticket. The bot tags the technician with the fewest ongoing jobs, skipping anyone who already refused that ticket.
- **Accept or refuse**: the first technician to accept gets the job (atomic update, no double assignment). A refusal needs a reason, keeps the ticket open, and tags the next technician. If everyone refused, the group is told.
- **Repair tracking**: a timeline per ticket (reported, accepted, refused, notes, resolved). Closing a ticket requires a description of the repair.
- **Measured times**: response time (reported → accepted) and resolution time (reported → resolved).
- **Equipment status stays in sync**: an equipment item goes to "En panne" when reported and back to "Actif" only when it has no other open ticket.

**Equipment and maintenance**

- Equipment inventory with search and filters (name, serial number, category, location, status).
- Preventive maintenance schedule; completing a recurring task schedules the next one automatically.
- Dashboard with a health score per equipment item (from open tickets and overdue maintenance) and an alert for overdue maintenance.

## How a breakdown is handled

```mermaid
flowchart LR
    A[Nurse reports a breakdown] --> B[Equipment marked as down]
    B --> C[Telegram message tags the least loaded technician]
    C --> D{Technician decides}
    D -->|Accepts| E[In progress, notes added]
    D -->|Refuses with a reason| F[Next technician is tagged]
    F --> D
    E --> G[Resolved with repair notes and times]
    G --> H[Equipment back to active]
```

## Roles

| Role | Django group | Can |
|---|---|---|
| Medical staff | `medical_staff` | Report a breakdown, follow their own reports |
| Technician | `technician` | Inbox, accept / refuse, add notes, resolve, maintenance schedule, equipment details |
| Manager | superuser | Everything, including dashboard, equipment inventory and Django admin |

Anonymous visitors are redirected to the login page. Users without the right role get a 403 page.

## Tech stack

| Layer | Choice |
|---|---|
| Backend | Python, Django 6.1 (server-rendered templates) |
| Database | SQLite (development) |
| Frontend | Plain HTML and CSS, responsive, no JavaScript framework |
| Notifications | Telegram Bot API (standard library only, sent in a background thread) |
| Auth and roles | Django sessions and groups |
| Tests | Django test framework (30 tests) |

## Quick start

Run these from the folder that contains `manage.py`.

```bash
python3 -m venv env
source env/bin/activate            # Windows: env\Scripts\activate
pip install -r requirements.txt

python manage.py migrate
python manage.py seed_demo         # fictional demo data
python manage.py runserver
```

Open <http://127.0.0.1:8000/accounts/login/>.

To start over with fresh demo data: `python manage.py seed_demo --reset`
(only removes demo data, identified by serial numbers starting with `DEMO-`).

### Demo accounts

Password for every account: `demo1234` (demo only, never reuse it).

| Account | Role | Lands on |
|---|---|---|
| `infirmier1`, `infirmier2` | Medical staff | Report form |
| `tech_ahmed`, `tech_sara` | Technicians | Interventions inbox |
| `admin_demo` | Manager (superuser) | Dashboard |

### Try it in five minutes

1. Log in as `infirmier1`, open **Signaler une panne**, pick an equipment item and submit.
2. In a private window, log in as `tech_ahmed`: the ticket is in **À prendre**. Refuse it with a reason.
3. Log in as `tech_sara`: accept it, add a progress note, then mark it resolved with a repair description.
4. The ticket now shows the response time and the resolution time, and the equipment is active again.
5. Log in as `admin_demo` to see the dashboard and the equipment list.

## Use it from a phone

Your phone and computer must be on the same Wi-Fi network.

1. In `mysite/settings.py`, for development only: `ALLOWED_HOSTS = ["*"]`.
2. Find your computer's IP address (macOS: `ipconfig getifaddr en0`, Linux: `hostname -I`).
3. Start the server on all interfaces: `python manage.py runserver 0.0.0.0:8000`.
4. On the phone, open `http://<your-ip>:8000/accounts/login/`.

## Telegram notifications

Optional. Without configuration the app works normally and notifications are only written to the server log.

1. Create a bot with [@BotFather](https://t.me/BotFather) (`/newbot`) and copy the token.
2. Create a Telegram group, add the bot and your technicians, and send `/start` in the group.
3. Get the group id (a negative number) from `https://api.telegram.org/bot<TOKEN>/getUpdates`.
4. In the Django admin, open **Technician profiles** and add each technician's Telegram username so they can be tagged.
5. Set the environment variables (see `.env.example`) and restart the server:

```bash
export TELEGRAM_BOT_TOKEN="<token>"
export TELEGRAM_CHAT_ID="<group id>"
export SITE_URL="http://<your-ip>:8000"
```

| Variable | Purpose |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Bot token from BotFather. Keep it secret. |
| `TELEGRAM_CHAT_ID` | Id of the technicians' group |
| `SITE_URL` | Address used in the link sent in each message |

Telegram allows about 20 messages per minute in a group, which is far above what a clinic needs.

## Tests

```bash
python manage.py test polls.tests_workflow
```

The suite covers reporting, technician selection and tagging, first-come acceptance, refusals and re-tagging,
notes, resolution and measured times, access rules per role, login redirects, and the demo data command.

## Project structure

The app is called `polls` because the project started from the Django tutorial.

```
djangotutorial/
├── manage.py
├── requirements.txt
├── .env.example
├── mysite/                      # project settings and root URLs
└── polls/
    ├── models.py                # Equipment, Ticket, TicketUpdate, Maintenance, TechnicianProfile
    ├── views.py                 # dashboard, equipment, maintenance and the breakdown workflow
    ├── forms.py
    ├── urls.py
    ├── notifications.py         # Telegram messages and technician selection
    ├── context_processors.py    # role flags available in every template
    ├── admin.py
    ├── tests_workflow.py        # automated tests
    ├── management/commands/
    │   └── seed_demo.py         # demo data
    ├── migrations/
    └── front/                   # templates
        ├── 403.html
        ├── registration/login.html
        └── polls/               # base.html, dashboard.html, report_panne.html, ...
```

## Data and security notes

- **Never put patient data in a breakdown description.** Messages go through Telegram, and user names are personal data under Tunisian law 2004-63.
- Secrets (bot token, Django `SECRET_KEY`) must come from the environment, not from the repository.
- This is a proof of concept. Before real use: set `DEBUG = False`, a private `SECRET_KEY` and a strict `ALLOWED_HOSTS`, serve it over HTTPS (gunicorn and nginx), and move from SQLite to PostgreSQL with daily backups.
- A failed Telegram message is logged but not retried. The technician inbox in the app is always the source of truth.

## Roadmap

- [ ] Installable app on the phone home screen (PWA) and basic offline support
- [ ] One QR code per equipment item (the report form already supports pre-filling)
- [ ] Fallback notification by e-mail
- [ ] Monthly report of response and resolution times
- [ ] Production deployment guide (gunicorn, nginx, PostgreSQL)
- [ ] Rename the `polls` app to `maintenance`
- [ ] Audit log and multi-clinic support

## Contributing

Issues and pull requests are welcome. Please run `python manage.py test polls.tests_workflow` before opening a pull request.

## License

MIT. See the `LICENSE` file.

## Author

**[Your name]**: [GitHub](https://github.com/yassinehaddad438) · [LinkedIn](https://www.linkedin.com/in/yassine-haddad-0246b0379/)
=======
# Maintenora
>>>>>>> 787e3899f2f08abb81b8e0d3e1822d1200f34295
