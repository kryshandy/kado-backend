from django.test import RequestFactory, SimpleTestCase

from common.methods import ReadThroughPostMiddleware

HEADER = 'X-HTTP-Method-Override'


class ReadThroughPostTest(SimpleTestCase):
    def method_seen(self, method, value):
        seen = []
        ReadThroughPostMiddleware(lambda request: seen.append(request.method))(
            RequestFactory().generic(method, '/api/v1/me', headers={HEADER: value} if value else {}))
        return seen[0]

    def test_a_post_can_carry_a_read(self):
        self.assertEqual(self.method_seen('POST', 'GET'), 'GET')

    def test_nothing_else_changes_method(self):
        for method, value in [('POST', None), ('POST', 'DELETE'), ('POST', 'PATCH'), ('DELETE', 'GET'), ('PATCH', 'GET'), ('GET', 'DELETE')]:
            with self.subTest(method=method, value=value):
                self.assertEqual(self.method_seen(method, value), method)

    def test_the_api_answers_like_a_read(self):
        read = self.client.post('/api/v1/me', headers={HEADER: 'GET'}, secure=True)
        self.assertEqual((read.status_code, read.json()['error']['code']), (401, 'UNAUTHENTICATED'))
