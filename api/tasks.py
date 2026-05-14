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
            "price": str(p["price"]),
            "created_at": p["created_at"].isoformat(),
        })
    return result
