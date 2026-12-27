from django.urls import reverse


SECTIONS = (
    ("Market", (
        ("market:listing_list", "Marketplace listings"),
        ("market_profiles:list", "Market profiles"),
        ("vehicles:vehicle_list", "Manual vehicles"),
    )),
    ("Dealers", (
        ("dealers:list", "Tracked dealers"),
        ("dealers:activity", "Dealer activity"),
        ("dealers:model_comparison", "Compare dealers"),
        ("dealers:fast_moving", "Fast-moving stock"),
    )),
    ("Leads", (
        ("lead_list", "Lead directory"),
        ("leads_reached_out", "Contacted leads"),
    )),
    ("Data tools", (
        ("source_search_list", "Source searches"),
        ("classification_review", "Classification review"),
    )),
)


def navigation(request):
    if not request.user.is_authenticated or request.path.startswith(reverse("admin:index")):
        return {}
    sections = []
    for title, items in SECTIONS:
        links = [(reverse(route), label) for route, label in items]
        sections.append((title, links, any(request.path == url for url, _ in links)))
    return {"navigation_sections": sections}
