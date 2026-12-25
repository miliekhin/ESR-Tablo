from django.urls import path

from .views import HostLatencyView, HostsConfigSyncView, HostsOverviewView

urlpatterns = [
    path("overview/", HostsOverviewView.as_view(), name="hosts-overview"),
    path("sync/", HostsConfigSyncView.as_view(), name="hosts-config-sync"),
    path(
        "<int:test_id>/latency/",
        HostLatencyView.as_view(),
        name="hosts-latency",
    ),
]
