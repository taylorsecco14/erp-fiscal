from django.conf import settings
from django.contrib import admin
from django.contrib.auth import get_user_model, login
from django.contrib.auth.forms import UserCreationForm
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render


def _ja_tem_usuario() -> bool:
    return get_user_model().objects.filter(is_superuser=True).exists()


def _acesso_local(request) -> bool:
    """Criar o primeiro usuário pela tela só vale no próprio computador, nunca na nuvem."""
    return request.META.get("REMOTE_ADDR") in ("127.0.0.1", "::1") and not settings.ATRAS_DE_HTTPS


def inicio(request):
    if _acesso_local(request) and not _ja_tem_usuario():
        return redirect("primeiro_acesso")
    return redirect("admin:index")


class FormPrimeiroAcesso(UserCreationForm):
    class Meta(UserCreationForm.Meta):
        model = get_user_model()
        fields = ("username", "email")


def primeiro_acesso(request):
    if _ja_tem_usuario():
        return redirect("admin:index")
    if not _acesso_local(request):
        return HttpResponseForbidden("Disponível só no computador onde o sistema está instalado.")
    form = FormPrimeiroAcesso(request.POST or None)
    if request.method == "POST" and form.is_valid():
        usuario = form.save(commit=False)
        usuario.is_staff = usuario.is_superuser = True
        usuario.save()
        login(request, usuario, backend="django.contrib.auth.backends.ModelBackend")
        return redirect("admin:index")
    contexto = {**admin.site.each_context(request), "form": form, "title": "Criar seu acesso"}
    return render(request, "core/primeiro_acesso.html", contexto)
