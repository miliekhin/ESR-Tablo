from django.urls import path

from .views import (
    HostLatencyView,
    HostsConfigSyncView,
    HostsGroupsView,
    HostsOverviewView,
)

urlpatterns = [
    path("overview/", HostsOverviewView.as_view(), name="hosts-overview"),
    path("sync/", HostsConfigSyncView.as_view(), name="hosts-config-sync"),
    path("groups/", HostsGroupsView.as_view(), name="hosts-groups"),
    path(
        "<int:test_id>/latency/",
        HostLatencyView.as_view(),
        name="hosts-latency",
    ),
]
