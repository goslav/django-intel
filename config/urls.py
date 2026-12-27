"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.contrib.auth.views import LoginView, LogoutView
from django.urls import path, include
from vehicles import invitations, views
from vehicles.lead_views import lead_list, track_lead, update_outreach

urlpatterns = [
    path("invite/<uuid:token>/", invitations.accept, name="accept_invitation"),
    path("login/", LoginView.as_view(template_name="vehicles/login.html"), name="login"),
    path("accounts/", include("allauth.urls")),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("", views.home, name="home"),
    path("admin/", admin.site.urls),
    path("leads/", lead_list, name="lead_list"),
    path("leads/reached-out/", lead_list, {"reached_out": True}, name="leads_reached_out"),
    path("leads/track/", track_lead, name="track_lead"),
    path("leads/outreach/", update_outreach, name="update_outreach"),
    path("market/", include("vehicles.market_urls")),
    path("market-profiles/", include("vehicles.profile_urls")),
    path("listings/", include("vehicles.listing_urls")),
    path("source-searches/", include("vehicles.source_search_urls")),
    path("dealers/", include("vehicles.dealer_urls")),
    path("vehicles/", include("vehicles.urls")),
]
