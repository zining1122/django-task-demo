# Django Tasks Complete Guide

## Overview

This guide covers how to use **django-tasks** + **django-tasks-db** as a Celery replacement — a database-backed background task queue. No Redis or RabbitMQ required. Tasks are stored in the database and executed by a worker process that polls for new work.

**Core concept**: API endpoints receive requests, package time-consuming operations (CRUD, emails, data processing) as tasks, and immediately return a `task_id`. A background worker process executes tasks asynchronously. Clients poll task status and results via the `task_id`.

---

## 1. Environment Setup

### Version Requirements

| Component | Version | Notes |
|---|---|---|
| Python | 3.13.11 | |
| Django | 6.0.5 | Built-in Task framework (`django.tasks`) |
| django-tasks | 0.12.0 | Standalone task framework package |
| django-tasks-db | 0.12.0 | Database backend — the key to replacing Celery |
| djangorestframework | 3.17.1 | REST API framework |
| Database | SQLite3 | django-tasks-db also supports PostgreSQL / MySQL / SQLite |

### Create Virtual Environment

```bash
# Create virtual environment
python -m venv .venv

# Activate (Windows)
.venv\Scripts\activate

# Activate (Linux/Mac)
source .venv/bin/activate
```

### Install Dependencies

```bash
pip install "django>=6.0" djangorestframework django-tasks django-tasks-db
```

Verify installation:

```bash
pip show django          # Should show 6.0.x
pip show django-tasks    # Should show 0.12.0
pip show django-tasks-db # Should show 0.12.0
```

---

## 2. Create Django Project

```bash
django-admin startproject task_demo .
django-admin startapp api
```

Final project structure:

```
task_demo/
├── manage.py
├── task_demo/
│   ├── __init__.py
│   ├── settings.py
│   ├── urls.py
│   ├── asgi.py
│   └── wsgi.py
└── api/
    ├── __init__.py
    ├── models.py
    ├── tasks.py          # New: background task definitions
    ├── serializers.py    # New: DRF serializers
    ├── views.py
    └── urls.py           # New: API routes
```

---

## 3. Configure settings.py

### 3.1 Register Apps

```python
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'rest_framework',       # DRF
    'django_tasks',         # Task framework
    'django_tasks_db',      # Database backend (provides db_worker command + migrations)
    'api',                  # Our app
]
```

### 3.2 Configure Task Backend

```python
# django-tasks backend configuration (database-backed, for background execution)
TASKS = {
    "default": {
        "BACKEND": "django_tasks_db.backend.DatabaseBackend",
    },
}
```

**Configuration notes**:
- `"default"` is the backend alias, matching `@task(backend="default")`
- `DatabaseBackend` stores all tasks in the `django_tasks_database_dbtaskresult` table; workers fetch tasks via `SELECT FOR UPDATE SKIP LOCKED`
- Django 6.0 also ships with `ImmediateBackend` (synchronous execution) and `DummyBackend` (no-op storage), suitable only for dev/testing

### 3.3 Database Configuration (default SQLite, no changes needed)

```python
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}
```

---

## 4. Define the Model

[api/models.py](api/models.py):

```python
from django.db import models


class Product(models.Model):
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name
```

---

## 5. Define Background Tasks (tasks.py)

This is the core — use the `@task` decorator to turn ordinary Python functions into background tasks.

[api/tasks.py](api/tasks.py):

```python
from django_tasks import task
from .models import Product


@task(queue_name="default")
def create_product_task(name: str, description: str, price: str) -> dict:
    """Background task: create a product"""
    product = Product.objects.create(
        name=name,
        description=description,
        price=price,
    )
    return {"id": product.id, "name": product.name, "action": "created"}


@task(queue_name="default")
def update_product_task(product_id: int, name: str, description: str, price: str) -> dict:
    """Background task: update a product"""
    product = Product.objects.get(id=product_id)
    product.name = name
    product.description = description
    product.price = price
    product.save()
    return {"id": product.id, "name": product.name, "action": "updated"}


@task(queue_name="default")
def delete_product_task(product_id: int) -> dict:
    """Background task: delete a product"""
    product = Product.objects.get(id=product_id)
    product.delete()
    return {"id": product_id, "action": "deleted"}


@task(queue_name="default")
def list_products_task() -> list:
    """Background task: list all products"""
    products = Product.objects.values("id", "name", "description", "price", "created_at")
    result = []
    for p in products:
        result.append({
            "id": p["id"],
            "name": p["name"],
            "description": p["description"],
            "price": str(p["price"]),               # Decimal -> str
            "created_at": p["created_at"].isoformat(),  # datetime -> str
        })
    return result
```

