# Atlas University — Cloud Computing Project

A small dynamic university information portal (Flask + PostgreSQL) deployed in two
ways:

1. **IaaS / self-managed:** VirtualBox → Ubuntu VM → Docker Compose (web + database
   containers, private bridge network, persistent volume).
2. **PaaS:** Render web service + Render managed PostgreSQL.

The home page, departments, announcements and admin panel all read from and write
to PostgreSQL.

---

## Project structure

```
app.py                  Flask application (routes, auth, DB access, auto-init)
init.sql                Schema + seed data (idempotent, safe to re-run)
docker-compose.yml      Two-container deployment with persistent volume
Dockerfile              Web application image (Gunicorn)
requirements.txt        Pinned Python dependencies
templates/              Jinja templates (base layout, home, departments,
                        announcements, admin, error)
static/styles.css       Stylesheet
.env.example            Template for local environment variables
```

---

## Environment 1 — Ubuntu VM + Docker Compose

### 1. Create the VM (VirtualBox)

- New VM → Type: Linux, Version: Ubuntu (64-bit)
- **CPU:** 2 vCPU
- **RAM:** 4096 MB (4 GB)
- **Disk:** 25 GB, dynamically allocated
- **Network:** Adapter 1 → **Bridged Adapter** (recommended, see step 3)
- Install Ubuntu Server 22.04/24.04 LTS.

Justify these values in the report: enough headroom for the OS, Docker, PostgreSQL
and two Gunicorn workers, while staying within a typical laptop's resources.

### 2. Install Docker inside the VM

```bash
sudo apt update
sudo apt install -y ca-certificates curl gnupg
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg \
  | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
sudo chmod a+r /etc/apt/keyrings/docker.gpg
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo $VERSION_CODENAME) stable" \
  | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io \
  docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker "$USER"
newgrp docker
docker run --rm hello-world   # sanity check
```

> If `docker` still asks for sudo, log out and back in (or reboot) after `usermod`.

### 3. Network between host and VM

**Option A — Bridged (recommended).** The VM gets an address on your real LAN.

```bash
hostname -I        # e.g. 192.168.1.57
```

Access from the host: `http://192.168.1.57:5000`

**Option B — NAT + port forwarding.** Default NAT gives the VM `10.0.2.15`, which the
host cannot reach directly. In VirtualBox: *Settings → Network → Advanced → Port
Forwarding*, add:

| Name | Protocol | Host IP | Host Port | Guest IP | Guest Port |
|------|----------|---------|-----------|----------|------------|
| web  | TCP      | 127.0.0.1 | 5000    | 10.0.2.15 | 5000      |

Access from the host: `http://localhost:5000`

If the VM firewall is enabled:

```bash
sudo ufw allow 5000/tcp
```

### 4. Copy the project into the VM

```bash
# From the host (install OpenSSH in the VM first: sudo apt install openssh-server)
scp -r "C:\path\to\vsc" user@192.168.1.57:~/atlas-university
```

Alternatives: a VirtualBox shared folder (requires Guest Additions) or push to a
Git repository and `git clone` inside the VM.

### 5. Configure and start

```bash
cd ~/atlas-university
cp .env.example .env
nano .env          # change POSTGRES_PASSWORD and ADMIN_PASS

docker compose up -d --build
docker compose ps
```

The first build takes a few minutes. On startup the app waits for PostgreSQL, then
creates the schema and seed data automatically.

### 6. Verify

```bash
curl http://localhost:5000/health          # {"database":"up","status":"ok"}
docker compose logs -f web                 # follow application logs
docker compose exec db psql -U atlas -d atlas_university \
  -c "SELECT announcement_id, title FROM announcement;"
```

Open `http://<VM-IP>:5000` from the host. The admin panel is at `/admin`
(default credentials `admin` / `changeme`, or whatever is in `.env`).

### 7. Demonstrate persistence (required by the brief)

1. In the browser, add or edit an announcement in `/admin`.
2. Confirm it in PostgreSQL with the `psql` command above.
3. Restart or recreate the database container **without deleting the volume**:

```bash
docker compose restart db
# or recreate the container entirely:
docker compose rm -sf db
docker compose up -d db
```

4. Reload `/announcements` — the data is still there.

> Never run `docker compose down -v` for this test: `-v` deletes the volume and the
> data. `docker compose down` (no `-v`) is safe.

### 8. Everyday commands

```bash
docker compose up -d --build     # rebuild after code changes
docker compose logs -f web       # application logs
docker compose logs -f db        # database logs
docker compose exec web sh       # shell inside the web container
docker compose exec db psql -U atlas -d atlas_university
docker compose down              # stop (keeps volume)
```

### 9. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `permission denied ... docker.sock` | Run `sudo usermod -aG docker $USER`, then re-login. |
| `port is already allocated` | Change `"5000:5000"` in `docker-compose.yml` to e.g. `"8080:5000"`. |
| `password authentication failed` | `.env` password no longer matches the existing volume. Either restore the old value or reset with `docker compose down -v` (destroys data). |
| `relation "announcement" does not exist` | App init failed — check `docker compose logs web`; confirm the `db` healthcheck passed. |
| Host cannot reach `http://<IP>:5000` | Bridged adapter connected? `ufw` allows 5000? VM and host on the same subnet? |
| VM has no internet | VirtualBox adapter attached and set to Bridged/NAT. |

---

## Environment 2 — Render (PaaS)

1. Push the project to a Git repository (GitHub/GitLab).
2. **New → PostgreSQL** on Render. Choose the free plan and note the current
   limits (the free database expires after a period — check Render's docs).
3. Copy the **Internal Database URL**.
4. **New → Web Service**, connect the repository, runtime **Python 3**:
   - Build command: `pip install -r requirements.txt`
   - Start command: `gunicorn --bind 0.0.0.0:$PORT --workers 2 app:app`
5. Environment variables:
   - `DATABASE_URL` = the Internal Database URL
   - `ADMIN_USER` = your admin username
   - `ADMIN_PASS` = a strong password
6. Deploy. On first boot the app creates the schema and seed data from `init.sql`
   (no manual SQL needed). If you connect from outside Render, append
   `?sslmode=require` to the URL.

Verify at the public URL: home, departments, announcements, admin add/edit/delete,
and that data survives a restart.

> The free web service sleeps after inactivity, so the first request may be slow.

---

## Architecture notes (for the report)

- **Two services, one private network.** Only the `web` container publishes a port.
  PostgreSQL is reachable only as `db:5432` on the internal bridge network, which is
  why the database is not exposed externally.
- **Persistence.** Named volume `pgdata` is mounted at
  `/var/lib/postgresql/data`; container recreation keeps the data.
- **Configuration.** All secrets and connection details come from environment
  variables, so the same image runs in Compose and on Render.
- **IaaS vs PaaS.** In Environment 1 the team manages the VM, OS, Docker, network,
  database and backups. On Render the platform manages the host, OS and database
  engine; the team still owns the application, its configuration and its data.

## Known limitations

- Admin uses HTTP Basic authentication (fine for coursework; production would use
  sessions/HTTPS-only cookies and CSRF protection).
- No connection pool; a new connection is opened per request (acceptable at this
  scale).
