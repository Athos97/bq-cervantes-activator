#!/usr/bin/env python3
"""
Servidor de activación local para un BQ Cervantes propio.

Sustituye, dentro de tu propia red, al servidor landing.mundoreader.com de BQ
(Mundo Reader S.L., empresa desaparecida). Responde con las cabeceras que
WebWizard::hasLandingHeaders() exige, sirve las imágenes que el lector descarga
al activarse y registra cada petición entrante (método, host, ruta, query,
cabeceras, cuerpo) en consola y en un fichero JSONL.

Probado con un Cervantes 3 (bqOS 6.0.3.1): el lector queda activado.

Uso:
    python3 servidor.py                      # HTTP en 0.0.0.0:8080 + HTTPS en 8443
    python3 servidor.py --port 80            # (requiere root o setcap)
    python3 servidor.py --img-size 758x1024  # tamaño de las imágenes de relleno
    python3 servidor.py --tls-port 0         # sin escucha HTTPS

El escucha HTTPS (8443; ap-nmcli.sh redirige ahí el 443 del AP) usa el mismo
manejador con un certificado autofirmado (genera_cert.py). Es solo de
diagnóstico: el Cervantes 3 activa por HTTP y nunca abrió una conexión HTTPS.

Solo librería estándar. Úsalo únicamente en tu propia red y con tu propio lector.
"""

import argparse
import datetime
import json
import os
import ssl
import struct
import sys
import threading
import warnings
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs

AQUI = os.path.dirname(os.path.abspath(__file__))

# --------------------------------------------------------------------------
# TOKEN DIXIO (clave de los diccionarios de Semantix).
# Se envía en la cabecera "dictionaryToken" y en el JSON "tokenDixio" de /ws/.
# Un valor inventado NO sirve: con él la consulta de diccionarios devuelve
# "Couldn't find any result" (ver README, sección Diccionarios). La clave
# válida la emitía BQ por dispositivo; si algún día consigues una, pégala
# aquí tal cual (sin salto de línea final).
# --------------------------------------------------------------------------
DIXIO_TOKEN = "LOCAL-DIXIO-0001"

# --------------------------------------------------------------------------
# Configuración de la respuesta. Se rellena en main() con --base-host.
# Edita aquí los valores; todos deben ser ASCII y no vacíos.
# Contrato verificado en los binarios C3 6.0.3 y C4 7.0.2:
#  - hasLandingHeaders exige la PRESENCIA de las 11 primeras.
#  - syncRequesterServices exige NO VACÍAS: shopName, wsServicesURL,
#    readerPartitionName, shopUrl, shopBookUrl, shopSearchUrl.
#  - con activated=1 se saltan los chequeos de eMail y shopUserAccountUrl.
#  - installContentFromPlatForm DESCARGA en tiempo real las 6 URL de imagen
#    (shopIcon + off/rest/start/update/lowBattery); si alguna falla -> "Link failed".
# --------------------------------------------------------------------------
def cabeceras_landing(base):
    """Cabeceras que el asistente valida (hasLandingHeaders + activación sin tienda)."""
    return {
        # --- obligatorias según WebWizard::hasLandingHeaders (11) ---
        "shopIcon":             f"{base}/img/shopIcon.png",
        "shopName":             "Biblioteca local",
        "deviceModelName":      "Cervantes",
        "eMail":                "lector@localhost",
        "wsServicesURL":        f"{base}/ws",   # sin barra final: el lector concatena "/checkUpdate/..." y la ruta de diccionarios
        "dictionaryToken":      DIXIO_TOKEN,
        "readerPartitionName":  "reader",
        "offDeviceImageUrl":    f"{base}/img/off.png",
        "restDeviceImageUrl":   f"{base}/img/rest.png",
        "startDeviceImageUrl":  f"{base}/img/start.png",
        "updateDeviceImageUrl": f"{base}/img/update.png",
        # --- 6ª imagen que installContentFromPlatForm también descarga ---
        "lowBatteryDeviceImageUrl": f"{base}/img/lowbattery.png",
        # --- activación sin tienda ---
        "activated":            "1",
        "shopUrl":              f"{base}/shop/",
        "shopBookUrl":          f"{base}/shop/book/",
        "shopSearchUrl":        f"{base}/shop/search/",
    }

# JSON que parsea Dictionary::parseAvailableDictionaries: "dictionaries" es un
# MAPA (no lista). Vacío => refresca el dixioKey SIN ofrecer descargas ni lanzar
# el handshake de Semantix (que sí sería imposible de falsificar).
DICT_JSON = json.dumps({"tokenDixio": DIXIO_TOKEN, "dictionaries": {}}).encode()

