#!/usr/bin/env bash
# Ejecutar desde el repositorio clonado, como root o mediante sudo.
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
    echo "Ejecutar con sudo bash deploy/instalar.sh"
    exit 1
fi

origen="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
destino="/opt/citywin-historias"

# Frenar el timer y esperar la ejecución actual durante una actualización.
timer_activo=false
if systemctl is-active --quiet citywin-historias.timer; then
    timer_activo=true
    systemctl stop citywin-historias.timer
fi
for ((intento=0; intento<310; intento++)); do
    estado="$(systemctl show citywin-historias.service -p ActiveState --value 2>/dev/null || true)"
    [[ "$estado" != "active" && "$estado" != "activating" ]] && break
    sleep 1
done
if [[ "$estado" == "active" || "$estado" == "activating" ]]; then
    echo "La ejecución anterior sigue activa. Revisar antes de actualizar. Timer detenido."
    exit 1
fi

apt-get update
apt-get install -y python3 python3-venv ca-certificates
python3 -c 'import sys; assert sys.version_info >= (3, 10), "Se requiere Python 3.10+"'
id citywin-historias >/dev/null 2>&1 || useradd --system --home-dir "$destino" --shell /usr/sbin/nologin citywin-historias
install -d -m 0755 "$destino"
for archivo in historias.py generar_catalogo.py horarios.json catalogo.json requirements.txt README.md .env.example; do
    install -m 0644 "$origen/$archivo" "$destino/$archivo"
done
if [[ ! -f "$destino/.env" ]]; then
    install -m 0640 "$destino/.env.example" "$destino/.env"
fi
chown root:citywin-historias "$destino/.env"
chmod 0640 "$destino/.env"
python3 -m venv "$destino/.venv"
"$destino/.venv/bin/python" -m pip install -r "$destino/requirements.txt"
"$destino/.venv/bin/python" "$destino/historias.py" plan
install -m 0644 "$origen/deploy/citywin-historias.service" /etc/systemd/system/citywin-historias.service
install -m 0644 "$origen/deploy/citywin-historias.timer" /etc/systemd/system/citywin-historias.timer
systemctl daemon-reload
if [[ "$timer_activo" == "true" ]]; then
    systemctl start citywin-historias.timer
    echo "Actualización terminada. Timer reanudado; .env y SQLite conservados."
else
    echo "Instalado. Completar /opt/citywin-historias/.env y verificar cuenta antes de activar el timer."
fi
