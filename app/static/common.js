const $ = (id) => document.getElementById(id);
const PRODUCTS = { cuenta_ahorros: "Cuenta de ahorros", cuenta_corriente: "Cuenta corriente", tarjeta_credito: "Tarjeta de crédito" };
const SOURCES = { template: "Plantilla", claude_demo: "Claude (solo demostración)", code: "Código" };

// Text always goes through textContent, so nothing typed by a prospect can run as HTML.
function el(tag, text = "", className = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  return node;
}

async function api(path, body) {
  const options = body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {};
  const response = await fetch(path, options);
  if (!response.ok) throw new Error(response.status === 422 ? "Revisa los datos ingresados." : `Error ${response.status}. Intenta de nuevo.`);
  return response.json();
}
