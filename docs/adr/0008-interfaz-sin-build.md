# ADR 0008. Interfaz en HTML, CSS y JavaScript sin paso de build

**Contexto.** La interfaz es una parte pequeña del proyecto y debe arrancar con el mismo comando que el resto, sin Node en la imagen.

**Decisión.** Módulos ES nativos servidos por la API, tema con variables CSS, textos en JSON por idioma con un registro (añadir un idioma no toca el código), `textContent` en lugar de `innerHTML` y una CSP estricta.

**Consecuencias.** Sin framework hay menos comodidad para interfaces grandes; para tres vistas es proporcionado. Verificada con Chrome contra el sistema real.
