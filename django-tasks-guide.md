# Django Tasks 后台任务完整指南

## 概述

本指南介绍如何使用 **django-tasks** + **django-tasks-db** 替代 Celery，实现数据库驱动的后台任务队列。无需 Redis 或 RabbitMQ 等独立 broker，任务直接存入数据库，通过 worker 进程轮询执行。

**核心理念**：API 接口收到请求后，将耗时操作（CRUD、发邮件、数据处理等）打包成任务入队，立即返回 `task_id`。后台 worker 进程异步执行任务，客户端通过 `task_id` 轮询查询任务状态和结果。

---

## 1. 环境准备

### 版本要求

| 组件 | 版本 | 说明 |
|---|---|---|
| Python | 3.13.11 | |
| Django | 6.0.5 | 内置 Task 框架 (`django.tasks`) |
| django-tasks | 0.12.0 | Task 框架的独立包（Django 6.0 内置同款） |
| django-tasks-db | 0.12.0 | 数据库后端 —— 这是替代 Celery 的关键 |
| djangorestframework | 3.17.1 | REST API 框架 |
| 数据库 | SQLite3 | django-tasks-db 同时支持 PostgreSQL / MySQL / SQLite |

### 创建虚拟环境

```bash
# 创建虚拟环境
python -m venv .venv

# 激活虚拟环境 (Windows)
.venv\Scripts\activate

# 激活虚拟环境 (Linux/Mac)
source .venv/bin/activate
```

### 安装依赖

```bash
pip install "django>=6.0" djangorestframework django-tasks django-tasks-db
```

安装后验证：

```bash
pip show django         # 应显示 6.0.x
pip show django-tasks   # 应显示 0.12.0
pip show django-tasks-db # 应显示 0.12.0
```

---

## 2. 创建 Django 项目

```bash
django-admin startproject task_demo .
django-admin startapp api
```

最终项目结构：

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
    ├── tasks.py          # 新建：后台任务定义
    ├── serializers.py    # 新建：DRF 序列化器
    ├── views.py
    └── urls.py           # 新建：API 路由
```

---

## 3. 配置 settings.py

### 3.1 注册应用

```python
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'rest_framework',       # DRF
    'django_tasks',         # Task 框架
    'django_tasks_db',      # 数据库后端（提供 db_worker 管理命令 + 迁移）
    'api',                  # 我们的应用
]
```

### 3.2 配置 Task 后端

```python
# django-tasks 后端配置（数据库驱动，支持后台 worker 执行）
TASKS = {
    "default": {
        "BACKEND": "django_tasks_db.backend.DatabaseBackend",
    },
}
```

**配置说明**：
- `"default"` 是后端别名，对应任务装饰器 `@task(backend="default")`
- `DatabaseBackend` 将所有任务存入数据库表 `django_tasks_database_dbtaskresult`，worker 通过 `SELECT FOR UPDATE SKIP LOCKED` 获取并执行任务
- Django 6.0 还内置了 `ImmediateBackend`（同步立即执行）和 `DummyBackend`（不执行，仅存储），仅适合开发测试

### 3.3 数据库配置（默认 SQLite，无需修改）

```python
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}
```

---

## 4. 定义 Model

[api/models.py](api/models.py)：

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

## 5. 定义后台任务 (tasks.py)

这是核心部分 —— 使用 `@task` 装饰器将普通 Python 函数转为后台任务。

[api/tasks.py](api/tasks.py)：

```python
from django_tasks import task
from .models import Product


@task(queue_name="default")
def create_product_task(name: str, description: str, price: str) -> dict:
    """后台任务：创建产品"""
    product = Product.objects.create(
        name=name,
        description=description,
        price=price,
    )
    return {"id": product.id, "name": product.name, "action": "created"}


@task(queue_name="default")
def update_product_task(product_id: int, name: str, description: str, price: str) -> dict:
    """后台任务：更新产品"""
    product = Product.objects.get(id=product_id)
    product.name = name
    product.description = description
    product.price = price
    product.save()
    return {"id": product.id, "name": product.name, "action": "updated"}


@task(queue_name="default")
def delete_product_task(product_id: int) -> dict:
    """后台任务：删除产品"""
    product = Product.objects.get(id=product_id)
    product.delete()
    return {"id": product_id, "action": "deleted"}


@task(queue_name="default")
def list_products_task() -> list:
    """后台任务：列出所有产品"""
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

### 关键要点

1. **`@task` 装饰器参数**：
   - `queue_name`：队列名称，worker 按队列获取任务
   - `priority`：优先级（-100 到 100，越大越优先），默认 0
   - `backend`：后端别名，默认 `"default"`
   - `takes_context`：是否接收 `TaskContext`（含当前尝试次数等信息）

2. **参数和返回值必须 JSON 可序列化** —— django-tasks 在入队时做 `json.dumps()`，执行时做 `json.loads()`。注意 `Decimal`、`datetime` 等类型需要手动转换为 `str`

