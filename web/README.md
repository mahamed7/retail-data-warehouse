# Shop web app

Shop owners sign in, upload their Excel or CSV sales book and see their own private dashboard, in English or Somali.
It runs on your own computer today. It is **not ready for the internet yet**: see the end of this page.

| Folder | What it does |
| --- | --- |
| `accounts/` | sign-up and password reset by emailed link, limits on password guessing |
| `shops/` | shops, owners and staff, invitations, the private dashboard |
| `uploads/` | the upload page and the worker that imports files |
| `core/` | layout, Somali and English |

Who may see a shop is decided in one place, `shops/access.py`. Accounts and uploads live in the web app's own
database. Each shop's sales live in a PostgreSQL database of their own, made by `pipeline/run_shop.py`.

## Run it on your computer

You need Python 3.12 and PostgreSQL 16 (with the usual `PGHOST`, `PGPORT`, `PGUSER` and `PGPASSWORD`).
In PowerShell, from the `web` folder:

```powershell
pip install -r requirements.txt
$env:DUKAAN_DEBUG = "1"
python manage.py migrate
python manage.py runserver
```

In a second window, with the same variables, start the worker that imports the files:

```powershell
python manage.py run_imports
```

Open http://localhost:8000. Emails are printed in the first window, so copy the sign-up link from there.

## Tests

```powershell
pytest -n 2
python manage.py check_translations
```

After changing `locale/so/LC_MESSAGES/django.po`, run `python manage.py check_translations --compile`. CI also uploads
files for two shops through a real PostgreSQL (`tests/check_upload_end_to_end.py`).

## Before real shops use it

- A Somali speaker must check the Somali. Doubtful words are marked "check with a Somali speaker" in the `.po` file.
- Hosting: a server, a web address, an email service and storage for backups. [deploy/](../deploy/README.md) has the
  scripts for setup, backups and alerts.
- Local rules on keeping customers' names and phone numbers.

## Hosting

[deploy/](../deploy/README.md) does everything in this section. It is written down here for other ways of hosting.

Without `DUKAAN_DEBUG`, the website and the import worker refuse to start until the required variables are set.
`dukaan_web/settings.py` begins with the same list.

| Variable | Meaning |
| --- | --- |
| `DUKAAN_SECRET_KEY` | Required. Random, 50 characters or more: `python -c "import secrets; print(secrets.token_urlsafe(64))"` |
| `DUKAAN_ALLOWED_HOSTS` | Required. The site's host names, separated by commas; never `*`, because emailed links use them |
| `DUKAAN_EMAIL_HOST`, `DUKAAN_EMAIL_FROM` | Required. The SMTP server, and the sender's address. Sign-up depends on email |
| `DUKAAN_EMAIL_USER`, `DUKAAN_EMAIL_PASSWORD` | The SMTP account |
| `DUKAAN_EMAIL_SECURITY`, `DUKAAN_EMAIL_PORT` | `starttls` (default, 587), `ssl` (465) or `none` (25) |
| `DUKAAN_WEB_DATABASE` | The PostgreSQL database for accounts and uploads |
| `DUKAAN_WEB_DATABASE_USER`, `DUKAAN_WEB_DATABASE_PASSWORD` | Its own user. Without them it uses `PGUSER` and `PGPASSWORD` |
| `DUKAAN_ALERT_EMAIL`, `DUKAAN_HEARTBEAT_URL` | Who hears about problems, and an outside service that notices silence (`manage.py watch_service`) |
| `DUKAAN_TRUST_X_REAL_IP` | `1` only behind a proxy that always overwrites `X-Real-IP` |
| `DUKAAN_TRUST_X_FORWARDED_PROTO` | `1` only behind a proxy that always overwrites `X-Forwarded-Proto` |

**The proxy in front**

- It ends HTTPS, passes the original `Host` and overwrites `X-Forwarded-Proto`. Without the last variable above, the
  site then redirects to itself for ever.
- `REMOTE_ADDR` must be the visitor's true address: from the application server, or from `X-Real-IP` with the variable
  above. The app ignores `X-Forwarded-For`. If every visitor seems to come from the proxy, they share one limit of 50 failed sign-ins.
- It must limit the size of requests: a little over 20 MB for `/shops/<id>/uploads/new/` and 100 KB elsewhere. The app
  checks the stated size too, but only the proxy can stop a request that is slow or lies about it.

**The database users**

Imports read files that strangers made, so they must not be able to reach the accounts. Give them a user of their own
through `PGUSER` and `PGPASSWORD`. It makes a database for every shop, so it needs `CREATEDB`, and nothing else:

```sql
create role dukaan_web login password '...';
create role dukaan_imports login createdb nosuperuser password '...';
create database dukaan_web owner dukaan_web;
revoke connect on database dukaan_web from public;
```

**Logs**

When an import fails on our side, the worker logs what it printed. That can contain rows of a shop's sales, with
customers' names and phone numbers: let few people read the logs, and delete them after a short time.
