from django.urls import include, path

urlpatterns = [
    path("api/monitoring/", include("monitoring.urls")),
    path("api/hosts/", include("hosts.urls")),
    path("api/routes/", include("routing.urls")),
    path("api/", include("accounts.urls")),
]