# Respuestas específicas por ruta (prefijo). Añade aquí lo que vaya pidiendo
# el lector según el log. Valor: (status, content_type, cuerpo_bytes, añadir_cabeceras_landing)
RUTAS = {
    # QFwUpgradeOTA::checkOTAAvailable -> GET {wsServicesURL}/checkUpdate/reader/{modelo}/{SN}/{version}
    # Respuesta JSON; {"available":false} = "no hay actualizaciones".
    "/ws/checkUpdate/": (200, "application/json", b'{"available":false}', False),
    # bqDeviceServices::getDictionaries() -> GET a algún sufijo DESCONOCIDO bajo
    # wsServicesURL (la ruta exacta está en la lib cerrada). En las pruebas con
    # un Cervantes 3 activado "sin tienda" el lector NUNCA pidió nada bajo /ws/.
    # Este catch-all de /ws/ responde el JSON de diccionarios a cualquier otra
    # petición de servicios. DEBE ir después de /ws/checkUpdate/ (más específico).
    "/ws/": (200, "application/json", DICT_JSON, False),
    # "/ws/algo": (200, "application/json", b'{"result":"ok"}', False),
}

# --------------------------------------------------------------------------
# Imágenes de relleno (PNG en escala de grises generado sin dependencias).
# Si existe ./img/<nombre>.png se sirve ese fichero en su lugar.
# --------------------------------------------------------------------------
def png_gris(ancho, alto, nivel_fondo=255, marco=True):
    filas = bytearray()
    for y in range(alto):
        filas.append(0)  # filtro "None"
        if marco and (y < 8 or y >= alto - 8):
            filas.extend(b"\x00" * ancho)
        else:
            fila = bytearray([nivel_fondo]) * ancho
            if marco:
                fila[:8] = b"\x00" * 8
                fila[-8:] = b"\x00" * 8
            filas.extend(fila)

    def chunk(tipo, datos):
        c = struct.pack(">I", len(datos)) + tipo + datos
        return c + struct.pack(">I", zlib.crc32(tipo + datos) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", ancho, alto, 8, 0, 0, 0, 0)  # 8 bits, gris
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(filas), 9)) + chunk(b"IEND", b""))

_cache_png = {}
def imagen(nombre, tam):
    ruta = os.path.join(AQUI, "img", os.path.basename(nombre))
    if os.path.isfile(ruta):
        with open(ruta, "rb") as f:
            return f.read()
    if nombre not in _cache_png:
        if nombre.startswith("shopIcon"):
            _cache_png[nombre] = png_gris(64, 64, 128, marco=False)
        else:
            _cache_png[nombre] = png_gris(*tam)
    return _cache_png[nombre]

# --------------------------------------------------------------------------
# Registro
# --------------------------------------------------------------------------
_lock = threading.Lock()
def registrar(entrada, fichero):
    linea = json.dumps(entrada, ensure_ascii=False)
    with _lock:
        with open(fichero, "a", encoding="utf-8") as f:
            f.write(linea + "\n")
        print("\n" + "=" * 78)
        sni = f"  (SNI {entrada['sni']})" if entrada.get("sni") else ""
        print(f"{entrada['ts']}  {entrada['cliente']}  {entrada['metodo']} "
              f"{entrada.get('esquema', 'http')}://{entrada['host']}{entrada['ruta']}{sni}")
        if entrada["query"]:
            print("  query:", json.dumps(entrada["query"], ensure_ascii=False))
        for k, v in entrada["cabeceras"].items():
            print(f"  > {k}: {v}")
        if entrada.get("cuerpo"):
            print("  cuerpo:", entrada["cuerpo"][:2000])
        print(f"  <- {entrada['respuesta']}")
        sys.stdout.flush()

def registrar_evento(entrada, fichero):
    """Eventos que no son peticiones HTTP (TLS: SNI, handshakes fallidos)."""
    entrada = {"ts": datetime.datetime.now().isoformat(timespec="milliseconds"), **entrada}
    with _lock:
        with open(fichero, "a", encoding="utf-8") as f:
            f.write(json.dumps(entrada, ensure_ascii=False) + "\n")
        print("\n" + "-" * 78)
        print(f"{entrada['ts']}  {entrada.get('cliente', '?')}  [{entrada['evento']}] "
              + "  ".join(f"{k}={v}" for k, v in entrada.items()
                          if k not in ("ts", "cliente", "evento")))
        sys.stdout.flush()

