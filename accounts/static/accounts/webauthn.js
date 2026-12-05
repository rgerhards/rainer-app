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

async function postJson(form, url, data) {
  const response = await fetch(url, {
    method: "POST",
    mode: "same-origin",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": form.elements.csrfmiddlewaretoken.value,
    },
    body: JSON.stringify(data),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}

for (const form of document.querySelectorAll("form[data-webauthn]")) {
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const status = form.querySelector("[data-webauthn-status]");
    const button = form.querySelector("button");
    button.disabled = true;
    try {
      if (!window.isSecureContext || !window.PublicKeyCredential) {
        status.textContent = "Dieser Browser unterstützt Sicherheitsschlüssel nur in einem sicheren Kontext.";
        return;
      }
      status.textContent = "Folge den Hinweisen deines Browsers.";
      const next = await postJson(form, form.dataset.begin, Object.fromEntries(new FormData(form)));
      const publicKey = parseOptions(next.publicKey);
      const credential = form.dataset.webauthn === "register"
        ? await navigator.credentials.create({publicKey})
        : await navigator.credentials.get({publicKey});
      if (!credential) throw new Error();
      const result = await postJson(form, form.dataset.complete, {
        challenge_id: next.challenge_id,
        credential: encodeCredential(credential),
      });
      if (result.redirect) window.location.assign(result.redirect);
      else if (result.reload) window.location.reload();
    } catch (error) {
      status.textContent = error.name === "Error" && error.message
        ? error.message
        : "Sicherheitsschlüssel-Vorgang fehlgeschlagen. Prüfe den Schlüssel und versuche es erneut.";
    } finally {
      button.disabled = false;
    }
  });
}
