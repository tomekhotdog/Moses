"""Django REST framework serializers with ``Meta``, as its tutorial writes
them."""

from rest_framework import serializers

from .models import Article, Comment


class CommentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Comment
        fields = ["id", "author", "body", "created"]
        read_only_fields = ["created"]


class ArticleSerializer(serializers.ModelSerializer):
    comments = CommentSerializer(many=True, read_only=True)
    author = serializers.ReadOnlyField(source="author.username")

    class Meta:
        model = Article
        fields = ["id", "title", "slug", "author", "body", "status", "comments"]

    def validate_title(self, value):
        if not value.strip():
            raise serializers.ValidationError("A title cannot be blank.")
        return value
