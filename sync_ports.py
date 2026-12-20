#!/usr/bin/env python3
"""Arma la sección Ports de nx-links.json.

En nx-links.json:
  - "apps_ports": nombre -> url, en el orden de la lista;
  - "iconos_ports": url -> url del ícono;
  - "ports": juego -> {"partes": [url, ...]} para la pestaña Ports; las
    entradas «… (PARTE N)» de un mismo juego van juntas y en orden, y una
    «(SOLO ACTUALIZACION) …» lleva "actualizacion": true.

"ports_propios" (nombre -> {"partes": [url, ...], "icono": url}) se suman a
la lista. Uno que reemplaza a otro (mismo nombre, o "reemplaza": [nombre, ...])
toma su lugar en la lista; los demás van al principio.

"ports_cambios" (nombre -> {"url": nueva, "icono": nuevo}) cambia la url o el
ícono de una entrada de la lista.

Uso:
    python3 sync_ports.py            # actualiza nx-links.json
    python3 sync_ports.py --check    # solo dice si cambiaría
"""

import json
import re
import sys
from collections import OrderedDict

CATALOGO = "nx-links.json"
PARTE = re.compile(r"^(.*?)\s*\(\s*PARTE\s*(\d+)\s*\)\s*$", re.IGNORECASE)
SECCION = re.compile(r"^(.*?)\s*\[[^\]]*\]\s*$")
ACTUALIZACION = re.compile(r"^\(\s*SOLO\s+ACTUALIZACI[OÓ]N\s*\)\s*", re.IGNORECASE)


def juego_de(nombre):
    """«X (PARTE 2)» y «X [Inglés] (PARTE 1)» son entradas del juego X."""
    m = PARTE.match(nombre)
    nombre = m.group(1).strip() if m else nombre
    m = SECCION.match(nombre)
    return m.group(1).strip() if m else nombre


def agrupar(ports):
    """Un juego por entrada, con sus partes en orden: «X (PARTE 1)» y
    «X (PARTE 2)» son el juego X en dos zips."""
    juegos = OrderedDict()
    for nombre, url in ports.items():
        m = PARTE.match(nombre)
        juego, numero = (m.group(1).strip(), int(m.group(2))) if m else (nombre, 0)
        actualizacion = bool(ACTUALIZACION.match(juego))
        juego = ACTUALIZACION.sub("", juego).strip() or juego
        entrada = juegos.setdefault(juego, {"partes": [], "actualizacion": actualizacion})
        entrada["partes"].append((numero, url))
    salida = OrderedDict()
    for juego, entrada in juegos.items():
        datos = OrderedDict(partes=[u for _, u in sorted(entrada["partes"], key=lambda p: p[0])])
        if entrada["actualizacion"]:
            datos["actualizacion"] = True
        salida[juego] = datos
    return salida


def aplicar_cambios(catalogo, ports, iconos):
    for nombre, cambio in (catalogo.get("ports_cambios") or {}).items():
        if not isinstance(cambio, dict):
            continue
        if nombre not in ports:
            print(f"aviso: ports_cambios: «{nombre}» no está en la lista")
            continue
        url = cambio.get("url")
        if isinstance(url, str) and url.startswith("https://"):
            viejo = ports[nombre]
            ports[nombre] = url
            if viejo in iconos:
                iconos[url] = iconos.pop(viejo)
        icono = cambio.get("icono")
        if isinstance(icono, str) and icono.startswith("https://"):
            iconos[ports[nombre]] = icono


def propios_de(catalogo):
    """Los ports propios como entradas de la lista: nombre (con «(PARTE N)»
    si son varias partes) -> url, y url -> ícono."""
    planos, iconos = OrderedDict(), OrderedDict()
    for nombre, datos in (catalogo.get("ports_propios") or {}).items():
        if not isinstance(datos, dict):
            continue
        partes = [u for u in datos.get("partes", []) if isinstance(u, str) and u.startswith("https://")]
        for i, url in enumerate(partes, 1):
            planos[f"{nombre} (PARTE {i})" if len(partes) > 1 else nombre] = url
            if isinstance(datos.get("icono"), str):
                iconos[url] = datos["icono"]
        # Secciones: juego base, DLC, actualización, idioma o versiones que se
        # excluyen entre sí (mismo "grupo"). "dlc" y "actualizaciones" sueltos
        # son la forma corta de dos secciones opcionales.
        secciones = []
        for sec in datos.get("secciones", []) or []:
            if isinstance(sec, dict) and isinstance(sec.get("nombre"), str):
                secciones.append(sec)
        if not secciones and (datos.get("dlc") or datos.get("actualizaciones")):
            secciones.append({"nombre": "Juego base", "partes": partes})
            if datos.get("dlc"):
                secciones.append({"nombre": "DLC", "partes": datos["dlc"], "opcional": True})
            if datos.get("actualizaciones"):
                secciones.append({"nombre": "Actualización", "partes": datos["actualizaciones"], "opcional": True})
        if secciones:
            limpias = []
            for sec in secciones:
                urls = [u for u in sec.get("partes", []) if isinstance(u, str) and u.startswith("https://")]
                if not urls:
                    continue
                limpia = OrderedDict(nombre=sec["nombre"], partes=urls)
                if isinstance(sec.get("grupo"), str) and sec["grupo"]:
                    limpia["grupo"] = sec["grupo"]
                elif sec.get("opcional"):
                    limpia["opcional"] = True
                    if sec.get("marcada") is False:
                        limpia["marcada"] = False
                limpias.append(limpia)
                for i, url in enumerate(urls, 1):
                    if url not in partes:
                        planos[f"{nombre} [{sec['nombre']}] (PARTE {i})"] = url
                    if isinstance(datos.get("icono"), str):
                        iconos[url] = datos["icono"]
            propios_de.extras[nombre] = limpias
    return planos, iconos


