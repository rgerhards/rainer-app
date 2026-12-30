class BrowserPolicy:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        view_name = request.resolver_match.view_name if request.resolver_match else None
        map_page = response.status_code == 200 and (
            view_name in {"vacations:itinerary", "timeline:ev", "vacations:create", "vacations:detail", "vacations:accommodation_map",
                          "vacations:accommodation_location", "timeline:wifi_place_new",
                          "timeline:wifi_area_new", "timeline:wifi_area_edit"}
            or (request.method in {"GET", "HEAD"} and view_name in {
                "vacations:atlas_goal", "vacations:atlas_plan",
                "vacations:stay", "tracks:detail", "tracks:hike", "timeline:detail", "timeline:overview", "health:training",
            })
        )
        image_sources = "'self' data:"
        connect_sources = "'self'"
        if view_name in {"vacations:location-received", "vacations:location-new", "vacations:location-edit"}:
            # Only requested when the viewer explicitly enables the map background.
            image_sources += " https://tile.openstreetmap.org"
            response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if map_page:
            image_sources += " https://tile.openstreetmap.org https://tiles.maps.eox.at https://ibasemaps-api.arcgis.com"
            # Esri-Datenquellen für die Pflicht-Quellenangabe des Luftbilds.
            connect_sources += " https://ibasemaps-api.arcgis.com"
            response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if map_page and view_name in {"vacations:create", "vacations:detail", "vacations:accommodation_map",
                          "vacations:accommodation_location"}:
            connect_sources += " https://photon.komoot.io"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'none'; form-action 'self'; "
            "frame-ancestors 'none'; object-src 'none'; script-src 'self'; "
            f"style-src 'self'; img-src {image_sources}; connect-src {connect_sources}"
        )
        microphone = "(self)" if view_name == "tasks:voice" and request.method == "GET" and response.status_code == 200 else "()"
        response.headers["Permissions-Policy"] = f"camera=(), microphone={microphone}, geolocation=()"
        return response
