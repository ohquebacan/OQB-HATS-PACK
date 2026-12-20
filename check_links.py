#!/usr/bin/env python3
"""Comprueba que todos los enlaces de nx-links.json siguen vivos.

Existe por los enlaces que apuntan a /releases/latest/download/: esos no fallan
cuando sale una versión nueva, fallan cuando el autor renombra su archivo. Y
cuando eso pasa no avisa nadie — la entrada simplemente deja de descargar, en
silencio, hasta que alguien la prueba.

Uso:
    python3 check_links.py [ruta/a/nx-links.json]

Devuelve 1 si algún enlace está roto (404, otro error del cliente, sin red),
que es lo que hace fallar el workflow y manda el aviso. Un servidor caído
(5xx, p. ej. el 521 de Cloudflare) no lo hace fallar: sale como aviso en el
resumen, porque no es un enlace que podamos arreglar y fallar por eso cada vez
hacía que los avisos de verdad se perdieran (Nextendo, desde el 14-dic-2026).
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request

TIMEOUT = 30
# Un fallo suelto suele ser la red, no un enlace roto. Solo se da por roto lo
# que falla las tres veces: avisar en falso es la forma de que el aviso se
# ignore.
INTENTOS = 3
ESPERA_ENTRE_INTENTOS = 5
# Cortesía con los servidores, y de paso evita que GitHub nos limite.
PAUSA = 0.3

AGENTE = "OQB-HATS-PACK link check (+https://github.com/ohquebacan/OQB-HATS-PACK)"


def recorrer(nodo, camino=()):
    """Devuelve (camino, url) por cada cadena del json, a cualquier profundidad.

    El catálogo no es plano: 'cfws' anida otro diccionario dentro, así que
    recorrer solo el primer nivel dejaría enlaces sin comprobar."""
    if isinstance(nodo, dict):
        for clave, valor in nodo.items():
            # "cfws" es el aviso para versiones viejas de la app: su enlace no existe a propósito.
            if camino == () and clave == "cfws":
                continue
            yield from recorrer(valor, camino + (clave,))
    elif isinstance(nodo, str) and nodo.startswith(("http://", "https://")):
        yield camino, nodo


def pedir(url, metodo):
    peticion = urllib.request.Request(url, method=metodo, headers={"User-Agent": AGENTE})
    if metodo == "GET":
        # Solo el primer byte: no hace falta bajar el archivo entero para saber
        # que está ahí.
        peticion.add_header("Range", "bytes=0-0")
    with urllib.request.urlopen(peticion, timeout=TIMEOUT) as respuesta:
        return respuesta.status


def comprobar(url):
    """(estado, detalle): "ok", "roto" o "caido" (el servidor responde con 5xx).
    Sigue los redirects, que es lo que hace la propia app."""
    ultimo = "sin respuesta"
    servidor = False
    for intento in range(1, INTENTOS + 1):
        for metodo in ("HEAD", "GET"):
            try:
                codigo = pedir(url, metodo)
                if 200 <= codigo < 300:
                    return "ok", f"HTTP {codigo}"
                ultimo = f"HTTP {codigo}"
                servidor = False
            except urllib.error.HTTPError as error:
                ultimo = f"HTTP {error.code}"
                servidor = error.code >= 500
                # 404 es definitivo: el archivo no está. No hay por qué insistir
                # ni probar el otro método.
                if error.code == 404:
                    return "roto", ultimo
                # 403 y 405 suelen ser que el servidor no admite HEAD; se
                # reintenta con GET antes de darlo por malo.
                if error.code not in (403, 405):
                    break
            except Exception as error:  # red, DNS, TLS, timeout
                ultimo = f"{type(error).__name__}: {error}"
                servidor = False
                break
        if intento < INTENTOS:
            time.sleep(ESPERA_ENTRE_INTENTOS)
    return ("caido" if servidor else "roto"), ultimo


def main():
    ruta = sys.argv[1] if len(sys.argv) > 1 else "nx-links.json"
    with open(ruta, encoding="utf-8") as fichero:
        catalogo = json.load(fichero)

    # Varias secciones comparten la misma url; se comprueba una vez y se
    # informa de todos los sitios donde aparece.
    # Los enlaces de los ports se revisan aparte (update_app_versions.py).
    de_ports = set((catalogo.get("apps_ports") or {}).values()) | set((catalogo.get("iconos_ports") or {}).values())
    donde = {}
    for camino, url in recorrer(catalogo):
        if url in de_ports or (camino and camino[0] in ("apps_ports", "iconos_ports")):
            continue
        donde.setdefault(url, []).append("/".join(camino))

    print(f"{len(donde)} enlaces distintos para comprobar (sin los ports)\n")

    rotos, caidos = [], []
    for numero, (url, sitios) in enumerate(sorted(donde.items()), start=1):
        estado, detalle = comprobar(url)
        marca = {"ok": "ok  ", "roto": "ROTO", "caido": "CAÍDO"}[estado]
        print(f"{marca} [{numero:>2}/{len(donde)}] {sitios[0]} — {detalle}")
        if estado == "roto":
            rotos.append((sitios, url, detalle))
        elif estado == "caido":
            caidos.append((sitios, url, detalle))
        time.sleep(PAUSA)

    print()
    for sitios, url, detalle in caidos:
        # Anotación de GitHub: se ve en el resumen del job sin hacerlo fallar.
        print(f"::warning title=Servidor caído::{', '.join(sitios)} — {url} ({detalle})")
    if not rotos:
        print(f"Ningún enlace roto ({len(donde)} enlaces, {len(caidos)} con el servidor caído).")
    else:
        print(f"{len(rotos)} enlaces no responden:")
        for sitios, url, detalle in rotos:
            print(f"  · {', '.join(sitios)}")
            print(f"    {url}")
            print(f"    {detalle}")

    # El resumen del job, para no tener que abrir el log.
    resumen = os.environ.get("GITHUB_STEP_SUMMARY")
    if resumen:
        with open(resumen, "a", encoding="utf-8") as salida:
            if not rotos:
                salida.write(f"### Catálogo correcto\n\nNingún enlace roto ({len(donde)} enlaces).\n")
            else:
                salida.write(f"### {len(rotos)} enlaces rotos\n\n")
                salida.write("| Entrada | Enlace | Motivo |\n|---|---|---|\n")
                for sitios, url, detalle in rotos:
                    salida.write(f"| {', '.join(sitios)} | `{url}` | {detalle} |\n")
                salida.write(
                    "\nUn enlace a `/releases/latest/download/` que da 404 suele "
                    "significar que el autor renombró su archivo: hay que mirar su "
                    "último release y actualizar el nombre en `nx-links.json`.\n"
                )

            if caidos:
                salida.write(f"\n### {len(caidos)} con el servidor caído (no hace fallar)\n\n")
                salida.write("| Entrada | Enlace | Motivo |\n|---|---|---|\n")
                for sitios, url, detalle in caidos:
                    salida.write(f"| {', '.join(sitios)} | `{url}` | {detalle} |\n")

    return 1 if rotos else 0


if __name__ == "__main__":
    sys.exit(main())
