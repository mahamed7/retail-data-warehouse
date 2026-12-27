# Put the shop service on a server

One Ubuntu server (22.04 or 24.04) with 4 GB of memory or more. The scripts work with any hosting company.
GitHub Actions runs all of this on a throwaway machine: set up, sign up by email, upload, alert, update, delete
everything, restore ([server-e2e.yml](../.github/workflows/server-e2e.yml)).

## What you need first

1. **A server**, and a **web address** (domain) whose `A` record points to it.
2. **An email service** with SMTP. Prove there that the web address is yours, or sign-up emails end up in spam.
3. **Storage for backups at another company** than the server's. Anything [restic](https://restic.net) can use: S3-compatible
   storage is the simplest.
4. Optional but wise: an **outside heartbeat** service. It warns you when this server goes silent, which the server
   cannot do itself.

## Set up

On the server:

```bash
git clone https://github.com/mahamed7/retail-data-warehouse.git
cd retail-data-warehouse
sudo bash deploy/setup.sh
```

It asks for the details above, makes all other passwords itself, turns on the firewall and automatic security updates,
installs Docker, starts everything and sends you a test alert. HTTPS certificates come and renew by themselves.

**Then copy `deploy/.env` to a safe place outside the server.** Without `DUKAAN_BACKUP_PASSWORD` nobody, you included, can
open the backups. Never put this file in Git or in a chat.

To change a setting later, edit `deploy/.env` and run `sudo bash deploy/setup.sh` again. Do not change the database
passwords there: the database keeps the first ones.

## Every day

| | |
| --- | --- |
| Get a new version | `sudo bash deploy/update.sh` (makes a backup first) |
| Is everything running? | `cd deploy && sudo docker compose ps` |
| Read the messages of the imports | `cd deploy && sudo docker compose logs --tail 100 worker` |
| Make a backup now | `cd deploy && sudo docker compose exec backup bash /usr/local/bin/backup.sh now` |
| See the backups | `sudo bash deploy/restore.sh --list` |

## Alerts

You get an email, in English, when: the accounts database does not answer; the import worker stopped (after 3 minutes, or up
to 23 if it died in the middle of a file); a file waits for more than 30 minutes; an import failed on our side; the last good
backup is over 26 hours old; or the disk is nearly full. One email per problem, again after a day if it is still there, and
one when it is over. They hold no shop's data. `https://<your address>/healthz/` answers `ok` for uptime checkers.

## Backups

Every night at 02:00 server time, encrypted before they leave the server: accounts, uploaded files and dashboards. It keeps 7 daily, 4 weekly
and 3 monthly ones, so **deleted customer data stays in the backups for up to about 3 months**. The shops' own sales
databases are not included, because each upload builds its shop's database again.

**Restore on the same server:** `sudo bash deploy/restore.sh`

**Restore on a new server:** run `setup.sh` there with the *same* backup storage and backup password, then `restore.sh`.
Practise this once before real shops depend on it. A backup nobody has restored is only a hope.

## How it is protected

- Only SSH, HTTP and HTTPS are open. The database and the website itself can only be reached through the proxy.
- The import worker opens files from strangers, so it has no internet, no root, a read-only system, and a database user
  that cannot open the accounts.
- Log messages are short-lived (15 MB per part), because a failed import can log rows with customers' names.
- Use SSH keys instead of a password for the server. The script does not change how you sign in.
- Keep the files, the server and the backups in countries your customers' data may go to.
