from django.urls import path

from .views import (
    HostCreateOptionsView,
    HostCreateView,
    HostLatencyView,
    HostUpdateView,
    HostsConfigSyncView,
    HostsGroupsView,
    HostsOverviewView,
)

urlpatterns = [
    path("overview/", HostsOverviewView.as_view(), name="hosts-overview"),
    path("sync/", HostsConfigSyncView.as_view(), name="hosts-config-sync"),
    path("groups/", HostsGroupsView.as_view(), name="hosts-groups"),
    path("create-options/", HostCreateOptionsView.as_view(), name="hosts-create-options"),
    path("create/", HostCreateView.as_view(), name="hosts-create"),
    path("<int:test_id>/", HostUpdateView.as_view(), name="hosts-update"),
    path(
        "<int:test_id>/latency/",
        HostLatencyView.as_view(),
        name="hosts-latency",
    ),
]
