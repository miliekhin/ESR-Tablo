from django.urls import path

from .views import MonitoringMetricsView

urlpatterns = [
    path("metrics/", MonitoringMetricsView.as_view(), name="monitoring-metrics"),
]
