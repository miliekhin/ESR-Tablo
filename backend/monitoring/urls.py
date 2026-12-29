from django.urls import path

from .views import (
    MonitoringMetricsView,
    MonitoringPortDescriptionView,
    MonitoringPortTrafficView,
    MonitoringTunnelTrafficView,
    MonitoringTunnelsView,
)

urlpatterns = [
    path("metrics/", MonitoringMetricsView.as_view(), name="monitoring-metrics"),
    path("tunnels/", MonitoringTunnelsView.as_view(), name="monitoring-tunnels"),
    path(
        "tunnels/<int:tunnel_id>/traffic/",
        MonitoringTunnelTrafficView.as_view(),
        name="monitoring-tunnel-traffic",
    ),
    path(
        "ports/<int:interface_id>/traffic/",
        MonitoringPortTrafficView.as_view(),
        name="monitoring-port-traffic",
    ),
    path(
        "ports/<int:interface_id>/",
        MonitoringPortDescriptionView.as_view(),
        name="monitoring-port-description",
    ),
]
