from django.urls import path

from . import views

urlpatterns = [
    path("health/", views.HealthView.as_view(), name="health"),
    path("auth/me/", views.MeView.as_view(), name="auth-me"),
    path("auth/login/", views.LoginView.as_view(), name="auth-login"),
    path("auth/logout/", views.LogoutView.as_view(), name="auth-logout"),
    path("users/", views.UserListCreateView.as_view(), name="user-list"),
    path("users/<uuid:pk>/", views.UserDetailView.as_view(), name="user-detail"),
    path(
        "router/availability/",
        views.RouterAvailabilityView.as_view(),
        name="router-availability",
    ),
    path(
        "settings/router/availability/",
        views.RouterSettingsAvailabilityView.as_view(),
        name="router-settings-availability",
    ),
    path(
        "settings/router/snmp-availability/",
        views.RouterSettingsSnmpAvailabilityView.as_view(),
        name="router-settings-snmp-availability",
    ),
    path(
        "settings/router/ssh-availability/",
        views.RouterSettingsSshAvailabilityView.as_view(),
        name="router-settings-ssh-availability",
    ),
    path("settings/router/", views.RouterSettingsView.as_view(), name="router-settings"),
    path(
        "users/<uuid:pk>/disable/",
        views.UserActivationView.as_view(action="disable"),
        name="user-disable",
    ),
    path(
        "users/<uuid:pk>/enable/",
        views.UserActivationView.as_view(action="enable"),
        name="user-enable",
    ),
]
