function decodeBinary(value) {
  const base64 = value.replace(/-/g, "+").replace(/_/g, "/");
  return Uint8Array.from(atob(base64), (char) => char.charCodeAt(0));
}

function encodeBinary(value) {
  return btoa(String.fromCharCode(...new Uint8Array(value)))
    .replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function parseOptions(options) {
  options.challenge = decodeBinary(options.challenge);
  if (options.user) options.user.id = decodeBinary(options.user.id);
  for (const key of options.allowCredentials || options.excludeCredentials || []) {
    key.id = decodeBinary(key.id);
  }
  return options;
}

function encodeCredential(credential) {
  const response = {};
  for (const name of ["clientDataJSON", "attestationObject", "authenticatorData",
                      "signature", "userHandle"]) {
    if (credential.response[name] != null) {
      response[name] = encodeBinary(credential.response[name]);
    }
  }
  return {id: credential.id, rawId: encodeBinary(credential.rawId),
          type: credential.type, response};
}

class WebAuthnRequestError extends Error {}

function requestFailureMessage(response, code, phase) {
  if (response.status === 403) {
    return "Die App hat die Anfrage abgelehnt. Lade die Seite neu und melde dich bei Bedarf erneut an.";
  }
  if (response.status === 429) return "Zu viele Anfragen. Bitte versuche es später erneut.";
  if (code === "invalid_label") return "Gib dem Passkey oder Sicherheitsschlüssel einen Namen.";
  if (code === "backup_eligibility") return "Wähle für den Passkey einen Passwortmanager mit Synchronisierung, etwa den Google Passwortmanager.";
  if (code === "challenge_unavailable") return "Der Versuch ist nicht mehr gültig. Bitte starte ihn erneut.";
  if (response.status >= 500) return "Die App ist gerade nicht verfügbar. Bitte versuche es später erneut.";
  return phase === "begin"
    ? "Die App konnte die Anfrage nicht starten. Lade die Seite neu und versuche es erneut."
    : "Die App hat die Schlüsselantwort nicht akzeptiert. Starte den Versuch erneut und wähle den vorgesehenen Passkey oder Sicherheitsschlüssel.";
}

async function postJson(form, phase, data) {
  let response;
  try {
    response = await fetch(form.dataset[phase], {
      method: "POST",
      mode: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": form.elements.csrfmiddlewaretoken.value,
      },
      body: JSON.stringify(data),
    });
  } catch {
    throw new WebAuthnRequestError("Die App konnte nicht erreicht werden. Prüfe die Verbindung und starte den Versuch erneut.");
  }
  const result = await response.json().catch(() => null);
  if (!response.ok) {
    throw new WebAuthnRequestError(requestFailureMessage(response, result?.code, phase));
  }
  return result;
}

function browserFailureMessage(error, registering) {
  switch (error.name) {
    case "NotAllowedError":
      return "Der Browser hat den Vorgang nicht abgeschlossen. Er wurde möglicherweise abgebrochen, hat zu lange gedauert oder der Browser konnte keinen passenden Schlüssel verwenden.";
    case "AbortError":
      return "Der Browser hat den Vorgang unterbrochen. Bitte starte ihn erneut.";
    case "SecurityError":
      return "Der Browser hat Passkeys und Sicherheitsschlüssel auf dieser Seite blockiert. Öffne die App direkt über ihre HTTPS-Adresse und versuche es erneut.";
    case "InvalidStateError":
      if (registering) return "Der Browser meldet, dass bereits ein passender Eintrag vorhanden ist.";
      break;
    case "ConstraintError":
    case "NotSupportedError":
      return "Der Browser oder der gewählte Schlüssel erfüllt die Anforderungen nicht. Verwende einen Passkey oder FIDO2-Sicherheitsschlüssel mit PIN, Gerätecode oder Biometrie.";
  }
  return "Der Browser konnte den Passkey oder Sicherheitsschlüssel nicht verwenden. Versuche es erneut.";
}

for (const form of document.querySelectorAll("form[data-webauthn]")) {
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const status = form.querySelector("[data-webauthn-status]");
    const button = form.querySelector("button");
    button.disabled = true;
    const purpose = form.dataset.webauthn;
    const registering = purpose === "register";
    const hardware = form.hasAttribute("data-hardware");
    const operation = registering ? "create" : "get";
    let phase = "begin";
    try {
      if (!window.isSecureContext) {
        status.textContent = "Öffne die App über HTTPS, um einen Passkey oder Sicherheitsschlüssel zu verwenden.";
        return;
      }
      if (!window.PublicKeyCredential || typeof navigator.credentials?.[operation] !== "function") {
        status.textContent = "Dieser Browser unterstützt hier keine Passkeys oder Sicherheitsschlüssel. Versuche es mit einem anderen Browser.";
        return;
      }
      status.textContent = "Die Anfrage wird vorbereitet …";
      const next = await postJson(form, "begin", Object.fromEntries(new FormData(form)));
      const publicKey = parseOptions(next.publicKey);
      if (hardware) publicKey.hints = ["security-key"];
      phase = "browser";
      if (purpose === "test") {
        status.textContent = "Wähle den gerade registrierten Passkey oder Sicherheitsschlüssel für diese Prüfung.";
      } else if (hardware) {
        status.textContent = "Wähle deinen Sicherheitsschlüssel und folge den Schritten im Browser.";
      } else if (registering) {
        status.textContent = "Wähle einen Passwortmanager für den Passkey und bestätige die Registrierung.";
      } else {
        status.textContent = "Wähle deinen Passkey oder Sicherheitsschlüssel und bestätige die Anmeldung.";
      }
      const credential = await navigator.credentials[operation]({publicKey});
      if (!credential) {
        status.textContent = "Der Browser hat den Vorgang ohne Schlüsselantwort beendet. Bitte starte ihn erneut.";
        return;
      }
      phase = "encode";
      const encoded = encodeCredential(credential);
      phase = "complete";
      status.textContent = "Die App prüft die Schlüsselantwort …";
      const result = await postJson(form, "complete", {
        challenge_id: next.challenge_id, credential: encoded,
      });
      if (result.redirect) window.location.assign(result.redirect);
      else if (result.reload) window.location.reload();
      else throw new Error();
    } catch (error) {
      if (error instanceof WebAuthnRequestError) status.textContent = error.message;
      else if (phase === "browser") status.textContent = browserFailureMessage(error, registering);
      else if (phase === "encode") status.textContent = "Die Schlüsselantwort konnte im Browser nicht verarbeitet werden. Bitte starte den Versuch erneut.";
      else status.textContent = "Die App hat eine unerwartete Antwort geliefert. Lade die Seite neu und versuche es erneut.";
    } finally {
      button.disabled = false;
    }
  });
}
