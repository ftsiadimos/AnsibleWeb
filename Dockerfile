FROM python:3.12-slim

WORKDIR /app

# git is required by gitpython for project cloning/pulling
RUN apt-get update && apt-get install -y --no-install-recommends \
        git \
        openssh-client \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .

# psycopg2-binary for PostgreSQL support in production
RUN pip install --no-cache-dir -r requirements.txt psycopg2-binary

COPY . .

EXPOSE 1111

# gunicorn with eventlet worker — flask-socketio requires exactly 1 worker
CMD ["gunicorn", "--worker-class", "eventlet", "-w", "1", "--bind", "0.0.0.0:1111", "run:app"]
