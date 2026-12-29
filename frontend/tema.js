const botaoTema = document.getElementById("toggleTheme");

function mostrarTema(tema) {
  document.documentElement.dataset.bsTheme = tema;
  botaoTema.textContent = tema === "dark" ? "☀️" : "🌙";
}

mostrarTema(localStorage.getItem("theme") === "dark" ? "dark" : "light");

botaoTema.addEventListener("click", () => {
  const tema = document.documentElement.dataset.bsTheme === "dark" ? "light" : "dark";
  mostrarTema(tema);
  localStorage.setItem("theme", tema);
});
