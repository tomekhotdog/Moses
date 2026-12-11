"""Registering models with the Django admin site, as its documentation
shows: a decorator, an inline and the usual list options."""

from django.contrib import admin

from .models import Article, Comment


class CommentInline(admin.TabularInline):
    model = Comment
    extra = 1


@admin.register(Article)
class ArticleAdmin(admin.ModelAdmin):
    list_display = ["title", "slug", "author", "published_at", "status"]
    list_filter = ["status", "published_at", "author"]
    search_fields = ["title", "body"]
    prepopulated_fields = {"slug": ("title",)}
    raw_id_fields = ["author"]
    date_hierarchy = "published_at"
    ordering = ["status", "published_at"]
    inlines = [CommentInline]

    @admin.action(description="Mark selected articles as published")
    def make_published(self, request, queryset):
        queryset.update(status="published")

    actions = [make_published]


admin.site.register(Comment)
