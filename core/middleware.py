class BrowserPolicy:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        map_page = (
            response.status_code == 200 and request.resolver_match is not None
            and request.method in {"GET", "HEAD"}
            and request.resolver_match.view_name in {
                "tracks:detail", "vacations:detail", "timeline:detail", "timeline:overview", "health:training",
            }
        )
        image_sources = "'self' data:"
        if map_page:
            image_sources += " https://tile.openstreetmap.org https://tiles.maps.eox.at"
            response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; base-uri 'none'; form-action 'self'; "
            "frame-ancestors 'none'; object-src 'none'; script-src 'self'; "
            f"style-src 'self'; img-src {image_sources}; connect-src 'self'"
        )
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        return response
