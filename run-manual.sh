#!/bin/bash
# run-manual.sh - Start all AnsibleTower services manually
# Based on the README instructions, each service should be started in a separate terminal.
# On a single machine you can use nohup or '&' to run them all together.

set -e

cd "$(dirname "$0")"

# Create required directories for Redis (default config expects these)
mkdir -p redis_data/redis.pid_dir redis_data/redis.log_dir

echo "=== Starting Redis server ==="
redis-server --daemonize yes \
             --pidfile redis_data/redis.pid_dir/redis.pid \
             --logfile redis_data/redis.log_dir/redis.log \
             --port 6379

echo "=== Waiting for Redis to be ready ==="
sleep 3

echo "=== Starting Flask web server ==="
source .venv/bin/activate
nohup python run.py > flask.log 2>&1 &
FLASK_PID=$!
echo "Flask started with PID $FLASK_PID"

echo "=== Waiting for Flask to be ready ==="
sleep 3

echo "=== Starting Celery worker ==="
source .venv/bin/activate
CELERY_WORKER=1 nohup celery -A celery_worker.celery worker --loglevel=info > celery_worker.log 2>&1 &
WORKER_PID=$!
echo "Celery worker started with PID $WORKER_PID"

sleep 2

echo "=== Starting Celery beat (scheduler) ==="
source .venv/bin/activate
CELERY_WORKER=1 nohup celery -A celery_worker.celery beat --loglevel=info > celery_beat.log 2>&1 &
BEAT_PID=$!
echo "Celery beat started with PID $BEAT_PID"

echo ""
echo "=== All services started ==="
echo "Redis: running (check 'redis-cli ping')"
echo "Flask app: http://localhost:5000 (PID $FLASK_PID)"
echo "Celery worker: background tasks (PID $WORKER_PID)"
echo "Celery beat: scheduled jobs (PID $BEAT_PID)"
