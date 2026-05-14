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
