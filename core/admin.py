from django.contrib import admin

from .models import Galaxy, Pair


@admin.register(Galaxy)
class GalaxyAdmin(admin.ModelAdmin):
    list_display = ("obj_id", "ra", "dec")
    search_fields = ("obj_id",)


@admin.register(Pair)
class PairAdmin(admin.ModelAdmin):
    list_display = ("id", "obj_one", "obj_two", "distance")
    raw_id_fields = ("obj_one", "obj_two")
