const periodo = document.getElementById("periodo");
const datas = document.getElementById("datas");
const dataInicio = datas.elements.namedItem("data_inicio");
const dataFim = datas.elements.namedItem("data_fim");
const resultado = document.getElementById("resultado");
const estado = document.getElementById("estadoPainel");
const intervaloExibido = document.getElementById("intervaloExibido");
const cobertura = document.getElementById("cobertura");
const grafico = document.getElementById("grafico");
const graficoVazio = document.getElementById("graficoVazio");

const formatoDia = new Intl.DateTimeFormat("pt-BR", { dateStyle: "short", timeZone: "UTC" });
const formatoMes = new Intl.DateTimeFormat("pt-BR", { month: "short", timeZone: "UTC" });
const formatoMesCompleto = new Intl.DateTimeFormat("pt-BR", {
  month: "long", year: "numeric", timeZone: "UTC",
});
const formatoNumero = new Intl.NumberFormat("pt-BR");
const formatoSegundos = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 2 });
let requisicao;
let ultimoResumo;

function duracao(ms) {
  if (ms < 60_000) return `${Math.round(ms / 1000)} s`;
  const minutos = Math.round(ms / 60_000);
  const horas = Math.floor(minutos / 60);
  return horas ? `${horas} h ${minutos % 60} min` : `${minutos} min`;
}

function desenharGrafico(serie, mensal) {
  document.getElementById("tituloGrafico").textContent = mensal
    ? "Economia estimada por mês"
    : "Estimativa ao longo do período";
  grafico.hidden = serie.length === 0;
  graficoVazio.hidden = serie.length > 0;
  graficoVazio.textContent = "Sem consultas registradas neste período.";
  grafico.style.setProperty("--colunas", Math.max(1, serie.length));
  const maiorValor = Math.max(1, ...serie.map(ponto => ponto.tempo_estimado_ms));

  const barras = serie.map(ponto => {
    const item = document.createElement("li");
    const trilho = document.createElement("div");
    trilho.className = "grafico-trilho";
    const valor = document.createElement("span");
    valor.textContent = duracao(ponto.tempo_estimado_ms);
    const barra = document.createElement("div");
    barra.className = "grafico-barra";
    barra.style.setProperty("--altura", `${Math.round(82 * ponto.tempo_estimado_ms / maiorValor)}px`);
    barra.setAttribute("aria-hidden", "true");
    trilho.append(valor, barra);

    const inicio = new Date(ponto.data_inicio);
    const fim = new Date(ponto.data_fim);
    const rotulo = document.createElement("span");
    rotulo.className = "grafico-data";
    rotulo.textContent = mensal
      ? formatoMes.format(inicio).replace(/\.$/, "")
      : formatoDia.format(inicio).slice(0, 5);
    const descricao = mensal
      ? formatoMesCompleto.format(inicio)
      : `${formatoDia.format(inicio)} a ${formatoDia.format(fim)}`;
    item.setAttribute("aria-label", `${descricao}, ${valor.textContent}`);
    rotulo.title = mensal ? formatoMesCompleto.format(inicio) : descricao;
    item.append(trilho, rotulo);
    return item;
  });
  grafico.replaceChildren(...barras);
}

function mostrarResumo(resumo) {
  const { totais } = resumo;
  intervaloExibido.textContent =
    `${formatoDia.format(new Date(resumo.data_inicio))} a ${formatoDia.format(new Date(resumo.data_fim))}`;
  const desde = resumo.dados_disponiveis_desde;
  cobertura.hidden = !desde || desde <= resumo.data_inicio;
  cobertura.textContent = cobertura.hidden ? "" : `Dados disponíveis desde ${formatoDia.format(new Date(desde))}.`;
  document.getElementById("tempo").textContent = duracao(totais.tempo_estimado_ms);
  document.getElementById("consultas").textContent = formatoNumero.format(totais.consultas_realizadas);
  document.getElementById("folhas").textContent = formatoNumero.format(totais.folhas_localizadas);
  const segundos = formatoSegundos.format(resumo.estimativa_por_folha_ms / 1000);
  document.getElementById("metodo").textContent =
    `Estimativa baseada em ${segundos} segundos poupados por folha localizada, com o ambiente já aberto.`;
  desenharGrafico(resumo.serie, resumo.agrupamento === "mes");
  resultado.hidden = false;
}

async function carregarResumo(parametros) {
  requisicao?.abort();
  const controller = new AbortController();
  requisicao = controller;
  estado.classList.remove("text-danger");
  estado.textContent = "Carregando consultas…";
  estado.hidden = false;
  resultado.hidden = true;
  cobertura.hidden = true;
  intervaloExibido.textContent = "";

  try {
    const resposta = await fetch(`/api/consultas/resumo?${parametros}`, { signal: controller.signal });
    if (resposta.status === 401) {
      window.location.assign("/login?return_to=/tempo-economizado");
      return;
    }
    if (!resposta.ok) {
      const erro = await resposta.json().catch(() => ({}));
      throw new Error(typeof erro.detail === "string" ? erro.detail : "Não foi possível carregar o painel.");
    }
    const resumo = await resposta.json();
    if (controller.signal.aborted) return;
    ultimoResumo = resumo;
    mostrarResumo(resumo);
    estado.hidden = true;
  } catch (erro) {
    if (controller.signal.aborted) return;
    estado.classList.add("text-danger");
    estado.textContent = erro instanceof TypeError ? "Não foi possível carregar o painel." : erro.message;
  }
}

periodo.addEventListener("change", () => {
  const personalizado = periodo.value === "personalizado";
  datas.hidden = !personalizado;
  if (personalizado) {
    dataInicio.value ||= ultimoResumo?.data_inicio ?? "";
    dataFim.value ||= ultimoResumo?.data_fim ?? "";
    return;
  }
  carregarResumo(new URLSearchParams({ periodo: periodo.value }));
});

datas.addEventListener("input", () => dataFim.setCustomValidity(""));
datas.addEventListener("submit", event => {
  event.preventDefault();
  if (dataInicio.value > dataFim.value) {
    dataFim.setCustomValidity("A data final deve ser igual ou posterior à data inicial.");
    dataFim.reportValidity();
    return;
  }
  carregarResumo(new URLSearchParams({
    periodo: periodo.value,
    data_inicio: dataInicio.value,
    data_fim: dataFim.value,
  }));
});

carregarResumo(new URLSearchParams({ periodo: periodo.value }));
