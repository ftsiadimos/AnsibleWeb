#!/bin/bash

#############################################################################
# AnsibleWeb Installation Script for RHEL 10
# This script installs the AnsibleWeb application and its dependencies
#############################################################################

set -e

# Colors for output
RED=$'\033[0;31m'
GREEN=$'\033[0;32m'
YELLOW=$'\033[1;33m'
BLUE=$'\033[0;34m'
NC=$'\033[0m' # No Color

# Configuration
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_USER="${APP_USER:-ansibleweb}"
APP_GROUP="${APP_GROUP:-ansibleweb}"
VENV_DIR="${APP_DIR}/venv"
PROJECTS_ROOT="${PROJECTS_ROOT:-/opt/ansibleweb/projects}"
PYTHON_VERSION="3.11"
PYTHON_CMD="python3"
PYTHON_PKG="python3"
PYTHON_DEVEL_PKG="python3-devel"

#############################################################################
# Helper Functions
#############################################################################

log_info() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

log_success() {
    echo -e "${GREEN}[✓]${NC} $1"
}

log_warn() {
    echo -e "${YELLOW}[WARN]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

check_root() {
    if [[ $EUID -ne 0 ]]; then
        log_error "This script must be run as root"
        exit 1
    fi
}

check_rhel() {
    if ! grep -qi "red hat\|rhel\|centos" /etc/os-release 2>/dev/null; then
        log_warn "This script is designed for RHEL/CentOS systems"
        read -p "Continue anyway? (y/n) " -n 1 -r
        echo
        if [[ ! $REPLY =~ ^[Yy]$ ]]; then
            exit 1
        fi
    fi
}

validate_app_dir() {
    if [[ "$APP_DIR" == /root/* || "$APP_DIR" == /root ]]; then
        log_error "Application directory '$APP_DIR' is under /root."
        log_error "The service user cannot traverse /root, so ansibleweb.service will fail with CHDIR."
        log_info "Move the project to a non-root location such as /opt/ansibleweb or set APP_DIR to a directory owned by the application user."
        exit 1
    fi
}

validate_projects_root() {
    if [[ "$PROJECTS_ROOT" == /root/* || "$PROJECTS_ROOT" == /root ]]; then
        log_error "PROJECTS_ROOT '$PROJECTS_ROOT' is under /root."
        log_info "Use a non-root path such as /opt/ansibleweb/projects or /srv/ansibleweb/projects."
        exit 1
    fi
    if [[ "$PROJECTS_ROOT" == /home/* ]]; then
        log_warn "PROJECTS_ROOT '$PROJECTS_ROOT' is under /home."
        log_warn "Ensure this path is owned by the application user or set PROJECTS_ROOT to a dedicated service directory."
    fi
}

check_command() {
    if ! command -v "$1" &> /dev/null; then
        return 1
    fi
    return 0
}

select_python_packages() {
    # Prefer an installed or available Python 3.11+ interpreter.
    if command -v python3 >/dev/null 2>&1; then
        if python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)' >/dev/null 2>&1; then
            PYTHON_CMD="python3"
            PYTHON_PKG="python3"
            PYTHON_DEVEL_PKG="python3-devel"
            return
        fi
    fi

    for candidate in python3.14 python3.13 python3.12 python3.11 python3; do
        if dnf list available "$candidate" >/dev/null 2>&1; then
            PYTHON_CMD="$candidate"
            if [[ "$candidate" == python3 ]]; then
                PYTHON_PKG="python3"
                PYTHON_DEVEL_PKG="python3-devel"
            else
                PYTHON_PKG="$candidate"
                PYTHON_DEVEL_PKG="${candidate}-devel"
            fi
            return
        fi
    done

    log_error "Unable to find Python 3.11 or newer on this system. Install Python 3.11+ manually or enable the appropriate repository."
    exit 1
}

verify_python_version() {
    if ! command -v "$PYTHON_CMD" >/dev/null 2>&1; then
        log_error "Python interpreter '$PYTHON_CMD' is not available after installation."
        exit 1
    fi

    if ! "$PYTHON_CMD" -c 'import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)' >/dev/null 2>&1; then
        log_error "Installed Python interpreter '$PYTHON_CMD' is not version 3.11 or newer."
        exit 1
    fi
}

#############################################################################
# Installation Functions
#############################################################################

install_system_dependencies() {
    log_info "Installing system dependencies..."
    
    select_python_packages
    
    # Update package manager
    dnf update -y
    
    # Install development tools
    dnf groupinstall -y "Development Tools"
    
    # Install required packages
    dnf install -y \
        "$PYTHON_PKG" \
        "$PYTHON_DEVEL_PKG" \
        git \
        valkey \
        gcc \
        make \
        openssl-devel \
        libffi-devel \
        postgresql-devel \
        mariadb-devel \
        ansible-core \
        curl \
        wget
    
    log_success "System dependencies installed"
}

create_app_user() {
    log_info "Setting up application user..."
    
    if ! id "$APP_USER" &>/dev/null; then
        useradd -r -s /bin/bash -d "$APP_DIR" "$APP_USER"
        log_success "Created user: $APP_USER"
    else
        log_warn "User $APP_USER already exists"
    fi
}

setup_directories() {
    log_info "Setting up directories..."
    
    validate_projects_root
    
    # Create project directories
    mkdir -p "$PROJECTS_ROOT"
    mkdir -p "$APP_DIR/logs"
    mkdir -p "$APP_DIR/tmp"
    
    # Set permissions
    chown -R "$APP_USER:$APP_GROUP" "$APP_DIR"
    chown -R "$APP_USER:$APP_GROUP" "$PROJECTS_ROOT"
    chmod 755 "$PROJECTS_ROOT"
    
    log_success "Directories created and configured"
}

setup_virtual_environment() {
    log_info "Setting up Python virtual environment..."
    
    if [ -d "$VENV_DIR" ]; then
        log_warn "Virtual environment already exists at $VENV_DIR"
        read -p "Recreate it? (y/n) " -n 1 -r
        echo
        if [[ $REPLY =~ ^[Yy]$ ]]; then
            rm -rf "$VENV_DIR"
        else
            return
        fi
    fi
    
    "$PYTHON_CMD" -m venv "$VENV_DIR"
    chown -R "$APP_USER:$APP_GROUP" "$VENV_DIR"
    
    log_success "Virtual environment created"
}

install_python_packages() {
    log_info "Installing Python packages..."
    
    verify_python_version
    
    # Activate venv and install requirements
    source "$VENV_DIR/bin/activate"
    
    pip install --upgrade pip setuptools wheel
    
    if [ -f "$APP_DIR/requirements.txt" ]; then
        pip install -r "$APP_DIR/requirements.txt"
        log_success "Python packages installed from requirements.txt"
    else
        log_warn "requirements.txt not found"
    fi
    
    deactivate
}

create_env_file() {
    log_info "Creating .env file..."
    
    if [ -f "$APP_DIR/.env" ]; then
        log_warn ".env file already exists"
        read -p "Overwrite it? (y/n) " -n 1 -r
        echo
        if [[ ! $REPLY =~ ^[Yy]$ ]]; then
            return
        fi
    fi
    
    cat > "$APP_DIR/.env" << EOF
# Flask Configuration
FLASK_ENV=production
FLASK_APP=run.py
SECRET_KEY=change-me-in-production-$(openssl rand -hex 32)

# Database Configuration
DATABASE_URL=sqlite:///ansibleweb.db

# Celery Configuration
CELERY_BROKER_URL=redis://localhost:6379/0
CELERY_RESULT_BACKEND=redis://localhost:6379/1

# Projects Root
PROJECTS_ROOT=$PROJECTS_ROOT

# Mail Configuration (optional)
MAIL_SERVER=smtp.gmail.com
MAIL_PORT=587
MAIL_USE_TLS=True
MAIL_USERNAME=your-email@gmail.com
MAIL_PASSWORD=your-app-password

# Flask-SocketIO Configuration
SOCKETIO_MESSAGE_QUEUE=redis://localhost:6379/2

# Ansible Configuration
ANSIBLE_HOST_KEY_CHECKING=False
EOF
    
    chown "$APP_USER:$APP_GROUP" "$APP_DIR/.env"
    chmod 600 "$APP_DIR/.env"
    
    log_success ".env file created - PLEASE UPDATE SECRET_KEY AND OTHER SETTINGS"
}

create_systemd_services() {
    log_info "Creating systemd service files..."
    
    # Flask/SocketIO Service
    cat > /etc/systemd/system/ansibleweb.service << EOF
[Unit]
Description=AnsibleWeb Flask Application
After=network.target valkey.service
Requires=valkey.service

[Service]
Type=notify
User=$APP_USER
Group=$APP_GROUP
WorkingDirectory=$APP_DIR
Environment="PATH=$VENV_DIR/bin:/usr/local/bin:/usr/bin:/bin"
EnvironmentFile=$APP_DIR/.env
ExecStart=$VENV_DIR/bin/gunicorn --worker-class eventlet -w 1 --bind 0.0.0.0:5000 --timeout 300 run:app
Restart=on-failure
RestartSec=10
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF
    
    # Celery Worker Service
    cat > /etc/systemd/system/ansibleweb-worker.service << EOF
[Unit]
Description=AnsibleWeb Celery Worker
After=network.target valkey.service
Requires=valkey.service

[Service]
Type=forking
User=$APP_USER
Group=$APP_GROUP
WorkingDirectory=$APP_DIR
Environment="PATH=$VENV_DIR/bin:/usr/local/bin:/usr/bin:/bin"
EnvironmentFile=$APP_DIR/.env
Environment="GIT_PYTHON_GIT_EXECUTABLE=/usr/bin/git"
Environment="GIT_PYTHON_REFRESH=quiet"
PIDFile=$APP_DIR/celery-worker.pid
ExecStart=$VENV_DIR/bin/celery -A celery_worker.celery worker --loglevel=info --concurrency=4 --pidfile=$APP_DIR/celery-worker.pid --logfile=$APP_DIR/logs/celery-worker.log --detach
ExecReload=/bin/kill -s HUP \$MAINPID
ExecStop=/bin/kill -s TERM \$MAINPID
Restart=on-failure
RestartSec=10
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF
    
    # Celery Beat Service
    cat > /etc/systemd/system/ansibleweb-beat.service << EOF
[Unit]
Description=AnsibleWeb Celery Beat Scheduler
After=network.target valkey.service
Requires=valkey.service

[Service]
Type=simple
User=$APP_USER
Group=$APP_GROUP
WorkingDirectory=$APP_DIR
Environment="PATH=$VENV_DIR/bin:/usr/local/bin:/usr/bin:/bin"
EnvironmentFile=$APP_DIR/.env
Environment="GIT_PYTHON_GIT_EXECUTABLE=/usr/bin/git"
Environment="GIT_PYTHON_REFRESH=quiet"
ExecStart=$VENV_DIR/bin/celery -A celery_worker.celery beat --loglevel=info
Restart=on-failure
RestartSec=10
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF
    
    # Valkey Service (ensure it's configured)
    systemctl daemon-reload
    
    log_success "Systemd service files created"
}

#############################################################################
# Service Management Functions
#############################################################################

enable_services() {
    log_info "Enabling services..."
    
    systemctl enable valkey.service
    systemctl enable ansibleweb.service
    systemctl enable ansibleweb-worker.service
    systemctl enable ansibleweb-beat.service
    
    log_success "Services enabled to start on boot"
}

start_services() {
    log_info "Starting services..."
    
    # Start Valkey first
    systemctl start valkey.service
    sleep 2
    
    # Start Flask app
    systemctl start ansibleweb.service
    sleep 2
    
    # Start Celery worker
    systemctl start ansibleweb-worker.service
    sleep 2
    
    # Start Celery beat
    systemctl start ansibleweb-beat.service
    
    log_success "All services started"
}

restart_services() {
    log_info "Restarting services..."
    
    systemctl restart valkey.service
    sleep 2
    
    systemctl restart ansibleweb.service
    sleep 2
    
    systemctl restart ansibleweb-worker.service
    sleep 2
    
    systemctl restart ansibleweb-beat.service
    
    log_success "All services restarted"
}

stop_services() {
    log_info "Stopping services..."
    
    systemctl stop ansibleweb-beat.service
    systemctl stop ansibleweb-worker.service
    systemctl stop ansibleweb.service
    systemctl stop valkey.service
    
    log_success "All services stopped"
}

check_service_status() {
    log_info "Service Status:"
    echo ""
    systemctl status valkey.service --no-pager || true
    echo ""
    systemctl status ansibleweb.service --no-pager || true
    echo ""
    systemctl status ansibleweb-worker.service --no-pager || true
    echo ""
    systemctl status ansibleweb-beat.service --no-pager || true
}

#############################################################################
# Display Usage
#############################################################################

show_usage() {
    cat << EOF
${BLUE}AnsibleWeb Installation Script${NC}

Usage: $0 [OPTION]

OPTIONS:
    install     Full installation (dependencies, venv, packages, services)
    enable      Enable services to start on boot
    start       Start all services
    restart     Restart all services
    stop        Stop all services
    status      Show service status
    help        Display this help message

EXAMPLES:
    $0 install                  # Full installation
    $0 enable                   # Enable services on boot
    $0 start                    # Start services
    $0 restart                  # Restart services
    $0 stop                     # Stop services
    $0 status                   # Check service status

ENVIRONMENT VARIABLES:
    APP_USER                Set application user (default: ansibleweb)
    APP_GROUP               Set application group (default: ansibleweb)
    PROJECTS_ROOT           Set projects root directory (default: /opt/ansibleweb/projects)

EOF
}

#############################################################################
# Main Installation Flow
#############################################################################

full_install() {
    log_info "Starting full installation..."
    echo ""
    
    check_root
    check_rhel
    validate_app_dir
    validate_projects_root
    
    install_system_dependencies
    create_app_user
    setup_directories
    setup_virtual_environment
    install_python_packages
    create_env_file
    create_systemd_services
    
    echo ""
    log_success "Installation complete!"
    echo ""
    
    read -p "Enable services to start on boot? (y/n) " -n 1 -r
    echo
    if [[ $REPLY =~ ^[Yy]$ ]]; then
        enable_services
    fi
    
    read -p "Start services now? (y/n) " -n 1 -r
    echo
    if [[ $REPLY =~ ^[Yy]$ ]]; then
        start_services
        echo ""
        check_service_status
    fi
    
    echo ""
    log_info "Next steps:"
    echo "  1. Update .env file with your configuration: nano $APP_DIR/.env"
    echo "  2. View logs: journalctl -u ansibleweb -f"
    echo "  3. Access app: http://localhost:5000"
    echo ""
}

#############################################################################
# Main Script
#############################################################################

main() {
    case "${1:-help}" in
        install)
            full_install
            ;;
        enable)
            check_root
            enable_services
            ;;
        start)
            check_root
            start_services
            ;;
        restart)
            check_root
            restart_services
            ;;
        stop)
            check_root
            stop_services
            ;;
        status)
            check_service_status
            ;;
        help)
            show_usage
            ;;
        *)
            log_error "Unknown option: $1"
            show_usage
            exit 1
            ;;
    esac
}

# Run main function
main "$@"
