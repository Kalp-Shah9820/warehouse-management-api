from django.urls import include, path

urlpatterns = [
    path("health/", include("core.urls")),
    path("api/", include("accounts.urls")),
    path("api/", include("warehouse.urls")),
]

# Used when DEBUG is off.
handler400 = "config.exceptions.bad_request"
handler404 = "config.exceptions.not_found"
handler500 = "config.exceptions.server_error"
