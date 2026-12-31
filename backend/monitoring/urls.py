from django.urls import path

from .views import (
    MonitoringMetricsView,
    MonitoringNhrpPeerDescriptionView,
    MonitoringNhrpPeersResetView,
    MonitoringPortDescriptionView,
    MonitoringPortTrafficView,
    MonitoringTunnelTrafficView,
    MonitoringTunnelsRefreshView,
    MonitoringTunnelsView,
)

urlpatterns = [
    path("metrics/", MonitoringMetricsView.as_view(), name="monitoring-metrics"),
    path("tunnels/", MonitoringTunnelsView.as_view(), name="monitoring-tunnels"),
    path(
        "tunnels/refresh/",
        MonitoringTunnelsRefreshView.as_view(),
        name="monitoring-tunnels-refresh",
    ),
    path(
        "tunnels/<int:tunnel_id>/traffic/",
        MonitoringTunnelTrafficView.as_view(),
        name="monitoring-tunnel-traffic",
    ),
    path(
        "nhrp/peers/reset/",
        MonitoringNhrpPeersResetView.as_view(),
        name="monitoring-nhrp-peers-reset",
    ),
    path(
        "nhrp/peers/<int:peer_id>/",
        MonitoringNhrpPeerDescriptionView.as_view(),
        name="monitoring-nhrp-peer-description",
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
