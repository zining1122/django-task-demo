from django.urls import path

from . import views

urlpatterns = [
    # Enqueue tasks (all return task_id for background execution)
    path("products/", views.product_list_create, name="product-list-create"),
    path("products/<int:product_id>/", views.product_update_delete, name="product-update-delete"),
    # Query task result
    path("tasks/<str:task_id>/", views.task_result, name="task-result"),
    # Direct sync product list (for convenience)
    path("products-direct/", views.product_list_direct, name="product-list-direct"),
]
