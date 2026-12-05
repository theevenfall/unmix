#!/bin/bash
# "Uninstall UnMIX.app"'s executable, in the .dmg beside UnMIX.app (scripts.build_installer).
#
# Dragging UnMIX to the Trash leaves what its first start downloaded (Python and the
# libraries, about 1 GB, in ~/Library/Application Support/UnMIX) and the library: this
# removes both, the library only when the user says so (keeping it is the default),
# and the app itself when it is ours (its bundle id).
#
# UNMIX_UNINSTALL_YES=1 asks nothing (the CI's check); UNMIX_UNINSTALL_LIBRARY=1 then
# also deletes the library.
set -u

bundle_id="io.github.theevenfall.unmix"
data="$HOME/Library/Application Support/UnMIX"
library="$HOME/Library/Caches/unmix"  # paths.work_dir()'s parent: songs, settings, logs
quiet="${UNMIX_UNINSTALL_YES:-}"

case "$(defaults read -g AppleLanguages 2>/dev/null | sed -n 2p)" in
    *es*) spanish=1 ;;
    *) spanish= ;;
esac

text() {  # text SPANISH ENGLISH
    if [ -n "$spanish" ]; then printf '%s' "$1"; else printf '%s' "$2"; fi
}

ask() {  # ask MESSAGE NO YES: true when the user picks YES (NO is the default)
    local answer
    answer=$(osascript - "$1" "$2" "$3" <<'EOF' 2>/dev/null
on run argv
    button returned of (display dialog (item 1 of argv) buttons {item 2 of argv, item 3 of argv} default button 1 with title "UnMIX" with icon caution)
end run
EOF
    )
    [ "$answer" = "$3" ]
}

if [ -z "$quiet" ]; then
    ask "$(text \
        "¿Desinstalar UnMIX? Se borran la app y lo que descargó (Python y sus bibliotecas)." \
        "Uninstall UnMIX? The app and what it downloaded (Python and its libraries) are deleted.")" \
        "$(text "Cancelar" "Cancel")" "$(text "Desinstalar" "Uninstall")" || exit 0
fi

# Its server and any separation run from the copy under $data.
pkill -f "$data/" 2>/dev/null

if [ -n "$quiet" ]; then
    [ -n "${UNMIX_UNINSTALL_LIBRARY:-}" ] && rm -rf "$library"
elif [ -d "$library" ] && ask "$(text \
        "¿Borrar también tu biblioteca (las canciones separadas, sus ajustes y las copias de seguridad)? Si pensás volver a instalarlo, conservala y la vas a encontrar como estaba." \
        "Delete your library too (the separated songs, their settings and the backups)? If you plan to install it again, keep it and you'll find it as it was.")" \
        "$(text "Conservarla" "Keep it")" "$(text "Borrarla" "Delete it")"; then
    rm -rf "$library"
fi

rm -rf "$data"
for app in "/Applications/UnMIX.app" "$HOME/Applications/UnMIX.app"; do
    if [ "$(defaults read "$app/Contents/Info" CFBundleIdentifier 2>/dev/null)" = "$bundle_id" ]; then
        rm -rf "$app"
    fi
done

if [ -z "$quiet" ]; then
    osascript -e "display dialog \"$(text "UnMIX se desinstaló." "UnMIX was uninstalled.")\" buttons {\"OK\"} default button 1 with title \"UnMIX\"" >/dev/null 2>&1
fi
exit 0