### Key Points

1. **`@task` decorator parameters**:
   - `queue_name`: queue name, worker fetches tasks per queue
   - `priority`: priority (-100 to 100, higher = sooner), default 0
   - `backend`: backend alias, default `"default"`
   - `takes_context`: whether to receive a `TaskContext` (includes attempt count, etc.)

2. **Arguments and return values MUST be JSON-serializable** — django-tasks calls `json.dumps()` on enqueue and `json.loads()` on execution. Types like `Decimal`, `datetime`, `UUID` must be manually converted to `str`

3. **Calling convention**: `task_function.enqueue(arg1, arg2)` enqueues for background execution; `task_function(arg1, arg2)` calls the original function synchronously

4. **Variants**: use `.using()` to create copies with different parameters
   ```python
   urgent_create = create_product_task.using(priority=80, queue_name="urgent")
   urgent_create.enqueue(...)
   ```

---

## 6. Create DRF Serializers

[api/serializers.py](api/serializers.py):

```python
from rest_framework import serializers
from .models import Product


class ProductSerializer(serializers.ModelSerializer):
    class Meta:
        model = Product
        fields = ["id", "name", "description", "price", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class TaskEnqueueSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    description = serializers.CharField(default="", allow_blank=True)
    price = serializers.DecimalField(max_digits=10, decimal_places=2)


class TaskResultQuerySerializer(serializers.Serializer):
    task_id = serializers.CharField(max_length=64)
```

---

## 7. Create API Views

[api/views.py](api/views.py):

```python
from django_tasks import default_task_backend
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .models import Product
from .serializers import ProductSerializer, TaskEnqueueSerializer
from .tasks import (
    create_product_task,
    delete_product_task,
    list_products_task,
    update_product_task,
)


def _get_task_result(task_id: str):
    """Fetch task result via default_backend — supports cross-task lookup"""
    result = default_task_backend.get_result(task_id)
    return {
        "task_id": result.id,
        "status": result.status,
        "enqueued_at": result.enqueued_at,
        "started_at": result.started_at,
        "finished_at": result.finished_at,
        "return_value": result.return_value if result.status == "SUCCESSFUL" else None,
        "errors": [{"traceback": e.traceback} for e in result.errors] if result.errors else [],
    }


@api_view(["GET", "POST"])
def product_list_create(request):
    """
    GET:  Enqueue a background list task, return task_id
    POST: Enqueue a background create task, return task_id
    """
    if request.method == "GET":
        result = list_products_task.enqueue()
        return Response({
            "message": "List task enqueued",
            "task_id": result.id,
        }, status=status.HTTP_202_ACCEPTED)

    if request.method == "POST":
        serializer = TaskEnqueueSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        data = serializer.validated_data
        result = create_product_task.enqueue(
            name=data["name"],
            description=data.get("description", ""),
            price=str(data["price"]),
        )
        return Response({
            "message": "Create task enqueued",
            "task_id": result.id,
        }, status=status.HTTP_202_ACCEPTED)


@api_view(["PUT", "DELETE"])
def product_update_delete(request, product_id: int):
    """
    PUT:    Enqueue a background update task
    DELETE: Enqueue a background delete task
    """
    if not Product.objects.filter(id=product_id).exists():
        return Response({"error": "Product not found"}, status=status.HTTP_404_NOT_FOUND)

    if request.method == "PUT":
        serializer = TaskEnqueueSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        data = serializer.validated_data
        result = update_product_task.enqueue(
            product_id=product_id,
            name=data["name"],
            description=data.get("description", ""),
            price=str(data["price"]),
        )
        return Response({
            "message": "Update task enqueued",
            "task_id": result.id,
        }, status=status.HTTP_202_ACCEPTED)

    if request.method == "DELETE":
        result = delete_product_task.enqueue(product_id=product_id)
        return Response({
            "message": "Delete task enqueued",
            "task_id": result.id,
        }, status=status.HTTP_202_ACCEPTED)


@api_view(["GET"])
def task_result(request, task_id: str):
    """Query the status and result of a background task"""
    try:
        data = _get_task_result(task_id)
    except Exception:
        return Response(
            {"error": "Task not found or result unavailable"},
            status=status.HTTP_404_NOT_FOUND,
        )
    return Response(data)


@api_view(["GET"])
def product_list_direct(request):
    """Synchronous endpoint: list products directly (no background task)"""
    products = Product.objects.all()
    serializer = ProductSerializer(products, many=True)
    return Response(serializer.data)
```

