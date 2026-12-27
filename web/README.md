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
- Hosting: HTTPS, a real email service (sign-up depends on it), backups, and alerts when the worker stops.
- Local rules on keeping customers' names and phone numbers.
