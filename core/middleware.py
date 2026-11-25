from django.contrib.auth.middleware import LoginRequiredMiddleware
from django.http import JsonResponse


class WeatherLoginRequiredMiddleware(LoginRequiredMiddleware):
    def handle_no_permission(self, request, view_func):
        if request.path.startswith('/planned/lightning/api/'):
            response = JsonResponse({
                'status': 'authentication_required',
                'message': '로그인이 만료되었습니다. 다시 로그인해 주세요.',
            }, status=401)
            response['Cache-Control'] = 'no-store'
            return response
        return super().handle_no_permission(request, view_func)
