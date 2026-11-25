from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.contrib.auth.middleware import LoginRequiredMiddleware
from django.http import JsonResponse


def demo_auto_login_enabled():
    return getattr(settings, "DEMO_AUTO_LOGIN", False)


class WeatherLoginRequiredMiddleware(LoginRequiredMiddleware):
    """로그인 필수 미들웨어.

    시연 모드(DEMO_AUTO_LOGIN=1)에서는 로그인 화면 없이 시연 계정(DEMO_AUTO_LOGIN_USER)으로
    자동 로그인한다. 역할·취급등급 기반 화면 로직은 그 계정 기준으로 그대로 동작한다.
    """

    def process_view(self, request, view_func, view_args, view_kwargs):
        if demo_auto_login_enabled() and not request.user.is_authenticated:
            username = getattr(settings, "DEMO_AUTO_LOGIN_USER", "forecaster")
            user = get_user_model().objects.filter(username=username, is_active=True).first()
            if user is not None:
                login(request, user, backend="django.contrib.auth.backends.ModelBackend")
                return None
        return super().process_view(request, view_func, view_args, view_kwargs)

    def handle_no_permission(self, request, view_func):
        if request.path.startswith('/planned/lightning/api/'):
            response = JsonResponse({
                'status': 'authentication_required',
                'message': '로그인이 만료되었습니다. 다시 로그인해 주세요.',
            }, status=401)
            response['Cache-Control'] = 'no-store'
            return response
        return super().handle_no_permission(request, view_func)
