# Production deployment (Oracle Cloud Always Free)

Guide to running the application on a free Oracle VM, with HTTPS and a free `*.duckdns.org` domain.

## 1. Overview

```
internet ──443──▶ Caddy ──/api/*, /health──▶ api (FastAPI) ──▶ db (PostgreSQL)
                    └────── everything else ─▶ web (Next.js)
```

Everything runs in containers on the same VM, defined in [`deploy/docker-compose.prod.yml`](../deploy/docker-compose.prod.yml).

| Piece | Choice | Notes |
|---|---|---|
| Server | Ampere A1 VM (ARM64), Ubuntu 24.04 | 2 OCPU and 12 GB (half of the free limit) |
| HTTPS and proxy | Caddy | Obtains and renews the Let's Encrypt certificate by itself |
| Domain | DuckDNS | Free subdomain `your-name.duckdns.org` |
| Database | PostgreSQL 16 in a container | Persistent volume on the VM |
| Backups | Backblaze B2 | Phase 3 (until then, see [section 9](#9-manual-backup-until-phase-3)) |

**Only Caddy is exposed to the internet** (ports 80 and 443). The database sits on an internal Docker network with no route to the outside.

## 2. Assumptions and limitations

- **Free-tier limits change.** Check them at [Always Free Resources](https://docs.oracle.com/iaas/Content/FreeTier/resourceref.htm). At the time of writing: up to 4 Ampere A1 OCPUs and 24 GB of RAM in total, 200 GB of storage (the boot volume counts) and 10 TB/month of outbound traffic.
- **Idle VMs can be reclaimed.** Oracle's documentation says idle *Always Free* VMs may be reclaimed (CPU 95th percentile below 20% over 7 days; there may be further criteria). A lightly used application like this one fits that profile. This is a known trade-off of staying on the free plan. The mitigation is to keep backups **outside** Oracle (phase 3) and to be able to rebuild everything on a new VM from this guide.
- **Google must accept the domain.** Sign-in is Google-only, so `*.duckdns.org` has to be accepted as an authorized JavaScript origin. This is not guaranteed, which is why it is step 0.
- **Capacity.** In popular regions, creating the ARM VM can fail with "Out of capacity".
- Menu names in the Oracle and Google consoles change often. The paths below are indicative.

## 3. Step 0: test the domain with Google (before anything else)

1. On [duckdns.org](https://www.duckdns.org), sign in and create a subdomain, for example `my-expenses`. The IP can stay whatever it proposes; you fix it later.
2. In the [Google Cloud Console](https://console.cloud.google.com/) → *APIs & Services* → *Credentials*, open your OAuth Client ID (type *Web application*).
3. Under *Authorized JavaScript origins* add `https://my-expenses.duckdns.org` and save.

If it fails with something like *"Invalid Origin: must end with a public top-level domain"*, DuckDNS cannot be used for Google sign-in: stop here and pick an alternative (an own domain, a few euros per year) before investing time in the rest.

## 4. Oracle account and VM

1. **Account:** sign up at [oracle.com/cloud/free](https://www.oracle.com/cloud/free/). A card is requested for verification (a temporary hold may appear). **Choose the home region carefully**: it cannot be changed and the *Always Free* resources only exist there. Do not upgrade to *Pay As You Go* if you want to stay free.
2. **Create the VM** (*Compute → Instances → Create instance*):
   - Image: **Canonical Ubuntu 24.04**.
   - Shape: **VM.Standard.A1.Flex**, 2 OCPU, 12 GB.
   - Boot volume: the default (50 GB).
   - SSH key: paste your **public** key. If you have none: `ssh-keygen -t ed25519` and use the `.pub` file.
   - On "Out of capacity": try another availability domain, try later, or use 1 OCPU and 6 GB.
3. **Fixed IP:** under *Networking → IP management → Reserved public IPs* reserve an IP and attach it to the VM. Without it the IP can change and the DNS record stops pointing at the right place.
4. **Network:** the *Security List* of the VM's subnet (*Networking → Virtual cloud networks → your VCN → Security Lists*) must allow ingress for:

   | Port | Source | Purpose |
   |---|---|---|
   | 22/tcp | Your IP if it is fixed; otherwise `0.0.0.0/0` (SSH accepts keys only) | SSH |
   | 80/tcp | `0.0.0.0/0` | Certificate validation and redirect to HTTPS |
   | 443/tcp and 443/udp | `0.0.0.0/0` | HTTPS (and HTTP/3) |

## 5. Prepare the VM

Connect: `ssh ubuntu@<reserved-ip>`.

```bash
# Updates and automatic security updates
sudo apt update && sudo apt -y upgrade
sudo apt -y install unattended-upgrades

# Confirm SSH only accepts keys (should print "passwordauthentication no")
sudo sshd -T | grep -E 'passwordauthentication|permitrootlogin'

# Docker (official repository)
sudo apt -y install ca-certificates curl
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}") stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt update
sudo apt -y install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo docker run --rm hello-world
```

Security note: Docker publishes ports **bypassing** the system `ufw`/`iptables`. What protects the VM is (1) the Oracle Security List and (2) the fact that only Caddy publishes ports. Do not add `ports:` to the other services.

## 6. Point DuckDNS at the VM

1. On [duckdns.org](https://www.duckdns.org), in your subdomain's *current ip* field, enter the **reserved IP** and click *update ip*.
2. Confirm (it can take a few minutes): `nslookup my-expenses.duckdns.org` should return the reserved IP.

DuckDNS only provides the **DNS record** (name → IP); it knows nothing about HTTP or HTTPS. HTTPS is provided by Caddy on the VM, which also redirects plain HTTP to HTTPS.

Because the IP is reserved (fixed), you never need DuckDNS's update API or its account token. Do not store the token in the repository or in `deploy/.env`. If it is ever exposed, regenerate it on the DuckDNS page: whoever holds it can repoint your subdomain, and could then obtain a valid certificate for it.

## 7. First start (manual)

Until the deploy workflow exists (phase 2), the images are built on the VM itself.

```bash
# 1) Get the code. Private repository: create a read-only deploy key
ssh-keygen -t ed25519 -N "" -C "expense-tracker-vm" -f ~/.ssh/expense_deploy
cat ~/.ssh/expense_deploy.pub
#    GitHub → repository → Settings → Deploy keys → Add deploy key (WITHOUT "write access")
GIT_SSH_COMMAND='ssh -i ~/.ssh/expense_deploy -o IdentitiesOnly=yes' \
  git clone git@github.com:<github-user>/expense-tracker.git
cd expense-tracker
git config core.sshCommand 'ssh -i ~/.ssh/expense_deploy -o IdentitiesOnly=yes'

# 2) Configuration (the .env stays on the VM, never in git)
cd deploy
cp .env.example .env && chmod 600 .env
nano .env        # fill in everything that says CHANGE_ME, and DOMAIN
```

To generate the secrets: `openssl rand -hex 24` (POSTGRES_PASSWORD) and `openssl rand -hex 48` (SECRET_KEY).

```bash
# 3) Build and start (a few minutes the first time)
sudo env GIT_COMMIT=$(git rev-parse --short HEAD) docker compose -f docker-compose.prod.yml up -d --build
```

For a public repository the deploy key is not needed: clone over HTTPS. After the first release, run `git checkout v1.0.0` before step 3 to run exactly that version.

## 8. Verify and operate

```bash
sudo docker compose -f docker-compose.prod.yml ps          # all "healthy"/"running"
curl https://my-expenses.duckdns.org/health                 # {"status":"ok","version":"1.0.0","commit":"..."}
sudo docker compose -f docker-compose.prod.yml logs -f api  # API logs (Ctrl+C to leave)
```

Open `https://my-expenses.duckdns.org` in the browser and sign in with Google.

| Task | How |
|---|---|
| Change a variable | Edit `deploy/.env` and run `sudo docker compose -f docker-compose.prod.yml up -d` (only recreates what changed) |
| Change `SECRET_KEY` | Same. It signs every user out |
| Restart a service | `sudo docker compose -f docker-compose.prod.yml restart api` |
| Check disk usage | `df -h /` and `sudo docker system df` |
| Monitoring | Optional: a free uptime monitor (for example UptimeRobot) checking `https://<domain>/health` |

## 9. Manual backup (until phase 3)

Until automatic backups exist, take one before any important change and copy it off the VM:

```bash
cd ~/expense-tracker/deploy
sudo docker compose -f docker-compose.prod.yml exec -T db \
  pg_dump -U expense_user -Fc expense_tracker > ~/backup-$(date +%F).dump
# on your computer:
scp ubuntu@<reserved-ip>:backup-YYYY-MM-DD.dump .
```

Restore into an empty Postgres: `pg_restore -U expense_user -d expense_tracker --clean --if-exists backup.dump`.

## 10. Troubleshooting

| Symptom | Likely cause |
|---|---|
| The browser warns about an invalid certificate / Caddy cannot get a certificate | Ports 80/443 are not open in the Security List, or the DNS record does not point at the VM's IP. Check `sudo docker compose -f docker-compose.prod.yml logs caddy` |
| `502 Bad Gateway` | The API or the frontend is still starting, or crashed. Check `ps` and the logs |
| The API restarts in a loop | A required variable is missing (the log says which): in production `SECRET_KEY` and `GOOGLE_CLIENT_ID` are mandatory |
| Google: `origin_mismatch` | `https://<domain>` is not in the Client ID's *Authorized JavaScript origins* |
| Sign-in refused (403) | Your email is not in `ALLOWED_EMAILS` |
| No response from outside, but it works from inside | Incomplete Security List. If it still fails, check the OS rules with `sudo iptables -L INPUT -n --line-numbers` (Oracle's Ubuntu images ship their own rules) |
| The VM disappeared or was stopped by Oracle | See [Assumptions and limitations](#2-assumptions-and-limitations). Recreate it with this guide and restore the latest backup |

## 11. Next phases

- **Phase 2:** a GitHub Actions workflow that, when a `vX.Y.Z` tag is pushed, tests, builds the `arm64` images, updates the VM and creates the Release. See [RELEASING.md](RELEASING.md).
- **Phase 3:** daily encrypted backup to Backblaze B2 with 180-day retention, and a monthly restore test.
