#!/bin/bash
# =============================================================================
# deploy.sh - TrueFit Full Stack Deployment Script
# Runs ON the GCP Compute Engine VM
# Usage: bash deploy.sh
# =============================================================================

set -euo pipefail

# ─── Colours ────
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

log()    { echo -e "${BLUE}[INFO]${NC}  $1"; }
success(){ echo -e "${GREEN}[OK]${NC}    $1"; }
warn()   { echo -e "${YELLOW}[WARN]${NC}  $1"; }
error()  { echo -e "${RED}[ERROR]${NC} $1"; exit 1; }

# =============================================================================
# ── CONFIGURATION ─────
# =============================================================================
REPO_URL="https://github.com/olaniyigeorge/truefit.ai.git"
APP_DIR="$HOME/truefit.ai"
FRONTEND_DIR="$APP_DIR/examples/truefit/frontend"
BACKEND_DIR="$APP_DIR/examples/truefit/backend"
BACKEND_MODULE="src.truefit_api.main:app"
BACKEND_PORT=8000
VM_USER=$(whoami)
NGINX_CONF="/etc/nginx/sites-available/truefit"
SERVICE_NAME="truefit-api"

# ===========================
# STEP 1: System Dependencies 
# ===========================
log "Installing system dependencies..."

export DEBIAN_FRONTEND=noninteractive

sudo apt-get update -qq
sudo apt-get install -y -qq \
    git curl wget build-essential \
    python3 python3-pip python3-venv python3-dev \
    nginx \
    postgresql-client \
    libpq-dev \
    redis-server

# Node.js 20.x
if ! command -v node &>/dev/null; then
    log "Installing Node.js 20..."
    curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash - > /dev/null
    sudo apt-get install -y -qq nodejs
fi

# Enable and start Redis
sudo systemctl enable redis-server > /dev/null
sudo systemctl start redis-server

if sudo systemctl is-active --quiet redis-server; then
    success "Redis is running"
else
    warn "Redis failed to start - check: sudo systemctl status redis-server"
fi

success "System dependencies ready  (node $(node -v), python $(python3 --version))"

# ============================
# STEP 2: Clone or Update Repo 
# ============================
if [ -d "$APP_DIR/.git" ]; then
    log "Repo exists - pulling latest changes..."
    git -C "$APP_DIR" pull origin main
else
    log "Cloning repo..."
    git clone "$REPO_URL" "$APP_DIR"
fi

success "Repo up to date"

# Preserve a legacy production environment if the app was deployed from apps/.
LEGACY_ENV="$APP_DIR/apps/backend/.env"
if [ -f "$LEGACY_ENV" ] && [ ! -f "$BACKEND_DIR/.env" ]; then
    log "Moving .env from the old apps/backend location..."
    cp "$LEGACY_ENV" "$BACKEND_DIR/.env"
fi

# ============================================
# STEP 3: Backend - Python venv + dependencies 
# ============================================
log "Setting up Python virtual environment..."

cd "$BACKEND_DIR"

if [ ! -d "venv" ]; then
    python3 -m venv venv
fi

source venv/bin/activate

pip install --upgrade pip -q

if [ -f "requirements.txt" ]; then
    pip install -r requirements.txt -q
elif [ -f "pyproject.toml" ]; then
    pip install . -q
else
    error "No requirements.txt or pyproject.toml found in $BACKEND_DIR"
fi

pip install uvicorn -q

deactivate
success "Backend dependencies installed"

# ===========================================
# STEP 4: Validate backend + frontend config
# ===========================================
if [ ! -f "$BACKEND_DIR/.env" ]; then
    if [ -f "$BACKEND_DIR/.env.example" ]; then
        warn ".env not found - copying from .env.example as a template"
        cp "$BACKEND_DIR/.env.example" "$BACKEND_DIR/.env"
    else
        error "No production .env or .env.example found in $BACKEND_DIR"
    fi
else
    success ".env file found"
fi

if [ ! -f "$FRONTEND_DIR/.env" ]; then
    if [ -f "$FRONTEND_DIR/.env.example" ]; then
        warn "Frontend .env not found - copying .env.example as a template"
        cp "$FRONTEND_DIR/.env.example" "$FRONTEND_DIR/.env"
    else
        error "No frontend .env or .env.example found in $FRONTEND_DIR"
    fi
fi

"$BACKEND_DIR/venv/bin/python" "$APP_DIR/scripts/prepare-production-env.py" \
    "$BACKEND_DIR/.env" "$FRONTEND_DIR/.env" "$FRONTEND_DIR"

# =================================
# STEP 5: Backend - systemd service
# =================================
log "Configuring systemd service for FastAPI..."

sudo tee /etc/systemd/system/${SERVICE_NAME}.service > /dev/null <<EOF
[Unit]
Description=TrueFit FastAPI Backend
After=network.target

[Service]
User=${VM_USER}
WorkingDirectory=${BACKEND_DIR}
EnvironmentFile=${BACKEND_DIR}/.env
ExecStart=${BACKEND_DIR}/venv/bin/uvicorn ${BACKEND_MODULE} --host 127.0.0.1 --port ${BACKEND_PORT} --workers 2
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable "$SERVICE_NAME" > /dev/null
sudo systemctl restart "$SERVICE_NAME"