3. **调用方式**：`task_function.enqueue(arg1, arg2)` 入队后台执行；`task_function(arg1, arg2)` 则是同步调用原函数

4. **变体**：使用 `.using()` 创建参数不同的副本
   ```python
   urgent_create = create_product_task.using(priority=80, queue_name="urgent")
   urgent_create.enqueue(...)
   ```

---

## 6. 创建 DRF 序列化器

[api/serializers.py](api/serializers.py)：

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

## 7. 创建 API 视图

[api/views.py](api/views.py)：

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
    """通过 default_backend 直接查询，支持跨任务类型查找"""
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
    GET:  入队后台列表任务，返回 task_id
    POST: 入队后台创建任务，返回 task_id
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
    PUT:    入队后台更新任务
    DELETE: 入队后台删除任务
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
    """查询任务状态和结果"""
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
    """同步端点：直接查询产品列表（不经过后台任务）"""
    products = Product.objects.all()
    serializer = ProductSerializer(products, many=True)
    return Response(serializer.data)
```

### 关键设计决策

1. **所有写操作返回 `202 ACCEPTED` + `task_id`** —— 不等待任务完成，立即返回
2. **`_get_task_result` 使用 `default_task_backend.get_result()`** —— 而不是 `create_product_task.get_result()`，因为后者会校验任务函数是否匹配，导致跨任务类型查询失败
3. **同步备选端点** `/api/products-direct/` —— 方便开发调试时直接查看数据

---

## 8. 配置 URL 路由

[api/urls.py](api/urls.py)：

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

[task_demo/urls.py](task_demo/urls.py)：

```python
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/', include('api.urls')),
]
```

---

## 9. 数据库迁移

```bash
python manage.py makemigrations
python manage.py migrate
```

迁移会创建两张表：
- `api_product` —— 我们的 Product 模型
- `django_tasks_database_dbtaskresult` —— django-tasks-db 的任务存储表（由 `django_tasks_db` 应用提供）

---

## 10. 启动服务

需要 **两个终端** 同时运行：

### 终端 1：启动 Worker（任务执行器）

```bash
python manage.py db_worker --interval 1
```

参数说明：
- `--interval 1`：每 1 秒轮询一次数据库，检查新任务
- `--queue-name`：指定监听的队列，默认 `"default"`
- `--max-tasks`：单次轮询最多执行的任务数
- `--reload`：开发模式下代码变更自动重载

### 终端 2：启动 API 服务器

```bash
python manage.py runserver 8000
```

---

## 11. API 端点参考

| Method | URL | 说明 | 响应码 |
|---|---|---|---|
| `GET` | `/api/products/` | 入队后台列表任务 | 202 |
| `POST` | `/api/products/` | 入队后台创建任务 | 202 |
| `PUT` | `/api/products/<id>/` | 入队后台更新任务 | 202 |
| `DELETE` | `/api/products/<id>/` | 入队后台删除任务 | 202 |
| `GET` | `/api/tasks/<task_id>/` | 查询任务状态和结果 | 200 / 404 |
| `GET` | `/api/products-direct/` | 同步查询产品列表 | 200 |

---

## 12. 完整测试流程

以下使用 `curl` 进行测试，假定服务运行在 `http://localhost:8000`。

### 12.1 健康检查

```bash
# 确认服务正常运行
curl -s http://localhost:8000/api/products-direct/
# 响应: []
```

### 12.2 创建产品（POST）

```bash
curl -s -X POST http://localhost:8000/api/products/ \
  -H "Content-Type: application/json" \
  -d '{"name":"Test Product","description":"A test item","price":"19.99"}'

# 响应:
# {
#   "message": "Create task enqueued",
#   "task_id": "45cac44e-d219-4130-8120-950977536456"
# }
```

### 12.3 查询任务状态（GET /tasks/<id>）

```bash
curl -s http://localhost:8000/api/tasks/45cac44e-d219-4130-8120-950977536456/

# worker 执行成功后:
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

### 12.4 验证数据已写入

```bash
curl -s http://localhost:8000/api/products-direct/

# 响应:
# [{"id":1,"name":"Test Product","description":"A test item","price":"19.99",...}]
```

### 12.5 更新产品（PUT）

```bash
curl -s -X PUT http://localhost:8000/api/products/1/ \
  -H "Content-Type: application/json" \
  -d '{"name":"Updated Product","description":"Updated desc","price":"39.99"}'

# 响应:
# {
#   "message": "Update task enqueued",
#   "task_id": "2537049a-418c-4ee1-8916-7c57c15c170f"
# }
```

### 12.6 后台列表任务（GET /products/）

```bash
curl -s http://localhost:8000/api/products/

# 响应:
# {
#   "message": "List task enqueued",
#   "task_id": "2175c427-4df5-4706-aa4c-480476b52e20"
# }

