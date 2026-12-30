# Satoshi — la tipografía de B89

El Manual de Marca (pág. 09) define **Satoshi** como la única familia: el sistema se construye
con peso, no con familias distintas. Esta instalación la pide por nombre en tres sitios —la
interfaz, los reportes Word y los libros Excel— pero **no incluye los archivos**.

## Por qué no vienen incluidos

Satoshi es de Indian Type Foundry. No se puede descargar en tiempo de ejecución, porque el SGR
tiene que funcionar sin salida a Internet, y no se puede redistribuir dentro del paquete sin
verificar antes la licencia. Esa verificación le toca a B89, no al sistema.

Mientras los archivos no estén, la interfaz cae a la familia de sistema más cercana. Se ve
correcta y legible, pero no es la marca.

## Cómo instalarla

**1 · En la interfaz.** Copia estos cinco archivos en `app/static/fonts/`, con estos nombres
exactos:

```
Satoshi-Light.woff2      (300)
Satoshi-Regular.woff2    (400)
Satoshi-Medium.woff2     (500)
Satoshi-Bold.woff2       (700)
Satoshi-Black.woff2      (900)
```

Las reglas `@font-face` ya están escritas en `app/static/css/sgr.css` y apuntan ahí. No hay
nada que configurar: en cuanto los archivos existen, la tipografía cambia al recargar. Si falta
alguno de los cinco, ese peso cae al respaldo y el resto sigue en Satoshi.

**2 · En los documentos que el sistema genera.** El reporte gerencial en Word, la matriz en
Excel y los reportes de accesos y perfiles piden Satoshi por nombre. Word y Excel no incrustan
la fuente: la buscan en el equipo que abre el archivo. Así que Satoshi tiene que estar
**instalada en el sistema operativo** de quien genera el reporte y de quien lo recibe —el
Comité, el Directorio, auditoría—. Si no está, Word sustituye por otra familia y el documento
se ve distinto en cada máquina.

Para el Directorio, conviene entregar el reporte en PDF: el PDF incrusta la tipografía y se ve
igual en cualquier equipo, tenga Satoshi o no.

## Los pesos y para qué sirve cada uno

| Peso | Uso, según el manual |
|---|---|
| Light 300 | Cifras grandes, uso puntual |
| Regular 400 | Cuerpo de texto |
| Medium 500 | Cuerpo destacado, labels de UI |
| Bold 700 | Títulos de producto, botones |
| Black 900 | Titulares de marca |

El manual también fija el tracking por tamaño: −0.03em en titulares de página, −0.015em en
títulos de sección y de tarjeta, y 0 en cuerpo. La hoja de estilos ya lo aplica.
