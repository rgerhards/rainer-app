(() => {
  function revealTarget() {
    let id;
    try {
      id = decodeURIComponent(location.hash.slice(1));
    } catch (error) {
      return;
    }
    const target = document.getElementById(id);
    for (let node = target; node; node = node.parentElement) {
      if (node instanceof HTMLDetailsElement) node.open = true;
    }
    target?.scrollIntoView();
  }

  window.addEventListener("hashchange", revealTarget);
  if (location.hash) revealTarget();
})();
