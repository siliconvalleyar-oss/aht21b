#!/usr/bin/env bash
#
# install_rpi_connect.sh - instala y configura rpi-connect-lite
#
# Verifica si rpi-connect ya está instalado y configurado.
# Si no, lo instala y ejecuta el flujo de sign-in.
#
# Uso:
#   sudo bash scripts/install_rpi_connect.sh
#
set -euo pipefail

# 1) Actualizar e instalar rpi-connect-lite solo si no está presente
echo "==> Actualizando listas de paquetes..."
sudo apt update -y

if command -v rpi-connect &>/dev/null; then
    echo "==> rpi-connect ya está instalado (omitiendo apt install)."
else
    echo "==> Instalando rpi-connect-lite..."
    sudo apt install -y rpi-connect-lite
fi

# 2) Activar rpi-connect solo si no está ya activado
if rpi-connect status 2>/dev/null | grep -q "Enabled: yes"; then
    echo "==> rpi-connect ya está activado (omitiendo 'rpi-connect on')."
else
    echo "==> Activando rpi-connect..."
    rpi-connect on
fi

# 3) Iniciar sesión de rpi-connect
# Preguntar si ya hay una cuenta conectada
if rpi-connect status 2>/dev/null | grep -q "Account:"; then
    echo "==> Ya hay una cuenta de rpi-connect configurada (omitiendo 'rpi-connect signin')."
else
    echo "==> Ejecutando rpi-connect signin..."
    rpi-connect signin
fi

echo "==> Configuración de rpi-connect completada."

# Permitir conexiones entrantes por Tailscale en el puerto 8080 (web server)
sudo ufw allow in on tailscale0 to any port 8080 proto tcp

# Servir la aplicación por Tailscale en segundo plano
tailscale serve --bg 8080

echo "==> Servidor disponible por Tailscale en el puerto 8080."

# Modos de ejecución del servidor web Flask/FastAPI/app.run()

# Si es Flask
flask run --host=127.0.0.1 --port=8080

# Si es FastAPI con uvicorn
uvicorn main:app --host 127.0.0.1 --port 8080

# Si es un script propio con app.run()
python3 tu_script.py

# Verificar y iniciar servidor web nginx/apache2
sudo systemctl start nginx  # o apache2
sudo systemctl status nginx  # para verificar que arrancó

sudo ss -tulpn | grep 8080

echo "==> Script finalizado."

# --- Bump VERSION, tag y push (seguiendo LEARNINGS.md + tag_and_push.sh)
cd "$(dirname "$0")/.."

# 1) Último tag publicado
LAST_TAG="$(git describe --tags --abbrev=0 2>/dev/null || echo v0.0.0)"
LAST_VERSION="${LAST_TAG#v}"

# 2) Siguiente versión: patch +1, ciclo 0-9
IFS='.' read -r MAJ MIN PATCH <<< "$LAST_VERSION"
if (( PATCH < 9 )); then
    NEXT="${MAJ}.${MIN}.$((PATCH + 1))"
else
    NEXT="${MAJ}.$((MIN + 1)).0"
fi

echo "== Último tag: $LAST_TAG -> próxima versión: $NEXT"

# 3) Bump + tag + push
echo "$NEXT" > VERSION
git add VERSION
git commit -m "chore: bump VERSION to $NEXT"
git tag "v$NEXT"
git push origin main
git push origin "v$NEXT"

echo "✅ v$NEXT pusheado (VERSION=$NEXT)."
echo "==> Instalación y deployment completados."
