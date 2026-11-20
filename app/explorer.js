const links = [...document.querySelectorAll(".arrow")];
const panels = [...document.querySelectorAll(".edge")];

function selectLink() {
  const selected = panels.find(panel => "#" + panel.id === location.hash) || panels[0];
  for (const panel of panels) panel.hidden = panel !== selected;
  for (const link of links) {
    link.setAttribute("aria-current", String(selected && link.hash === "#" + selected.id));
  }
}

window.addEventListener("hashchange", selectLink);
selectLink();