propios_de.extras = OrderedDict()


def main(base=None):
    solo_comprobar = "--check" in sys.argv
    with open(CATALOGO, encoding="utf-8") as fichero:
        catalogo = json.load(fichero, object_pairs_hook=OrderedDict)

    lista = OrderedDict(base if base is not None else (catalogo.get("apps_ports") or {}))
    iconos = OrderedDict(catalogo.get("iconos_ports") or {})
    anteriores = OrderedDict(catalogo.get("apps_ports") or {})
    # "ports_desactivados" (entrada -> {"url", "icono"}): fuera de la lista
    # hasta que vuelvan; con "activo": true regresan al final y salen de aquí.
    desactivados = OrderedDict(catalogo.get("ports_desactivados") or {})
    for n in list(lista):
        if n in desactivados:
            lista.pop(n)
    for n, d in list(desactivados.items()):
        if isinstance(d, dict) and d.get("activo") is True and isinstance(d.get("url"), str):
            lista[n] = d["url"]
            if isinstance(d.get("icono"), str):
                iconos[d["url"]] = d["icono"]
            desactivados.pop(n)
    if "ports_desactivados" in catalogo:
        catalogo_desactivados = desactivados
    else:
        catalogo_desactivados = None
    aplicar_cambios(catalogo, lista, iconos)
    propios_de.extras.clear()
    propios, iconos_propios = propios_de(catalogo)

    # Juego -> port propio que lo ocupa.
    duenio = OrderedDict()
    for nombre, datos in (catalogo.get("ports_propios") or {}).items():
        otros = datos.get("reemplaza", []) if isinstance(datos, dict) else []
        for n in [nombre] + [o for o in otros if isinstance(o, str)]:
            duenio[n] = nombre
    por_propio = OrderedDict()
    for n, u in propios.items():
        por_propio.setdefault(duenio[juego_de(n)], OrderedDict())[n] = u

    salida, puestos = OrderedDict(), set()
    for n, u in lista.items():
        propio = duenio.get(juego_de(n))
        if propio is None:
            salida[n] = u
        elif propio not in puestos and propio in por_propio:
            salida.update(por_propio[propio])
            puestos.add(propio)
    nuevos = OrderedDict()
    for propio, entradas in por_propio.items():
        if propio not in puestos:
            nuevos.update(entradas)
    ports = OrderedDict(list(nuevos.items()) + list(salida.items()))

    urls = set(ports.values())
    iconos = OrderedDict((u, i) for u, i in iconos.items() if u in urls and u not in iconos_propios)
    iconos.update(iconos_propios)
    iconos = OrderedDict((u, iconos[u]) for u in ports.values() if u in iconos)

    # Los ports van solo en su sección, no en «apps».
    todas = OrderedDict((n, u) for n, u in catalogo.get("apps", OrderedDict()).items() if u not in urls)

    nuevo = OrderedDict()
    for clave, valor in catalogo.items():
        if clave in ("apps_ports", "iconos_ports", "ports"):
            continue
        nuevo[clave] = todas if clave == "apps" else valor
        if clave == "ports_desactivados" and catalogo_desactivados is not None:
            nuevo[clave] = catalogo_desactivados
        if clave == "apps_sistema":
            nuevo["apps_ports"] = ports
    if "apps_ports" not in nuevo:
        nuevo["apps_ports"] = ports
    # Los ports NSP (5.2.1, en "ports_nsp"): su portada también va aquí.
    for datos in (catalogo.get("ports_nsp") or {}).values():
        if isinstance(datos, dict) and isinstance(datos.get("icono"), str):
            for u in datos.get("partes") or []:
                iconos[u] = datos["icono"]
    nuevo["iconos_ports"] = iconos
    nuevo["ports"] = agrupar(ports)
    # Con secciones: "partes" queda con lo que instala una versión vieja de la
    # app (lo obligatorio y la primera de cada grupo) y "secciones" con todo.
    for nombre, secciones in propios_de.extras.items():
        for clave in [c for c in nuevo["ports"] if c.startswith(f"{nombre} [")]:
            nuevo["ports"].pop(clave)
        grupos, partes = set(), []
        for sec in secciones:
            if sec.get("opcional"):
                continue
            if sec.get("grupo"):
                if sec["grupo"] in grupos:
                    continue
                grupos.add(sec["grupo"])
            partes.extend(sec["partes"])
        nuevo["ports"][nombre] = OrderedDict(partes=partes, secciones=secciones)
    # Accesos directos propios: una app con su ícono cada uno.
    for nombre, datos in (catalogo.get("ports_propios") or {}).items():
        accesos = [a for a in datos.get("accesos", []) or [] if isinstance(a, dict) and isinstance(a.get("nro"), str)]
        if accesos and nombre in nuevo["ports"]:
            nuevo["ports"][nombre]["accesos"] = accesos
        # "fijo": N lo deja arriba en «Recientes» (1 primero); "destacado": true
        # lo muestra en el filtro «Destacados» (5.2.0).
        if nombre in nuevo["ports"]:
            fijo = datos.get("fijo")
            if isinstance(fijo, int) and not isinstance(fijo, bool) and fijo > 0:
                nuevo["ports"][nombre]["fijo"] = fijo
            if datos.get("destacado") is True:
                nuevo["ports"][nombre]["destacado"] = True
            # "creditos": quien hizo el port, debajo de la portada (5.2.2).
            if isinstance(datos.get("creditos"), str) and datos["creditos"].strip():
                nuevo["ports"][nombre]["creditos"] = datos["creditos"].strip()
            # "version" y "actualizado" (AAAA-MM-DD): la versión del port en la
            # ficha y la etiqueta «Actualizado» por 15 días (5.3.0).
            # "nota": cómo abrirlo para que corra bien, en la ficha (5.9.1).
            for campo in ("version", "actualizado", "nota"):
                if isinstance(datos.get(campo), str) and datos[campo].strip():
                    nuevo["ports"][nombre][campo] = datos[campo].strip()
            # "requisitos": firmware mínimo y overclock; la ficha avisa antes de
            # bajar algo que no va a abrir (6.1.0).
            req = datos.get("requisitos")
            if isinstance(req, dict):
                limpio = OrderedDict()
                if isinstance(req.get("firmware"), str) and req["firmware"].strip():
                    limpio["firmware"] = req["firmware"].strip()
                if req.get("overclock") is True:
                    limpio["overclock"] = True
                if limpio:
                    nuevo["ports"][nombre]["requisitos"] = limpio
            # "parches": por zip nuevo, de qué subidas viene y qué archivos
            # cambiaron; la app baja solo esos si tenía la de antes (5.4.0).
            parches = datos.get("parches")
            if isinstance(parches, dict):
                partes_port = set(nuevo["ports"][nombre].get("partes", []))
                for sec in nuevo["ports"][nombre].get("secciones", []) or []:
                    partes_port.update(sec.get("partes", []))
                # "bytes": lo que pesan esos archivos, para mostrarlo en la ficha (5.9.5).
                validos = OrderedDict((u, OrderedDict(de=list(v["de"]), archivos=list(v["archivos"]),
                                                      **({"bytes": v["bytes"]} if isinstance(v.get("bytes"), int) else {})))
                                      for u, v in parches.items()
                                      if u in partes_port and isinstance(v, dict) and isinstance(v.get("de"), list) and isinstance(v.get("archivos"), list) and (v["archivos"] or u.lower().endswith(".nsp")))
                if validos:
                    nuevo["ports"][nombre]["parches"] = validos

    if nuevo == catalogo:
        print("sin cambios")
        return 0
    agregados = [n for n in ports if n not in anteriores]
    quitados = [n for n in anteriores if n not in ports]
    print(f"ports: {len(ports)} ({len(agregados)} nuevos, {len(quitados)} quitados)")
    for n in agregados[:20]:
        print(f"  + {n}")
    for n in quitados[:20]:
        print(f"  - {n}")
    if solo_comprobar:
        return 1
    with open(CATALOGO, "w", encoding="utf-8") as fichero:
        json.dump(nuevo, fichero, ensure_ascii=False, indent=4)
        fichero.write("\n")
    print(f"{CATALOGO} actualizado")
    return 0


if __name__ == "__main__":
    sys.exit(main())
