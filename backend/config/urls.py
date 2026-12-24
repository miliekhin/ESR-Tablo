from django.urls import include, path

urlpatterns = [
    path("api/monitoring/", include("monitoring.urls")),
    path("api/", include("accounts.urls")),
]
