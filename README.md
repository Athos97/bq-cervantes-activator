# bq-cervantes-activator

Servidor de activación local para lectores **BQ Cervantes** cuyo servidor oficial
ya no existe.

> **English summary.** BQ (Mundo Reader S.L.) shut down and its activation server
> `landing.mundoreader.com` is gone, so a factory-reset BQ Cervantes e-reader can no
> longer be activated. This repo contains a small, dependency-free Python server that
> answers the reader's activation request on your own Wi-Fi network (via a local
> access point plus DNS redirection). It was tested on a **Cervantes 3 (bqOS 6.0.3.1)**:
> the device ends up activated. **Built-in dictionaries still do not work**: they
> need a per-device Semantix key that only BQ could issue (see *Diccionarios*).
> Documentation below is in Spanish.

> **Aviso.** Proyecto independiente, sin relación con BQ, Mundo Reader, Nubico ni
> Semantix; las marcas son de sus dueños. No incluye firmware ni código de BQ.
> Pensado para usarse **solo con tu propio lector y en tu propia red**. Úsalo bajo tu
> responsabilidad.

## Qué consigue y qué no

| | Estado |
|---|---|
| Activar el lector tras un reseteo de fábrica | ✅ Probado en un Cervantes 3, bqOS 6.0.3.1 |
| Pantallas de apagado, reposo, arranque, actualización y batería baja | ⚠️ El lector las descarga durante la activación y pasan a ser las que sirve este servidor: por defecto, un fondo blanco con marco negro. Puedes poner las tuyas (ver [Imágenes](#imágenes)) |
| Diccionarios de serie | ❌ La lista vuelve a aparecer en Ajustes, pero al consultar una palabra responde *"no se encuentra la definición"*. Ver [Diccionarios](#diccionarios) |
| Actualizaciones OTA | ➖ No hay firmware nuevo. El servidor contesta "no hay actualizaciones", pero el lector no llegó a preguntar en las pruebas |
| Tienda, cuenta y vinculación | ➖ No. Es una activación "sin tienda" |
| Cervantes 4 y modelos anteriores | ❔ Sin probar. El contrato de cabeceras está verificado en el binario del Cervantes 4 (bqOS 7.0.2), así que debería funcionar |

## Cómo funciona

```
Cervantes ──Wi-Fi──► AP en tu PC ──DNS──► landing.mundoreader.com = 10.42.0.1
                                           │
                          iptables 80→8080 ▼
                                       servidor.py
```

1. El asistente de activación del lector abre
   `http://landing.mundoreader.com/?serialNumber=…&deviceType=reader&appVersion=bqOS-6.0.3.1&language=es&activated=0&publicKey=…&signature=…`.
   Lo hace por **HTTP en claro**, sin TLS.
2. El DNS del punto de acceso resuelve `mundoreader.com`, `nubico.com` y `bq.com` (con
   todos sus subdominios) a tu PC. El resto de nombres se resuelven con normalidad,
   así que el lector y cualquier otro aparato conectado siguen teniendo internet.
3. `servidor.py` responde con las cabeceras HTTP que exige
   `WebWizard::hasLandingHeaders()` (tabla en [Detalles técnicos](#detalles-técnicos)).
   Con ellas el lector ejecuta `syncRequesterServices`, que descarga las 6 imágenes del
   dispositivo y, si todo va bien, guarda `setting/activated=true`.

## Requisitos

- Un PC Linux con **Wi-Fi capaz de hacer de punto de acceso** (casi todas lo son;
  compruébalo con `iw list | grep -A10 "Supported interface modes"`, debe salir `AP`).
- Python 3.8 o superior. El servidor solo usa la librería estándar.
- Opción A: NetworkManager (Ubuntu, Fedora, Debian de escritorio…). Opción B: `hostapd`
  y `dnsmasq` (por ejemplo, una Raspberry Pi).
- Recomendado: otra conexión a internet (cable) mientras la Wi-Fi hace de AP.
- Solo para el HTTPS de diagnóstico: `python3-cryptography`, que usa `genera_cert.py`.

## Uso

### Opción A: PC con NetworkManager (la más sencilla)

```bash
git clone https://github.com/Athos97/bq-cervantes-activator.git
cd bq-cervantes-activator

sudo ./ap-nmcli.sh up        # crea la red "CervantesAP", contraseña cervantes1234
python3 servidor.py          # en otra terminal; no necesita root
```

Cuando termines:

```bash
sudo ./ap-nmcli.sh down      # borra el AP, las reglas iptables y la config de DNS
```

Opciones de `ap-nmcli.sh`, siempre como variables de entorno:

| Variable | Por defecto | Para qué |
|---|---|---|
| `IFACE` | la primera interfaz Wi-Fi | Interfaz que hace de AP |
| `SSID` / `PSK` | `CervantesAP` / `cervantes1234` | Nombre y contraseña WPA2 de la red |
| `CAPTURA=1` | desactivado | Guarda todo el tráfico del AP en `captura-*.pcap` |
| `DEPURA=1` | desactivado | Log detallado de wpa_supplicant (útil si el lector no se asocia) |

Ejemplo: `sudo SSID=MiAP PSK=otraclave ./ap-nmcli.sh up`.
También vale `pkexec`, pero esa herramienta borra las variables de entorno y pide la ruta
completa: `pkexec env SSID=MiAP "$PWD/ap-nmcli.sh" up`.

Si tienes un cortafuegos activo, permite en la interfaz del AP: DHCP (67/udp),
DNS (53) y 8080/tcp. Con ufw: `sudo ufw allow in on <interfaz>`.

### Opción B: hostapd + dnsmasq (Raspberry Pi o Linux sin NetworkManager)

> Sin probar con un lector real: la activación de referencia se hizo con la opción A.
> La configuración usa los mismos parámetros de red.

```bash
sudo apt install hostapd dnsmasq
sudo systemctl stop dnsmasq hostapd
sudo ip addr add 192.168.50.1/24 dev wlan0 && sudo ip link set wlan0 up
```

`/etc/hostapd/cervantes.conf`:

```
interface=wlan0
driver=nl80211
ssid=CervantesAP
hw_mode=g
channel=6
ieee80211n=1
wmm_enabled=1
auth_algs=1
wpa=2
wpa_key_mgmt=WPA-PSK
rsn_pairwise=CCMP
wpa_passphrase=cervantes1234
country_code=ES
```

```bash
sudo hostapd /etc/hostapd/cervantes.conf                      # terminal 1
sudo dnsmasq --no-daemon --conf-file=dnsmasq-standalone.conf   # terminal 2
sudo python3 servidor.py --port 80                            # terminal 3
```

Si tu interfaz no se llama `wlan0`, ajusta `interface=` en `dnsmasq-standalone.conf`.

### En el lector

1. Conéctalo a `CervantesAP`, desde el asistente de primer arranque o desde
   **Ajustes → Wi-Fi**. Debe recibir una IP `10.42.0.x` (o `192.168.50.x` en la opción B).
2. Pulsa **Activar** en el asistente. No hace falta cuenta: la cabecera `activated: 1`
   hace que el lector se active "sin tienda".
3. En la consola de `servidor.py` verás, por orden:
   - `GET /` con los datos del lector, que se responde con las cabeceras de activación.
   - Las 6 imágenes: `/img/shopIcon.png`, `off`, `rest`, `start`, `update` y
     `lowbattery`, todas con respuesta `200`.
4. La página de activación debería saltar sola a una segunda página con un botón
   **Terminar**. Púlsalo para cerrar el asistente. Esa redirección está probada con
   `curl`, no en el lector; si la pantalla se queda en blanco, consulta
   [Solución de problemas](#solución-de-problemas).
5. Comprueba el resultado: en **Ajustes → Diccionarios** ya no debe pedirte que
   actives el dispositivo.

## Solución de problemas

- **La pantalla se queda en blanco tras pulsar "Activar".** El navegador del asistente
  solo refresca la tinta electrónica cada 2 cargas de página (`REFRESH_COUNTER 2` en
  `WebWizard.cpp`). Por eso la landing redirige sola a `/?paso=2` tras 2 segundos. En
  nuestra prueba, antes de añadir esa redirección, la pantalla se quedó en blanco, pero
  el lector **quedó activado** igualmente: lo importante es que las 6 imágenes se
  descarguen con `200`.
- **El lector no se conecta al AP.** Comprueba la contraseña. El AP usa 2,4 GHz,
  canal 6, WPA2-PSK/CCMP y PMF desactivado, que es lo que entiende el lector. Para ver
  la negociación, repite con `DEPURA=1` y mira
  `journalctl -f -t wpa_supplicant`. En el peor caso, `./ap-nmcli.sh up abierta`
  levanta la red sin contraseña, solo para probar y durante poco tiempo.
- **Llegan consultas DNS pero no llegan peticiones al servidor.** Comprueba que
  `servidor.py` está escuchando en el 8080 y que existe la regla
  `iptables -t nat -S PREROUTING`.
- **"Link failed".** Alguna de las 6 imágenes no se pudo descargar: mira qué ruta
  devolvió error en el log.
- **Otro aparato conectado al AP dice "sin internet".** El PC necesita otra salida a
  internet, como un cable, mientras la Wi-Fi hace de AP.

Comprobación sin el lector:

```bash
curl -sD - -o /dev/null -H 'Host: landing.mundoreader.com' 'http://127.0.0.1:8080/'
```

Debe mostrar las cabeceras `shopName`, `wsServicesURL`, `dictionaryToken` y el resto.

## Imágenes

Durante la activación el lector descarga 6 imágenes y las usa como pantallas del
sistema. Si existe `img/<nombre>.png` junto a `servidor.py`, se sirve ese fichero; si
no, se genera un PNG de relleno: fondo blanco con marco negro, y un cuadrado gris para
el icono. Los nombres son:

`shopIcon.png` (icono, 64×64), `off.png` (apagado), `rest.png` (reposo),
`start.png` (arranque), `update.png` (actualización) y `lowbattery.png` (batería baja).

El tamaño del relleno se cambia con `--img-size`: por defecto `1072x1448`, el de los
Cervantes 3 y 4. Para que las pantallas de tu lector usen imágenes propias, ponlas en
`img/` **antes** de activar.

## Diccionarios

Esto es lo que sabemos, a partir del [código fuente que BQ publicó](https://github.com/bq/cervantes)
y de las pruebas con un Cervantes 3:

- Los ficheros de diccionario (`.dix`) **sobreviven al reseteo de fábrica**. La lista de
  **Ajustes → Diccionarios** la genera la librería de Semantix leyendo los `.dix`
  locales, y tras activar vuelve a aparecer completa.
- La consulta se hace en local con `Semantix::searchHtml(dixioKey, palabra, …)`, una
  librería cerrada, usando la **clave del fichero `/mnt/data/dixioKey`**. El reseteo de
  fábrica borra ese fichero.
- Con el lector activado, una clave inventada hace que `searchHtml` devuelva un
  resultado vacío, y el lector muestra *"no se encuentra la definición"*
  (`Dictionary::translate`, `EMPTY_DICTIO_RESULT`).
- La clave válida la emitía el servidor de BQ para cada dispositivo. Se desconoce si va
  ligada al número de serie; la comprobación está dentro de la librería cerrada.

En resumen, **la activación no basta para recuperar los diccionarios de serie**. Haría
falta una `dixioKey` válida y una forma de escribirla en `/mnt/data`, que no es
accesible por USB. Si consigues una, se pone en `DIXIO_TOKEN` en `servidor.py`. Se
agradecen aportaciones.

## Detalles técnicos

### Cabeceras de la respuesta de activación

`WebWizard::hasLandingHeaders()` exige que estén las 11 primeras.
`syncRequesterServices` exige además que algunas no estén vacías. Con `activated: 1`
se omiten las comprobaciones de cuenta (`eMail`, `shopUserAccountUrl`).

| Cabecera | Valor que envía el servidor |
|---|---|
| `shopIcon` | `http://landing.mundoreader.com/img/shopIcon.png` |
| `shopName` | `Biblioteca local` |
| `deviceModelName` | `Cervantes` |
| `eMail` | `lector@localhost` |
| `wsServicesURL` | `http://landing.mundoreader.com/ws` (sin barra final) |
| `dictionaryToken` | `DIXIO_TOKEN` |
| `readerPartitionName` | `reader` |
| `offDeviceImageUrl`, `restDeviceImageUrl`, `startDeviceImageUrl`, `updateDeviceImageUrl` | `…/img/off.png`, `rest.png`, `start.png`, `update.png` |
| `lowBatteryDeviceImageUrl` | `…/img/lowbattery.png`, la sexta imagen que se descarga |
| `activated` | `1` (activación sin tienda) |
| `shopUrl`, `shopBookUrl`, `shopSearchUrl` | `…/shop/`, `…/shop/book/`, `…/shop/search/` |

Las cabeceras **solo se envían en la primera carga de `/`**: cada respuesta que las
lleva vuelve a lanzar la sincronización.

### Rutas

| Ruta | Respuesta |
|---|---|
| `/` | Página de activación con las cabeceras; redirige a `/?paso=2` |
| `/?paso=2` | Misma página, sin cabeceras, con el botón "Terminar" |
| `/?action=finish.no.card` | Cierra el asistente: lo detecta la URL `finish.no.card` |
| `/img/*.png` | Imágenes (ver [Imágenes](#imágenes)) |
| `/ws/checkUpdate/…` | `{"available":false}` |
| `/ws/…` | `{"tokenDixio": DIXIO_TOKEN, "dictionaries": {}}` |
| Cualquier otra | `404`, sin cabeceras |

Para añadir rutas, edita el diccionario `RUTAS` de `servidor.py`.

### Otro tráfico del lector

Al conectarse, el Cervantes 3 también hace estas peticiones; ninguna es necesaria
para la activación:

- NTP a la puerta de enlace.
- `HEAD` a `google.com` (htpdate) para ajustar la hora.
- La comprobación de conectividad de ConnMan contra `ipv4.connman.net`. Ese servicio
  sigue activo, y por eso las redirecciones de `ap-nmcli.sh` solo afectan al tráfico
  dirigido al propio AP.

### HTTPS (diagnóstico)

`servidor.py` también escucha en el 8443, y `ap-nmcli.sh` redirige allí el 443 del
AP. Usa un certificado autofirmado que se genera una vez con
`python3 genera_cert.py`. Registra el nombre pedido (SNI) y, si el lector rechaza el
certificado, el motivo. Sirve para averiguar si algún servicio usa TLS. Para activar
no hace falta: el Cervantes 3 nunca abrió conexiones HTTPS.

## Ficheros

| Fichero | Para qué |
|---|---|
| `servidor.py` | Servidor de activación: HTTP en el 8080 y HTTPS de diagnóstico en el 8443 |
| `ap-nmcli.sh` | Crea o elimina el AP con NetworkManager, junto con su DNS y las redirecciones (opción A) |
| `dnsmasq-nm-shared.conf` | Redirección DNS para el dnsmasq interno de NetworkManager (lo instala `ap-nmcli.sh`) |
| `dnsmasq-standalone.conf` | dnsmasq autónomo con DHCP y DNS (opción B) |
| `genera_cert.py` | Genera `certificado.pem` y `clave.pem` para el HTTPS de diagnóstico |

## Privacidad

El servidor guarda en `peticiones.jsonl` todo lo que recibe, incluido el **número de
serie** y la **clave pública** de tu lector. Si activas `CAPTURA=1`, el `.pcap` contiene
el tráfico de todo lo que se conecte al AP. Esos ficheros, el certificado y su clave
están en `.gitignore`. No los compartas sin revisarlos.

## Referencias

- Código fuente de la aplicación de los Cervantes publicado por BQ (GPL):
  <https://github.com/bq/cervantes>. Ficheros clave: `bqWizard/src/WebWizard.cpp`,
  `QBookApp/src/QBookApp.cpp` (`syncRequesterServices`) y
  `bqViewer/src/Dictionary.cpp`.

## Licencia

Este proyecto se publica bajo la licencia [MIT](LICENSE). Puedes usarlo, modificarlo
y redistribuirlo libremente, sin garantía de ningún tipo.

La licencia cubre solo el código de este repositorio (el servidor y sus scripts). **No**
cubre el firmware de BQ ni el código fuente de la aplicación de los Cervantes, que tienen
sus propios titulares y licencias (el fuente abierto de BQ es GPL; ver Referencias).
