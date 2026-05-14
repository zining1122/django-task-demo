from django_tasks import default_task_backend
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .models import Product
from .serializers import ProductSerializer, TaskEnqueueSerializer, TaskResultQuerySerializer
from .tasks import (
    create_product_task,
    delete_product_task,
    list_products_task,
    update_product_task,
)


def _get_task_result(task_id: str):
    """Fetch task result from the default backend (cross-task lookup)."""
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
    GET: Enqueue a background task to list all products; returns task_id.
    POST: Enqueue a background task to create a product; returns task_id.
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
    PUT: Enqueue a background task to update a product.
    DELETE: Enqueue a background task to delete a product.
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
    """Query the status and result of a background task."""
    try:
        data = _get_task_result(task_id)
    except Exception:
        return Response({"error": "Task not found or result unavailable"}, status=status.HTTP_404_NOT_FOUND)
    return Response(data)


@api_view(["GET"])
def product_list_direct(request):
    """Synchronous endpoint: list all products directly (no background task)."""
    products = Product.objects.all()
    serializer = ProductSerializer(products, many=True)
    return Response(serializer.data)
