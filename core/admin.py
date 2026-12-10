from django.contrib import admin

from .models import Detection, Galaxy, Pair


@admin.register(Galaxy)
class GalaxyAdmin(admin.ModelAdmin):
    list_display = ("obj_id", "ra", "dec", "radius", "z", "z_is_spec")
    search_fields = ("obj_id",)


@admin.register(Pair)
class PairAdmin(admin.ModelAdmin):
    list_display = ("id", "obj_one", "obj_two", "distance", "rp_kpc", "dv_kms", "status", "chance")
    list_filter = ("status",)
    raw_id_fields = ("obj_one", "obj_two")


@admin.register(Detection)
class DetectionAdmin(admin.ModelAdmin):
    list_display = ("created", "galaxies", "pairs", "expected_chance")
