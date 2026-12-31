from django.urls import path

from .views import RoutesOverviewView, RoutesStaticRouteView, RoutesSyncView

urlpatterns = [
    path("overview/", RoutesOverviewView.as_view(), name="routes-overview"),
    path("sync/", RoutesSyncView.as_view(), name="routes-sync"),
    path(
        "<int:route_id>/",
        RoutesStaticRouteView.as_view(),
        name="route-detail",
    ),
]
