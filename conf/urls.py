from django.contrib import admin
from django.urls import path

from core import views

urlpatterns = [
    path("", views.home, name="home"),
    path("contact/", views.contact, name="contact"),
    path("about/", views.about, name="about"),
    path("statistics/", views.display_chart, name="display_chart"),
    path("import/", views.import_data, name="import_data"),
    path("download/<str:kind>/", views.download, name="download"),
    path("check/", views.check, name="check"),
    path("view/<str:kind>/", views.view, name="view"),
    path("galaxy/<int:obj_id>/", views.display_galaxy, name="display_galaxy"),
    path("pair/<int:pk>/", views.display_pair, name="display_pair"),
    path("admin/", admin.site.urls),
]