### Key Design Decisions

1. **All write operations return `202 ACCEPTED` + `task_id`** — do not wait for task completion
2. **`_get_task_result` uses `default_task_backend.get_result()`** — instead of `create_product_task.get_result()`, because the latter validates the task function matches, causing cross-task lookup failures
3. **Synchronous fallback endpoint** `/api/products-direct/` — convenient for debugging

---

## 8. Configure URL Routing

[api/urls.py](api/urls.py):

```python
from django.urls import path
from . import views

urlpatterns = [
    path("products/", views.product_list_create, name="product-list-create"),
    path("products/<int:product_id>/", views.product_update_delete, name="product-update-delete"),
    path("tasks/<str:task_id>/", views.task_result, name="task-result"),
    path("products-direct/", views.product_list_direct, name="product-list-direct"),
]
```

[task_demo/urls.py](task_demo/urls.py):

```python
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/', include('api.urls')),
]
```

---

## 9. Database Migrations

```bash
python manage.py makemigrations
python manage.py migrate
```

Migrations create two tables:
- `api_product` — our Product model
- `django_tasks_database_dbtaskresult` — django-tasks-db task storage (provided by the `django_tasks_db` app)

---

## 10. Start Services

Two terminals are required:

### Terminal 1: Start Worker (Task Executor)

```bash
python manage.py db_worker --interval 1
```

Parameters:
- `--interval 1`: poll the database every 1 second for new tasks
- `--queue-name`: specify which queue to listen on, default `"default"`
- `--max-tasks`: max tasks to execute per poll cycle
- `--reload`: auto-reload on code changes (development mode)

### Terminal 2: Start API Server

```bash
python manage.py runserver 8000
```

---

## 11. API Endpoint Reference

| Method | URL | Description | Status Code |
|---|---|---|---|
| `GET` | `/api/products/` | Enqueue background list task | 202 |
| `POST` | `/api/products/` | Enqueue background create task | 202 |
| `PUT` | `/api/products/<id>/` | Enqueue background update task | 202 |
| `DELETE` | `/api/products/<id>/` | Enqueue background delete task | 202 |
| `GET` | `/api/tasks/<task_id>/` | Query task status and result | 200 / 404 |
| `GET` | `/api/products-direct/` | Sync product list (no task) | 200 |

---

## 12. Complete Testing Workflow

The following uses `curl`. Assumes services are running at `http://localhost:8000`.

### 12.1 Health Check

```bash
# Verify the server is running
curl -s http://localhost:8000/api/products-direct/
# Response: []
```

### 12.2 Create a Product (POST)

```bash
curl -s -X POST http://localhost:8000/api/products/ \
  -H "Content-Type: application/json" \
  -d '{"name":"Test Product","description":"A test item","price":"19.99"}'

# Response:
# {
#   "message": "Create task enqueued",
#   "task_id": "45cac44e-d219-4130-8120-950977536456"
# }
```

### 12.3 Query Task Status (GET /tasks/<id>)

```bash
curl -s http://localhost:8000/api/tasks/45cac44e-d219-4130-8120-950977536456/

# After worker executes:
# {
#   "task_id": "45cac44e-d219-4130-8120-950977536456",
#   "status": "SUCCESSFUL",
#   "enqueued_at": "2026-05-14T12:32:31.044156Z",
#   "started_at": "2026-05-14T12:32:31.226870Z",
#   "finished_at": "2026-05-14T12:32:31.231519Z",
#   "return_value": {"id": 1, "name": "Test Product", "action": "created"},
#   "errors": []
# }
```

### 12.4 Verify Data Persisted

```bash
curl -s http://localhost:8000/api/products-direct/

# Response:
# [{"id":1,"name":"Test Product","description":"A test item","price":"19.99",...}]
```

### 12.5 Update a Product (PUT)

```bash
curl -s -X PUT http://localhost:8000/api/products/1/ \
  -H "Content-Type: application/json" \
  -d '{"name":"Updated Product","description":"Updated desc","price":"39.99"}'

# Response:
# {
#   "message": "Update task enqueued",
#   "task_id": "2537049a-418c-4ee1-8916-7c57c15c170f"
# }
```

### 12.6 Background List Task (GET /products/)

```bash
curl -s http://localhost:8000/api/products/

# Response:
# {
#   "message": "List task enqueued",
#   "task_id": "2175c427-4df5-4706-aa4c-480476b52e20"
# }

# Query the list task result:
curl -s http://localhost:8000/api/tasks/2175c427-4df5-4706-aa4c-480476b52e20/

# Response:
# {
#   "task_id": "...",
#   "status": "SUCCESSFUL",
#   "return_value": [
#     {"id":1, "name":"Updated Product", "price":"39.99", ...}
#   ]
# }
```

