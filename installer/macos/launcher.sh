#!/bin/bash
# UnMIX.app's executable (scripts.build_installer puts it in Contents/MacOS).
#
# The app in /Applications is read-only and may carry the download's quarantine, so it
# runs from a copy in ~/Library/Application Support/UnMIX/app, made again whenever the
# app is replaced by another build. The first start (and one after an update) runs
# `uv sync`: Python and the locked packages, under that same folder, with a dialog
# while it downloads. Then `uv run stem-remover` opens the page (STEM_REMOVER_OPEN).
#
# UNMIX_SETUP_ONLY=1 copies and syncs without dialogs and exits: the CI's check.
set -u

contents="$(cd "$(dirname "$0")/.." && pwd)"
bundled="$contents/Resources/app"
data="$HOME/Library/Application Support/UnMIX"
app="$data/app"
log="$data/install.log"
quiet="${UNMIX_SETUP_ONLY:-}"

export UV_CACHE_DIR="$data/uv-cache"
export UV_PYTHON_INSTALL_DIR="$data/python"
export UV_PYTHON_PREFERENCE=only-managed
export UV_NO_DEV=1
export UV_FROZEN=1

case "$(defaults read -g AppleLanguages 2>/dev/null | sed -n 2p)" in
    *es*) spanish=1 ;;
    *) spanish= ;;
esac

text() {  # text SPANISH ENGLISH
    if [ -n "$spanish" ]; then printf '%s' "$1"; else printf '%s' "$2"; fi
}

alert() {  # alert MESSAGE
    [ -n "$quiet" ] && { echo "$1" >&2; return; }
    osascript - "$1" <<'EOF' >/dev/null 2>&1
on run argv
    display alert "UnMIX" message (item 1 of argv) as critical
end run
EOF
}

mkdir -p "$data" && chmod 700 "$data" || exit 1

# A copy of this build's app, keeping the environment made for the last one.
if [ "$(cat "$app/BUILD" 2>/dev/null)" != "$(cat "$bundled/BUILD")" ]; then
    rm -rf "$app.new"
    if ! cp -R "$bundled" "$app.new"; then
        alert "$(text "No se pudo copiar UnMIX en $data." "UnMIX could not be copied into $data.")"
        exit 1
    fi
    xattr -dr com.apple.quarantine "$app.new" 2>/dev/null
    [ -d "$app/.venv" ] && mv "$app/.venv" "$app.new/.venv"
    rm -rf "$app" && mv "$app.new" "$app"
    rm -f "$data/synced"
fi
cd "$app" || exit 1

if [ ! -f "$data/synced" ]; then
    ./uv/uv sync --no-progress >"$log" 2>&1 &
    sync=$!
    dialog=
    if [ -z "$quiet" ]; then
        osascript - "$(text \
            "UnMIX está descargando Python y sus bibliotecas de separación (cerca de 1 GB). Pasa solo la primera vez y puede tardar unos minutos." \
            "UnMIX is downloading Python and its separation libraries (about 1 GB). It happens only the first time and can take a few minutes.")" \
            "$(text "Cancelar" "Cancel")" <<'EOF' >/dev/null 2>&1 &
on run argv
    display dialog (item 1 of argv) buttons {item 2 of argv} with title "UnMIX" with icon note
end run
EOF
        dialog=$!
    fi
    while kill -0 "$sync" 2>/dev/null; do
        if [ -n "$dialog" ] && ! kill -0 "$dialog" 2>/dev/null; then
            kill "$sync" 2>/dev/null  # the dialog's button: cancel
            exit 1
        fi
        sleep 1
    done
    wait "$sync"
    status=$?
    [ -n "$dialog" ] && kill "$dialog" 2>/dev/null
    if [ "$status" -ne 0 ]; then
        alert "$(text \
            "No se pudieron descargar los componentes de UnMIX. Revisá la conexión a Internet y volvé a abrirlo. El detalle está en $log" \
            "UnMIX's components could not be downloaded. Check the Internet connection and open it again. The details are in $log")"
        exit 1
    fi
    touch "$data/synced"
fi

[ -n "$quiet" ] && exit 0
export STEM_REMOVER_OPEN=1
exec ./uv/uv run stem-remover >/dev/null 2>&1  # it logs to its own file