sleep 2

if sudo systemctl is-active --quiet "$SERVICE_NAME"; then
    success "FastAPI service is running"
else
    error "FastAPI service failed to start. Run: sudo journalctl -u $SERVICE_NAME -n 50"
fi

# =========================================
# STEP 6: Durable asynchronous eval worker
# =========================================
log "Configuring interview evaluation worker..."

sudo tee /etc/systemd/system/truefit-evaluation-worker.service > /dev/null <<EOF
[Unit]
Description=TrueFit asynchronous interview evaluation worker
After=network-online.target redis-server.service
Wants=network-online.target

[Service]
Type=simple
User=${VM_USER}
WorkingDirectory=${BACKEND_DIR}
EnvironmentFile=${BACKEND_DIR}/.env
ExecStart=${BACKEND_DIR}/venv/bin/python -m src.truefit_workers.evaluation_worker
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable truefit-evaluation-worker.service > /dev/null
sudo systemctl restart truefit-evaluation-worker.service
sleep 2
if sudo systemctl is-active --quiet truefit-evaluation-worker.service; then
    success "Evaluation worker is running"
else
    error "Evaluation worker failed to start. Run: sudo journalctl -u truefit-evaluation-worker -n 50"
fi

# ==================================
# STEP 7: Frontend - install + build
# ==================================
log "Building React frontend..."

cd "$FRONTEND_DIR"
corepack enable
corepack prepare pnpm@10 --activate
pnpm install --frozen-lockfile
pnpm build

if [ -d "$FRONTEND_DIR/dist" ]; then
    FRONTEND_BUILD="$FRONTEND_DIR/dist"
elif [ -d "$FRONTEND_DIR/build" ]; then
    FRONTEND_BUILD="$FRONTEND_DIR/build"
else
    error "Frontend build output not found (expected dist/ or build/)"
fi

success "Frontend built -> $FRONTEND_BUILD"

# ==========================================
# STEP 8: Nginx - serve frontend + proxy API
# ==========================================
log "Configuring Nginx..."

EXTERNAL_IP=$(curl -s ifconfig.me)

sudo tee "$NGINX_CONF" > /dev/null <<EOF
server {
    listen 80;
    server_name ${EXTERNAL_IP} _;

    root ${FRONTEND_BUILD};
    index index.html;

    location / {
        try_files \$uri \$uri/ /index.html;
    }

    location /api/ {
        proxy_pass http://127.0.0.1:${BACKEND_PORT}/api/;
        proxy_http_version 1.1;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_read_timeout 300s;
    }

    location /ws/ {
        proxy_pass http://127.0.0.1:${BACKEND_PORT}/api/v1/ws/;
        proxy_http_version 1.1;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host \$host;
        proxy_read_timeout 3600s;
    }
}
EOF

sudo ln -sf "$NGINX_CONF" /etc/nginx/sites-enabled/truefit
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl restart nginx
success "Nginx configured and restarted"

# ============================
# STEP 9: Fail-fast health checks
# ============================
log "Running health checks..."
sleep 3

if redis-cli ping | grep -q "PONG"; then
    success "Redis is responding"
else
    error "Redis health check failed - check: sudo systemctl status redis-server"
fi

HEALTH_OK=0
for attempt in $(seq 1 12); do
    if curl --fail --silent --show-error http://127.0.0.1/api/v1/health -o /tmp/truefit-health.json \
        && python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if d.get("status")=="ok" else 1)' /tmp/truefit-health.json; then
        HEALTH_OK=1
        break
    fi
    sleep 5
done
if [ "$HEALTH_OK" -ne 1 ]; then
    cat /tmp/truefit-health.json 2>/dev/null || true
    error "Backend dependency health check failed. Check API logs and production settings."
fi
success "Backend dependencies healthy"

if ! sudo systemctl is-active --quiet truefit-evaluation-worker.service; then
    error "Evaluation worker is not active"
fi
success "Evaluation worker is active"

if curl --fail --silent --show-error http://127.0.0.1/ -o /dev/null; then
    success "Nginx is serving the frontend"
else
    error "Nginx frontend health check failed"
fi

# ====
# Done 
# ====
echo ""
echo -e "${GREEN}============================================${NC}"
echo -e "${GREEN}  TrueFit deployed successfully!${NC}"
echo -e "${GREEN}============================================${NC}"
echo ""
echo -e "  🌐 Frontend:   http://${EXTERNAL_IP}"
echo -e "  🔌 API:        http://${EXTERNAL_IP}/api"
echo -e "  📖 API Docs:   http://${EXTERNAL_IP}/api/docs"
echo -e "  🔁 WebSockets: ws://${EXTERNAL_IP}/ws"
echo ""
echo -e "Useful commands:"
echo -e "  sudo systemctl status ${SERVICE_NAME}    # API status"
echo -e "  sudo journalctl -u ${SERVICE_NAME} -f    # API logs"
echo -e "  sudo journalctl -u truefit-evaluation-worker -f  # evaluation logs"
echo -e "  sudo systemctl status nginx              # Nginx status"
echo ""
