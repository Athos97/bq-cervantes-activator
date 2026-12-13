#!/usr/bin/env bash
# Levanta/derriba un punto de acceso Wi-Fi 2,4 GHz con NetworkManager para
# activar un BQ Cervantes con servidor.py (opción A del README).
#
# Uso (como root: sudo o pkexec):
#   ./ap-nmcli.sh up [abierta]      crea y activa el AP
#   ./ap-nmcli.sh down              lo elimina y deja todo como estaba
#   ./ap-nmcli.sh reinicia [abierta]
#
#   abierta = red SIN contraseña (solo para pruebas de compatibilidad, y poco rato)
#
# Variables opcionales (con sudo, pásalas con: sudo VAR=valor ./ap-nmcli.sh up):
#   IFACE=wlan0     interfaz Wi-Fi (por defecto, la primera que encuentre NM)
#   SSID=...        nombre de la red (por defecto CervantesAP)
#   PSK=...         contraseña WPA2 (por defecto cervantes1234; cámbiala si quieres)
#   CAPTURA=1       guarda TODO el tráfico del AP en captura-*.pcap (tcpdump)
#   DEPURA=1        sube el log de wpa_supplicant a "debug" (asociación, WPA2)
#
# Mientras el AP está activo, esa interfaz Wi-Fi deja de estar conectada a tu red
# normal: necesitas otra salida a internet (p. ej. cable) si la quieres mantener.
set -euo pipefail
IFACE="${IFACE:-$(nmcli -t -f DEVICE,TYPE device 2>/dev/null | awk -F: '$2=="wifi"{print $1; exit}')}"
SSID="${SSID:-CervantesAP}"
PSK="${PSK:-cervantes1234}"
CAPTURA="${CAPTURA:-0}"
DEPURA="${DEPURA:-0}"
IP_AP=10.42.0.1          # dirección fija del modo "shared" de NetworkManager
CON=cervantes-ap
DIR="$(cd "$(dirname "$0")" && pwd)"
PIDFILE=/run/cervantes-tcpdump.pid
WPAS=(fi.w1.wpa_supplicant1 /fi/w1/wpa_supplicant1 fi.w1.wpa_supplicant1 DebugLevel)

if [ "$(id -u)" -ne 0 ]; then
  echo "Ejecútalo como root (sudo o pkexec)." >&2; exit 1
fi

quita_redirecciones() {
  for par in 80:8080 443:8443; do
    o=${par%%:*}; d=${par##*:}
    iptables -t nat -D PREROUTING -i "$IFACE" -d "$IP_AP" -p tcp --dport "$o" -j REDIRECT --to-ports "$d" 2>/dev/null || true
  done
}

case "${1:-}" in
up)
  [ -n "$IFACE" ] || { echo "No encuentro ninguna interfaz Wi-Fi; indica IFACE=..." >&2; exit 1; }
  if [ "${2:-}" = "abierta" ]; then
    SEGURIDAD=()
    echo "AVISO: red ABIERTA (sin contraseña). Bájala en cuanto acabes la prueba."
  else
    SEGURIDAD=(wifi-sec.key-mgmt wpa-psk wifi-sec.proto rsn wifi-sec.pairwise ccmp
               wifi-sec.group ccmp wifi-sec.pmf disable wifi-sec.psk "$PSK")
  fi
  # Redirección DNS de mundoreader/nubico/bq al propio AP (dnsmasq interno de NM)
  install -Dm644 "$DIR/dnsmasq-nm-shared.conf" /etc/NetworkManager/dnsmasq-shared.d/cervantes.conf
  nmcli con delete "$CON" >/dev/null 2>&1 || true
  nmcli con add type wifi ifname "$IFACE" con-name "$CON" autoconnect no ssid "$SSID" \
    802-11-wireless.mode ap 802-11-wireless.band bg 802-11-wireless.channel 6 \
    "${SEGURIDAD[@]}" \
    ipv4.method shared ipv4.addresses "$IP_AP/24" ipv6.method disabled
  if [ "$DEPURA" = 1 ]; then
    busctl set-property "${WPAS[@]}" s debug || echo "(no se pudo subir el log de wpa_supplicant)"
  fi
  nmcli con up "$CON"
  # Solo lo dirigido a la IP del AP (el DNS manda ahí mundoreader/nubico/bq) va a
  # servidor.py: 80 -> 8080 y 443 -> 8443, para no necesitar root en el servidor
  # ni chocar con otro servicio que ya use el 80. El resto sale a internet normal.
  quita_redirecciones
  for par in 80:8080 443:8443; do
    iptables -t nat -A PREROUTING -i "$IFACE" -d "$IP_AP" -p tcp --dport "${par%%:*}" -j REDIRECT --to-ports "${par##*:}"
  done
  echo "AP '$SSID' activo en $IFACE ($IP_AP)."
  if [ "$CAPTURA" = 1 ]; then
    # Ojo: captura el tráfico de CUALQUIER aparato que se conecte a este AP.
    PCAP="$DIR/captura-$(date +%Y%m%d-%H%M%S).pcap"
    USUARIO="${SUDO_USER:-$(id -nu "${PKEXEC_UID:-0}")}"   # quien lanzó sudo/pkexec
    nohup tcpdump -i "$IFACE" -U -s 0 -w "$PCAP" -Z "$USUARIO" >"$DIR/tcpdump.log" 2>&1 &
    echo $! > "$PIDFILE"
    echo "Capturando tráfico en $PCAP"
  fi
  echo "Arranca el servidor (sin root): python3 $DIR/servidor.py"
  ;;
down)
  if [ -f "$PIDFILE" ]; then
    kill "$(cat "$PIDFILE")" 2>/dev/null || true
    rm -f "$PIDFILE"
  fi
  [ -n "$IFACE" ] && quita_redirecciones
  nmcli con down "$CON" 2>/dev/null || true
  nmcli con delete "$CON" 2>/dev/null || true
  rm -f /etc/NetworkManager/dnsmasq-shared.d/cervantes.conf
  # Deja wpa_supplicant en su nivel de log normal (por si se usó DEPURA=1)
  busctl set-property "${WPAS[@]}" s info 2>/dev/null \
    || echo "AVISO: no se pudo devolver wpa_supplicant a log 'info' (se normaliza al reiniciar)."
  echo "AP eliminado. Reconecta tu Wi-Fi normal si no lo hace sola."
  ;;
reinicia)
  "$0" down
  "$0" up "${2:-}"
  ;;
*) echo "uso: $0 up [abierta] | down | reinicia [abierta]   (como root)"; exit 1;;
esac
