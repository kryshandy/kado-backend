class ReadThroughPostMiddleware:
    """Une lecture peut arriver en POST, avec X-HTTP-Method-Override: GET.

    Le cache placé devant le site confond //api/x et /api/x, et peut servir une page à la place de l'API.
    Il ne garde jamais un POST. Seul POST vers GET est accepté : une écriture ne se déguise pas.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method == 'POST' and request.headers.get('X-HTTP-Method-Override') == 'GET':
            request.method = request.META['REQUEST_METHOD'] = 'GET'
        return self.get_response(request)
