from django.urls import path

from .views import MonitoringMetricsView, MonitoringPortTrafficView

urlpatterns = [
    path("metrics/", MonitoringMetricsView.as_view(), name="monitoring-metrics"),
    path(
        "ports/<int:interface_id>/traffic/",
        MonitoringPortTrafficView.as_view(),
        name="monitoring-port-traffic",
    ),
]
