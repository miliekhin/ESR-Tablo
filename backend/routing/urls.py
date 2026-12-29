from django.urls import path

from .views import RoutesOverviewView, RoutesSyncView

urlpatterns = [
    path("overview/", RoutesOverviewView.as_view(), name="routes-overview"),
    path("sync/", RoutesSyncView.as_view(), name="routes-sync"),
]
