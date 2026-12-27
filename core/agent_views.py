from datetime import timedelta

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST

from .agents import digest, new_token
from .models import AgentToken
from .modules import active_modules, enabled_modules


class AgentTokenForm(forms.Form):
    VALIDITY = [(30, "30 Tage"), (90, "90 Tage"), (365, "1 Jahr")]
    name = forms.CharField(label="Bezeichnung", max_length=80,
                           help_text="Zum Wiedererkennen, etwa „Browser-Agent Depotauszüge“.")
    scopes = forms.MultipleChoiceField(label="Rechte", widget=forms.CheckboxSelectMultiple)
    valid_days = forms.TypedChoiceField(label="Gültigkeit", choices=VALIDITY, coerce=int, initial=90)

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["scopes"].choices = [
            (module.title, list(module.agent_scopes)) for module in active_modules(user) if module.agent_scopes
        ]


def _scope_labels():
    return {
        key: f"{module.title}: {label}" for module in enabled_modules() for key, label in module.agent_scopes
    }


@login_required
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def manage(request):
    form = AgentTokenForm(request.POST or None, user=request.user)
    created = None
    if request.method == "POST" and form.is_valid():
        created = new_token()
        AgentToken.objects.create(
            account=request.account, account_epoch=request.account.epoch, name=form.cleaned_data["name"],
            token_digest=digest(created), scopes=form.cleaned_data["scopes"],
            expires_at=timezone.now() + timedelta(days=form.cleaned_data["valid_days"]),
        )
        form = AgentTokenForm(user=request.user)
    labels = _scope_labels()
    tokens = [
        (token, [labels.get(scope, scope) for scope in token.scopes])
        for token in AgentToken.objects.filter(account=request.account)
    ]
    return render(request, "agent_tokens.html", {
        "form": form, "new_token": created, "tokens": tokens, "now": timezone.now(),
        "modules": [module for module in active_modules(request.user) if module.agent_scopes],
    })


@login_required
@never_cache
@require_POST
def revoke(request, pk):
    get_object_or_404(AgentToken, pk=pk, account=request.account).delete()
    messages.success(request, "Der Agent-Zugang wurde widerrufen.")
    return redirect("agent_tokens")