# --------------------------------------------------------------------------
# Manejador HTTP
# --------------------------------------------------------------------------
class Manejador(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "nginx"   # algo genérico
    def version_string(self):
        return self.server_version

    def log_message(self, fmt, *args):
        pass  # usamos nuestro propio registro

    def _cuerpo_peticion(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return b""
        return self.rfile.read(min(n, 10 * 1024 * 1024))

    def _responder(self):
        partes = urlsplit(self.path)
        ruta = partes.path or "/"
        cuerpo_in = self._cuerpo_peticion()
        cfg = self.server.cfg

        status, ctype, cuerpo, landing = None, None, None, True
        for prefijo, resp in RUTAS.items():
            if ruta.startswith(prefijo):
                status, ctype, cuerpo, landing = resp
                break
        if status is None:
            if ruta.startswith("/img/") or ruta.lower().endswith(".png"):
                status, ctype = 200, "image/png"
                cuerpo = imagen(os.path.basename(ruta) or "img.png", cfg.img_size)
                landing = False
            elif "finish" in partes.query:
                # WebWizard::handleURLChanged cierra el asistente (registerOK) si la URL
                # contiene "finish.no.card". Esta página NO lleva cabeceras de landing.
                status, ctype, landing = 200, "text/html; charset=utf-8", False
                cuerpo = (b"<!DOCTYPE html><html><body><h1>Terminado</h1></body></html>")
            elif ruta == "/":
                # Página de landing: cabeceras + botón para terminar el asistente.
                # Cada respuesta con cabeceras dispara syncRequesterServices, por eso
                # solo se envían en la PRIMERA carga (y no en favicon, imágenes, etc.).
                # WebWizard::loadFinished solo refresca la tinta electrónica cada 2
                # cargas (REFRESH_COUNTER=2): con una sola página la pantalla queda en
                # blanco. Por eso la primera salta sola a ?paso=2 (sin cabeceras), cuya
                # carga fuerza el refresco y deja visible el botón "Terminar".
                status, ctype = 200, "text/html; charset=utf-8"
                segunda = "paso=2" in partes.query
                landing = not segunda
                salto = b"" if segunda else b"<meta http-equiv='refresh' content='2;url=/?paso=2'>"
                cuerpo = (b"<!DOCTYPE html><html><head><meta charset='utf-8'>" + salto +
                          b"<title>Cervantes</title>"
                          b"<style>body{font-family:sans-serif;font-size:2em;text-align:center}"
                          b"a{display:block;margin:2em auto;padding:1em;border:4px solid #000;"
                          b"color:#000;text-decoration:none}</style></head><body>"
                          b"<h1>Activaci&oacute;n local</h1>"
                          b"<p>Espera a que desaparezca cualquier di&aacute;logo y pulsa:</p>"
                          b"<a href='/?action=finish.no.card'>Terminar</a></body></html>")
            else:
                status, ctype, landing = 404, "text/plain", False
                cuerpo = b"not found"

        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-cache")
        if landing:
            for k, v in cabeceras_landing(cfg.base).items():
                self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(cuerpo)

        try:
            txt = cuerpo_in.decode("utf-8")
        except UnicodeDecodeError:
            txt = "base64:" + __import__("base64").b64encode(cuerpo_in).decode()
        es_tls = isinstance(self.connection, ssl.SSLSocket)
        registrar({
            "ts": datetime.datetime.now().isoformat(timespec="milliseconds"),
            "cliente": self.client_address[0],
            "esquema": "https" if es_tls else "http",
            "sni": getattr(self.connection, "sni_pedido", None) if es_tls else None,
            "tls": self.connection.version() if es_tls else None,
            "metodo": self.command,
            "host": self.headers.get("Host", ""),
            "ruta": ruta,
            "query": {k: v if len(v) > 1 else v[0]
                      for k, v in parse_qs(partes.query, keep_blank_values=True).items()},
            "query_cruda": partes.query,
            "cabeceras": dict(self.headers.items()),
            "cuerpo": txt,
            "respuesta": f"{status} {ctype} {len(cuerpo)}B"
                         + (" +cabeceras-landing" if landing else ""),
        }, cfg.log)

    do_GET = do_POST = do_PUT = do_HEAD = do_DELETE = do_OPTIONS = _responder


# --------------------------------------------------------------------------
# Escucha HTTPS (mismo manejador). El handshake se hace en el hilo de cada
# conexión para que un cliente que rechaza el certificado no bloquee al resto,
# y su resultado se registra: es la prueba de si el lector valida certificados.
# --------------------------------------------------------------------------
_hilo = threading.local()

# Motivos de fallo habituales (ssl.SSLError.reason) -> lectura humana
MOTIVOS_TLS = {
    "TLSV1_ALERT_UNKNOWN_CA": "el lector RECHAZA el certificado (valida la CA)",
    "SSLV3_ALERT_BAD_CERTIFICATE": "el lector RECHAZA el certificado",
    "SSLV3_ALERT_CERTIFICATE_UNKNOWN": "el lector RECHAZA el certificado",
    "TLSV1_ALERT_ACCESS_DENIED": "el lector RECHAZA el certificado",
    "TLSV1_ALERT_DECRYPT_ERROR": "el lector RECHAZA el certificado (¿pinning?)",
    "HTTP_REQUEST": "llegó HTTP en claro al puerto HTTPS",
    "WRONG_VERSION_NUMBER": "no es TLS (o versión SSL incompatible)",
    "UNSUPPORTED_PROTOCOL": "versión de TLS no admitida",
    "NO_SHARED_CIPHER": "ningún cifrado en común",
    "UNEXPECTED_EOF_WHILE_READING": "el lector cortó durante el handshake (suele ser rechazo del certificado)",
}

def contexto_tls(cert, clave):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1   # el lector es de 2016
    ctx.set_ciphers("ALL:@SECLEVEL=0")
    ctx.load_cert_chain(cert, clave)

    def al_recibir_sni(sock, nombre, _ctx):
        _hilo.sni = nombre
        sock.sni_pedido = nombre
    ctx.sni_callback = al_recibir_sni
    return ctx


class ServidorTLS(ThreadingHTTPServer):
    def process_request_thread(self, request, client_address):
        _hilo.sni = None
        cliente = client_address[0]
        request.settimeout(30)
        try:
            tls = self.contexto.wrap_socket(request, server_side=True)
        except (ssl.SSLError, OSError) as e:
            motivo = getattr(e, "reason", None) or type(e).__name__
            registrar_evento({"evento": "tls_fallo", "cliente": cliente,
                              "sni": _hilo.sni, "motivo": motivo,
                              "lectura": MOTIVOS_TLS.get(motivo, "?"),
                              "detalle": str(e)}, self.cfg.log)
            self.shutdown_request(request)
            return
        registrar_evento({"evento": "tls_ok", "cliente": cliente, "sni": _hilo.sni,
                          "version": tls.version(), "cifrado": (tls.cipher() or ["?"])[0]},
                         self.cfg.log)
        super().process_request_thread(tls, client_address)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8080,
                    help="puerto local (por defecto 8080; redirige 80->8080 con iptables)")
    ap.add_argument("--base-host", default="landing.mundoreader.com",
                    help="host que se pone en las URL de las cabeceras (nombre o IP)")
    ap.add_argument("--img-size", default="1072x1448",
                    help="tamaño de las imágenes de relleno: 1072x1448 (Cervantes 3 y 4, "
                         "por defecto); los modelos antiguos usan 758x1024 o 600x800")
    ap.add_argument("--log", default=os.path.join(AQUI, "peticiones.jsonl"))
    ap.add_argument("--tls-port", type=int, default=8443,
                    help="puerto HTTPS local (por defecto 8443; ap-nmcli.sh redirige 443->8443). 0 = sin HTTPS")
    ap.add_argument("--cert", default=os.path.join(AQUI, "certificado.pem"))
    ap.add_argument("--clave", default=os.path.join(AQUI, "clave.pem"))
    cfg = ap.parse_args()
    cfg.base = "http://" + cfg.base_host
    w, h = cfg.img_size.lower().split("x")
    cfg.img_size = (int(w), int(h))

    srv = ThreadingHTTPServer((cfg.bind, cfg.port), Manejador)
    srv.cfg = cfg
    print(f"Escuchando en {cfg.bind}:{cfg.port}  base={cfg.base}  log={cfg.log}")

    if cfg.tls_port:
        if os.path.isfile(cfg.cert) and os.path.isfile(cfg.clave):
            srv_tls = ServidorTLS((cfg.bind, cfg.tls_port), Manejador)
            srv_tls.cfg = cfg
            srv_tls.contexto = contexto_tls(cfg.cert, cfg.clave)
            threading.Thread(target=srv_tls.serve_forever, daemon=True).start()
            print(f"HTTPS en {cfg.bind}:{cfg.tls_port} (certificado autofirmado {cfg.cert})")
        else:
            print(f"AVISO: sin {cfg.cert} / {cfg.clave} -> sin HTTPS. "
                  f"Genéralos con: python3 {os.path.join(AQUI, 'genera_cert.py')}")
    print("Cabeceras que se envían:")
    for k, v in cabeceras_landing(cfg.base).items():
        print(f"  {k}: {v}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nParado.")


if __name__ == "__main__":
    main()
