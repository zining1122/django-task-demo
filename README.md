# Django Tasks Demo — Background Task Replacement for Celery

<p align="center">
  A practical demo showing how to use <strong>django-tasks + django-tasks-db</strong> as a database-backed alternative to Celery — built with Django 6.0, Django REST Framework, and SQLite.
</p>

---

## Guide
- :cn: [中文完整指南](django-tasks-guide.md) — 从安装到测试的完整教程
- :us: [English Guide](django-tasks-guide-en.md) — Complete tutorial from setup to testing

## Quick Start

```bash
# 1. Create and activate virtual environment
python -m venv .venv
.venv\Scripts\activate  # Windows
# source .venv/bin/activate  # Linux/Mac

# 2. Install dependencies
pip install "django>=6.0" djangorestframework django-tasks django-tasks-db

# 3. Run migrations
python manage.py migrate

# 4. Start worker (Terminal 1)
python manage.py db_worker --interval 1

# 5. Start API server (Terminal 2)
python manage.py runserver 8000
```

## API Endpoints

| Method | URL | Description |
|---|---|---|
| `GET` | `/api/products/` | Enqueue background list task |
| `POST` | `/api/products/` | Enqueue background create task |
| `PUT` | `/api/products/<id>/` | Enqueue background update task |
| `DELETE` | `/api/products/<id>/` | Enqueue background delete task |
| `GET` | `/api/tasks/<task_id>/` | Query task status & result |
| `GET` | `/api/products-direct/` | Sync product list (no task) |

## Usage Flow

```
Client                    API Server                 DB Worker                  Database
  |                           |                          |                          |
  |-- POST /api/products/ --->|                          |                          |
  |                           |-- INSERT task ---------->|                          |
  |<--- 202 {task_id} --------|                          |                          |
  |                           |                          |-- poll for new tasks --->|
  |                           |                          |<-- SELECT FOR UPDATE ----|
  |                           |                          |-- execute task --------->|
  |                           |                          |-- INSERT product ------->|
  |                           |                          |-- UPDATE task status --->|
  |                           |                          |                          |
  |-- GET /api/tasks/<id> --->|                          |                          |
  |                           |-- query task status ------------------------------->|
  |<--- {status, result} -----|                          |                          |
```

## Project Structure

```
task_demo/
├── manage.py
├── task_demo/
│   ├── settings.py
│   └── urls.py
├── api/
│   ├── models.py          # Product model
│   ├── tasks.py           # Background task definitions (CRUD)
│   ├── serializers.py     # DRF serializers
│   ├── views.py           # API views (enqueue + query)
│   └── urls.py            # API routes
├── django-tasks-guide.md     # Full guide (Chinese)
├── django-tasks-guide-en.md  # Full guide (English)
└── README.md                 # This file
```

## Key Dependencies

| Package | Version | Purpose |
|---|---|---|
| Django | 6.0.5 | Web framework with built-in task system |
| django-tasks | 0.12.0 | Task framework |
| django-tasks-db | 0.12.0 | Database-backed task queue (the Celery replacement) |
| djangorestframework | 3.17.1 | REST API |

## Why This Over Celery?

- **No external broker** — no Redis, no RabbitMQ to install or maintain
- **Single dependency** — your existing database IS the queue
- **Observability** — tasks visible in Django Admin out of the box
- **Transactional** — enqueue tasks and write data in the same DB transaction
