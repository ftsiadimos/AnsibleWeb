#!/bin/bash
# stop-manual.sh - Stop all AnsibleTower services started by run-manual.sh

set -e

cd "$(dirname "$0")"

echo "=== Stopping Flask web server ==="
for PID in $(pgrep -af "python run.py$" | grep -v grep | awk '{print $1}'); do
    echo "Stopping Flask (PID $PID)"
    kill "$PID" 2>/dev/null || true
done
sleep 3

echo "=== Stopping Celery worker ==="
for PID in $(pgrep -af "/celery.*worker$" | grep -v grep | awk '{print $1}'); do
    echo "Stopping Celery worker (PID $PID)"
    kill "$PID" 2>/dev/null || true
done
sleep 3

echo "=== Stopping Celery beat ==="
for PID in $(pgrep -af "/celery.*beat$" | grep -v grep | awk '{print $1}'); do
    echo "Stopping Celery beat (PID $PID)"
    kill "$PID" 2>/dev/null || true
done
sleep 3

echo "=== Stopping Redis server ==="
redis-cli SHUTDOWN NOSAVE 2>/dev/null || pkill redis-server

echo ""
echo "=== All services stopped ==="

# Clean up log files
rm -f flask.log celery_worker.log celery_beat.log redis_data/redis.pid_dir/redis.pid
