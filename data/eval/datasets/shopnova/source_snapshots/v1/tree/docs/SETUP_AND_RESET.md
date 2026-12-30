# ShopNova ERPNext — Setup and Reset

## Isolation

- Docker Compose project name: `shopnova-erp`
- Path: `/Users/oie/development/shopnova-erp/frappe_docker`
- Custom app Git repo: `/Users/oie/development/shopnova-erp/apps/shopnova`
- Not linked to Kernector containers, volumes, or production code

## Start

```bash
cd /Users/oie/development/shopnova-erp/frappe_docker
docker compose -p shopnova-erp -f .devcontainer/docker-compose.yml up -d
docker compose -p shopnova-erp -f .devcontainer/docker-compose.yml exec frappe bash
# inside container:
cd /workspace/development
python installer.py --frappe-branch version-16  # accept erpnext version-16
# mount / install shopnova app (host path bind or get-app)
bench --site development.localhost install-app shopnova
bench --site development.localhost execute shopnova.scripts.seed_phase2.run --kwargs "{'scenario':'phase2'}"
cd frappe-bench && FRAPPE_BIND_ADDR=0.0.0.0 bench start
```

## Reset scenario data

```bash
bench --site development.localhost execute shopnova.scripts.seed_phase2.run --kwargs "{'scenario':'phase2'}"
```

## Capture Phase-2 screenshots

```bash
cd /Users/oie/development/shopnova-erp/apps/shopnova
SHOPNOVA_URL=http://127.0.0.1:8000 python playwright/capture_phase2.py
```

## Stop / wipe

```bash
docker compose -p shopnova-erp -f .devcontainer/docker-compose.yml down
# full wipe including DB volume:
docker compose -p shopnova-erp -f .devcontainer/docker-compose.yml down -v
```
