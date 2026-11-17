from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm


class LoginForm(AuthenticationForm):
    """휴대폰 키보드가 첫 글자를 대문자로 바꿔도('Forecaster') 로그인되도록 아이디를 대소문자 구분 없이 찾는다.

    같은 철자의 계정이 대소문자만 다르게 둘 이상 있으면 철자가 정확히 같은 계정만 인정한다.
    """

    def clean_username(self):
        name = (self.cleaned_data.get("username") or "").strip()
        users = get_user_model().objects.filter(username__iexact=name)
        exact = users.filter(username=name).first()
        if exact:
            return exact.get_username()
        found = list(users[:2])
        return found[0].get_username() if len(found) == 1 else name