# 查询列表任务结果:
curl -s http://localhost:8000/api/tasks/2175c427-4df5-4706-aa4c-480476b52e20/

# 响应:
# {
#   "task_id": "...",
#   "status": "SUCCESSFUL",
#   "return_value": [
#     {"id":1, "name":"Updated Product", "price":"39.99", ...}
#   ]
# }
```

### 12.7 删除产品（DELETE）

```bash
curl -s -X DELETE http://localhost:8000/api/products/1/

# 响应:
# {
#   "message": "Delete task enqueued",
#   "task_id": "f6169321-df7f-418c-a7de-8764a9810aaa"
# }

# 查询删除结果:
curl -s http://localhost:8000/api/tasks/f6169321-df7f-418c-a7de-8764a9810aaa/

# 响应:
# {
#   "task_id": "...",
#   "status": "SUCCESSFUL",
#   "return_value": {"id": 1, "action": "deleted"}
# }
```

### 12.8 404 错误处理

```bash
# 操作不存在的产品
curl -s -X DELETE http://localhost:8000/api/products/999/

# 响应:
# {"error": "Product not found"}    (HTTP 404)
```

### 12.9 完整测试脚本（PowerShell / Bash）

**Windows PowerShell:**

```powershell
$base = "http://localhost:8000/api"

# 1. 创建
Write-Host "=== 创建产品 ==="
$create = Invoke-RestMethod -Uri "$base/products/" -Method Post `
  -Body '{"name":"Test","description":"Desc","price":"49.99"}' `
  -ContentType "application/json"
Write-Host "task_id: $($create.task_id)"

Start-Sleep -Seconds 2

# 2. 查询结果
Write-Host "`n=== 查询任务结果 ==="
$result = Invoke-RestMethod -Uri "$base/tasks/$($create.task_id)/" -Method Get
Write-Host "status: $($result.status)"
Write-Host "return_value: $($result.return_value | ConvertTo-Json)"

# 3. 直接列表
Write-Host "`n=== 直接查询 ==="
$products = Invoke-RestMethod -Uri "$base/products-direct/" -Method Get
Write-Host ($products | ConvertTo-Json)
```

**Bash:**

```bash
#!/bin/bash
BASE="http://localhost:8000/api"

echo "=== 创建产品 ==="
CREATE=$(curl -s -X POST "$BASE/products/" \
  -H "Content-Type: application/json" \
  -d '{"name":"Test","description":"Desc","price":"49.99"}')
echo "$CREATE"
TASK_ID=$(echo "$CREATE" | python -c "import sys,json; print(json.load(sys.stdin)['task_id'])")

sleep 2

echo -e "\n=== 查询任务结果 ==="
curl -s "$BASE/tasks/$TASK_ID/"

echo -e "\n\n=== 直接查询 ==="
curl -s "$BASE/products-direct/"
```

---

## 13. 任务状态说明

`TaskResultStatus` 枚举值：

| 状态值 | 含义 |
|---|---|
| `READY` | 已入队，等待 worker 获取 |
| `RUNNING` | worker 正在执行 |
| `SUCCESSFUL` | 执行成功，`return_value` 有值 |
| `FAILED` | 执行失败，`errors` 包含异常信息 |

---

## 14. 与 Celery 对比

| 维度 | Celery | django-tasks + django-tasks-db |
|---|---|---|
| Broker 依赖 | Redis / RabbitMQ | 仅数据库（SQLite/PostgreSQL/MySQL） |
| 安装复杂度 | 高（多组件协调） | 低（2 个 pip 包） |
| 运维成本 | 需维护 broker 进程 | 无需额外进程 |
| 任务可见性 | 需 Flower 等工具 | Django Admin 直接查看 |
| 功能成熟度 | 非常成熟 | 较新，适合中小规模 |
| 适合场景 | 大规模、高吞吐 | 中小规模、简化部署 |

---

## 15. 常见问题

### Q: 为什么查询 task result 返回 404？

A: 确保 `db_worker` 正在运行。worker 未启动时任务会保持在 `READY` 状态但不会执行。

### Q: `TaskResultMismatch` 错误是什么？

A: 这是因为用了特定 task 的 `.get_result()` 去查其他 task 的结果。解决方法是用 `default_task_backend.get_result(task_id)` 做跨任务类型查询。

### Q: 任务返回值报 `TypeError: Object of type Decimal is not JSON serializable`？

A: 任务参数和返回值必须 JSON 可序列化。`Decimal`、`datetime`、`UUID` 等类型需要手动转为 `str`。

### Q: 如何查看所有已入队的任务？

A: 访问 Django Admin (`/admin/`) 中的 `Django tasks database` -> `Db task results` 表，或直接查询数据库：

```bash
python manage.py shell -c "
from django_tasks_db.models import DBTaskResult
for r in DBTaskResult.objects.all():
    print(r.id, r.status, r.args_kwargs)
"
```
