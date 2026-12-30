/* Se carga sin type=module a propósito: corre en cuanto el navegador lo parsea,
   antes de que termine de bajar el árbol de vistas. Sin esto, un envío prematuro
   del formulario haría una navegación nativa (GET por defecto) y pondría la
   contraseña en la barra de direcciones. */
(function () {
  var forma = document.getElementById('forma-ingreso');
  if (!forma) return;
  forma.addEventListener('submit', function (e) {
    e.preventDefault();
  });
})();
