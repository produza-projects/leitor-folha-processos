const raizTema = document.documentElement;
raizTema.dataset.bsTheme = localStorage.getItem("theme") === "dark" ? "dark" : "light";

document.addEventListener("DOMContentLoaded", () => {
  document.getElementById("toggleTheme").addEventListener("click", () => {
    const tema = raizTema.dataset.bsTheme === "dark" ? "light" : "dark";
    raizTema.dataset.bsTheme = tema;
    localStorage.setItem("theme", tema);
  });
}, { once: true });
