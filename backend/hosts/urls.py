from django.urls import path

from .views import HostLatencyView, HostsOverviewView

urlpatterns = [
    path("overview/", HostsOverviewView.as_view(), name="hosts-overview"),
    path(
        "<int:test_id>/latency/",
        HostLatencyView.as_view(),
        name="hosts-latency",
    ),
]
