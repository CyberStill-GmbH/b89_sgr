/* Ambiente del ingreso según la hora.

   La pantalla de acceso cambia de luz a lo largo del día: clara por la mañana, cálida al
   atardecer, oscura de noche. No es un adorno gratuito —aunque tampoco pretende ser otra
   cosa—: quien entra a las siete de la mañana y quien entra a las once de la noche no están
   en la misma situación, y una pantalla que lo reconoce se siente menos a máquina.

   LO QUE NO SE TOCA: el degradado firma de B89. El manual de marca lo fija en 105° con dos
   stops exactos y prohíbe stops intermedios, así que oscurecerlo con una capa encima sería
   recolorear la marca por un efecto de ambiente. Lo que cambia es TODO LO DEMÁS: el fondo
   detrás de la tarjeta, la tarjeta del formulario y el saludo. El degradado se queda como
   está, que es como tiene que verse siempre.

   La hora es la del EQUIPO de quien entra, no la del servidor. Alguien conectándose desde
   otro huso debe ver su propia noche, no la de Lima. */

const FRANJAS = [
  { clave: 'amanecer', desde: 5,  saludo: 'Buenos días' },
  { clave: 'dia',      desde: 9,  saludo: 'Buenos días' },
  { clave: 'tarde',    desde: 13, saludo: 'Buenas tardes' },
  { clave: 'atardecer', desde: 18, saludo: 'Buenas tardes' },
  { clave: 'noche',    desde: 21, saludo: 'Buenas noches' },
];

export function franjaDe(hora) {
  let elegida = FRANJAS[FRANJAS.length - 1];   // antes de las 5 es noche todavía
  for (const franja of FRANJAS) {
    if (hora >= franja.desde) elegida = franja;
  }
  return hora < FRANJAS[0].desde ? FRANJAS[FRANJAS.length - 1] : elegida;
}

function aplicar() {
  const franja = franjaDe(new Date().getHours());
  document.body.dataset.franja = franja.clave;

  const saludo = document.getElementById('saludo-hora');
  if (saludo) saludo.textContent = franja.saludo;
  return franja.clave;
}

export function iniciarAmbiente() {
  /* Si alguien pidió menos movimiento en su sistema, se aplica la franja igual —es un cambio
     de color, no una animación— pero sin la transición. Lo resuelve el CSS. */
  aplicar();

  /* Se revisa cada diez minutos: una pantalla de ingreso abierta toda la tarde cruza el
     atardecer, y quedarse con la luz de las tres de la tarde a las ocho de la noche delata
     que el efecto se calculó una sola vez. Diez minutos basta y no gasta nada. */
  let ultima = document.body.dataset.franja;
  setInterval(() => {
    const ahora = aplicar();
    if (ahora !== ultima) ultima = ahora;
  }, 10 * 60 * 1000);
}
