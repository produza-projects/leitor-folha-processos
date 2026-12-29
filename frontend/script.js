const campoSerial = document.getElementById("serial");
const botaoBuscar = document.getElementById("botaoBuscar");

campoSerial.addEventListener("keydown", function (event) {
  if (event.key === "Enter") {
    event.preventDefault();
    buscar();
  }
});
botaoBuscar.addEventListener("click", buscar);

fetch("/api/me")
  .then(response => {
    if (response.status === 401) {
      window.location.assign("/login");
      return null;
    }
    if (!response.ok) {
      throw new Error("Não foi possível identificar o usuário.");
    }
    return response.json();
  })
  .then(user => {
    if (!user) return;
    document.getElementById("currentUser").textContent =
      user.name || user.preferred_username || "Usuário autenticado";
  })
  .catch(() => showMessage("Não foi possível identificar o usuário.", "red"));

function gerarIdConsulta() {
  // getRandomValues também funciona no acesso HTTP da rede interna.
  const partes = crypto.getRandomValues(new Uint16Array(8));
  partes[3] = (partes[3] & 0x0fff) | 0x4000;
  partes[4] = (partes[4] & 0x3fff) | 0x8000;
  const [a, b, c, d, e, f, g, h] = Array.from(partes, parte =>
    parte.toString(16).padStart(4, "0")
  );
  return `${a}${b}-${c}-${d}-${e}-${f}${g}${h}`;
}

function buscar() {
  if (botaoBuscar.disabled) return;
  const valor = campoSerial.value.trim();
  const serial = /^\d{4}\.\d{6}$/.test(valor) ? valor : valor.slice(0, 7);
  const message = document.getElementById("message");

  message.textContent = "";

  if (!serial) {
    showMessage("Informe o código serial.", "orange");
    return;
  }

  const caminho = `/buscar/${encodeURIComponent(serial)}`;
  const idConsulta = gerarIdConsulta();
  botaoBuscar.disabled = true;
  fetch(caminho, {
    headers: { "X-Consulta-Id": idConsulta },
    cache: "no-store",
  })
    .then(async response => {
      if (response.status === 401) {
        window.location.assign(`/login?return_to=${encodeURIComponent(window.location.pathname)}`);
        return null;
      }

      if (response.status === 403) {
        throw { detail: "Seu usuário não possui a permissão viewer." };
      }

      if (response.status === 404) {
        throw { detail: "Folha de processo não encontrado! Favor, informar Engenharia Industrial." };
      }

      if (!response.ok) {
        let err;
        try {
          err = await response.json();
        } catch {
          err = { detail: "Erro ao buscar o arquivo." };
        }
        throw err;
      }

      response.body?.cancel().catch(() => {});
      window.open(caminho, "_blank", "noopener");
      showMessage("Folha de processo encontrada!", "green");
    })
    .catch(err => {
      showMessage(err.detail || "Erro ao buscar o arquivo.", "red");
    })
    .finally(() => {
      botaoBuscar.disabled = false;
      campoSerial.value = "";
      campoSerial.focus();
    });

}

// Mensagem

let messageTimeout;

function showMessage(text, color = "black", duration = 7000) {
  const message = document.getElementById("message");

  // Cancela o timeout anterior (se existir)
  clearTimeout(messageTimeout);

  // Substitui a mensagem imediatamente
  message.textContent = text;
  message.style.color = color;

  // Cria um NOVO timeout de 15s
  messageTimeout = setTimeout(() => {
    message.textContent = "";
  }, duration);
}