### 12.7 Delete a Product (DELETE)

```bash
curl -s -X DELETE http://localhost:8000/api/products/1/

# Response:
# {
#   "message": "Delete task enqueued",
#   "task_id": "f6169321-df7f-418c-a7de-8764a9810aaa"
# }

# Query delete result:
curl -s http://localhost:8000/api/tasks/f6169321-df7f-418c-a7de-8764a9810aaa/

# Response:
# {
#   "task_id": "...",
#   "status": "SUCCESSFUL",
#   "return_value": {"id": 1, "action": "deleted"}
# }
```

### 12.8 404 Error Handling

```bash
# Operate on a non-existent product
curl -s -X DELETE http://localhost:8000/api/products/999/

# Response:
# {"error": "Product not found"}    (HTTP 404)
```

### 12.9 Full Test Scripts

**Bash:**

```bash
#!/bin/bash
BASE="http://localhost:8000/api"

echo "=== Create Product ==="
CREATE=$(curl -s -X POST "$BASE/products/" \
  -H "Content-Type: application/json" \
  -d '{"name":"Test","description":"Desc","price":"49.99"}')
echo "$CREATE"
TASK_ID=$(echo "$CREATE" | python -c "import sys,json; print(json.load(sys.stdin)['task_id'])")

sleep 2

echo -e "\n=== Query Task Result ==="
curl -s "$BASE/tasks/$TASK_ID/"

echo -e "\n\n=== Direct Query ==="
curl -s "$BASE/products-direct/"
```

**Windows PowerShell:**

```powershell
$base = "http://localhost:8000/api"

# 1. Create
Write-Host "=== Create Product ==="
$create = Invoke-RestMethod -Uri "$base/products/" -Method Post `
  -Body '{"name":"Test","description":"Desc","price":"49.99"}' `
  -ContentType "application/json"
Write-Host "task_id: $($create.task_id)"

Start-Sleep -Seconds 2

# 2. Query result
Write-Host "`n=== Query Task Result ==="
$result = Invoke-RestMethod -Uri "$base/tasks/$($create.task_id)/" -Method Get
Write-Host "status: $($result.status)"
Write-Host "return_value: $($result.return_value | ConvertTo-Json)"

# 3. Direct list
Write-Host "`n=== Direct Query ==="
$products = Invoke-RestMethod -Uri "$base/products-direct/" -Method Get
Write-Host ($products | ConvertTo-Json)
```

---

## 13. Task Status Reference

`TaskResultStatus` enum values:

| Status | Meaning |
|---|---|
| `READY` | Enqueued, waiting for worker to pick up |
| `RUNNING` | Worker is currently executing |
| `SUCCESSFUL` | Execution completed successfully, `return_value` is populated |
| `FAILED` | Execution failed, `errors` contains exception info |

---

## 14. Comparison with Celery

| Dimension | Celery | django-tasks + django-tasks-db |
|---|---|---|
| Broker dependency | Redis / RabbitMQ | Database only (SQLite/PostgreSQL/MySQL) |
| Setup complexity | High (multi-component) | Low (2 pip packages) |
| Operational cost | Requires broker process | No extra process |
| Task visibility | Needs Flower or similar | Django Admin directly |
| Feature maturity | Very mature | Newer, suitable for small-to-medium scale |
| Best for | Large scale, high throughput | Small-to-medium scale, simplified deployment |

---

## 15. FAQ

### Q: Why does querying a task result return 404?

A: Ensure `db_worker` is running. Tasks remain in `READY` status and are never executed without the worker.

### Q: What is the `TaskResultMismatch` error?

A: It occurs when using a specific task's `.get_result()` to look up a result from a different task. Fix: use `default_task_backend.get_result(task_id)` for cross-task lookups.

### Q: Return value throws `TypeError: Object of type Decimal is not JSON serializable`?

A: Task arguments and return values must be JSON-serializable. Types like `Decimal`, `datetime`, `UUID` need manual conversion to `str`.

### Q: How do I inspect all enqueued tasks?

A: Visit Django Admin (`/admin/`) under `Django tasks database` > `Db task results`, or query the database directly:

```bash
python manage.py shell -c "
from django_tasks_db.models import DBTaskResult
for r in DBTaskResult.objects.all():
    print(r.id, r.status, r.args_kwargs)
"
```
