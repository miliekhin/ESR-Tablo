from django.urls import path

from .views import HostsOverviewView

urlpatterns = [
    path("overview/", HostsOverviewView.as_view(), name="hosts-overview"),
]

