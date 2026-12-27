from django.urls import path

from .views import MonitoringMetricsView, MonitoringPortDescriptionView, MonitoringPortTrafficView

urlpatterns = [
    path("metrics/", MonitoringMetricsView.as_view(), name="monitoring-metrics"),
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
