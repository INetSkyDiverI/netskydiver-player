#!/bin/sh
# NetSkyDiver Player - installa le dipendenze su Arch, Slackware (15.0 e current) e Debian.
# Uso:  ./install.sh        (chiede sudo solo per i pacchetti di sistema)
set -e
DIR=$(cd "$(dirname "$0")" && pwd)

as_root() {
    if [ "$(id -u)" -eq 0 ]; then "$@"
    elif command -v sudo >/dev/null 2>&1; then sudo "$@"
    else echo "Serve root: esegui lo script come root o installa sudo." >&2; exit 1
    fi
}

fetch() { # url file
    if command -v curl >/dev/null 2>&1; then curl -fsSL --retry 3 -o "$2" "$1"
    else wget -q -O "$2" "$1"
    fi
}

# --- Slackware 15.0: mpv non è nella distribuzione, si compila da SlackBuilds.org
SBO=https://slackbuilds.org/slackbuilds/15.0
sbo_install() { # nome pacchetto, con le sue dipendenze
    if ls /var/log/packages/ /var/lib/pkgtools/packages/ 2>/dev/null |
        grep -q "^$(echo "$1" | sed 's/+/\\+/g')-[^-]*-[^-]*-[^-]*$"; then return 0; fi
    loc=$(awk -v n="$1" '$1=="SLACKBUILD" && $2=="NAME:" {f=($3==n)} f && $2=="LOCATION:" {print substr($3,3); exit}' "$WORK/SLACKBUILDS.TXT")
    [ -n "$loc" ] || { echo "Pacchetto $1 non trovato su SlackBuilds.org" >&2; exit 1; }
    for dep in $(awk -v n="$1" '$1=="SLACKBUILD" && $2=="NAME:" {f=($3==n)} f && $2=="REQUIRES:" {$1=$2=""; print; exit}' "$WORK/SLACKBUILDS.TXT"); do
        [ "$dep" = "%README%" ] || (sbo_install "$dep")
    done
    echo ">>> Compilo $1"
    cd "$WORK"
    fetch "$SBO/$loc.tar.gz" "$1.tar.gz"
    tar xzf "$1.tar.gz"
    cd "$1"
    . "./$1.info"
    if [ "$(uname -m)" = x86_64 ] && [ -n "$DOWNLOAD_x86_64" ] && [ "$DOWNLOAD_x86_64" != UNSUPPORTED ]; then
        DOWNLOAD=$DOWNLOAD_x86_64; MD5SUM=$MD5SUM_x86_64
    fi
    set -- $MD5SUM
    for url in $DOWNLOAD; do
        file=${url##*/}
        fetch "$url" "$file"
        echo "$1  $file" | md5sum -c - >/dev/null || { echo "Checksum errato: $file" >&2; exit 1; }
        shift
    done
    mkdir -p "$WORK/out/$PRGNAM"
    as_root env OUTPUT="$WORK/out/$PRGNAM" TMP="$WORK/build" sh "./$PRGNAM.SlackBuild"
    as_root upgradepkg --install-new --reinstall "$WORK/out/$PRGNAM/"*.t?z
}

. /etc/os-release
case "$ID $ID_LIKE" in
    *arch*)
        as_root pacman -Syu --needed $PACMAN_FLAGS python python-gobject python-cairo python-pillow gtk3 mpv curl unzip
        ;;
    *slackware*)
        # Pensato per un'installazione completa di Slackware.
        if ! command -v mpv >/dev/null 2>&1; then
            if [ "$VERSION_ID" = 15.0 ] && ! grep -q '+' /etc/slackware-version; then
                WORK=$(mktemp -d /tmp/nsd-build.XXXXXX)
                fetch "$SBO/SLACKBUILDS.TXT" "$WORK/SLACKBUILDS.TXT"
                (sbo_install mpv)
                as_root rm -rf "$WORK"
            else
                as_root slackpkg install mpv
            fi
        fi
        ;;
    *debian*|*ubuntu*)
        as_root apt-get install $APT_FLAGS python3-gi python3-gi-cairo python3-cairo python3-pil gir1.2-gtk-3.0 mpv curl unzip
        ;;
    *)
        echo "Distribuzione non riconosciuta: installa a mano GTK3, PyGObject, pycairo, mpv, curl e unzip." >&2
        ;;
esac

cd "$DIR"
case $(uname -m) in
    x86_64) YTDLP=yt-dlp_linux; DENO_ARCH=x86_64 ;;
    aarch64) YTDLP=yt-dlp_linux_aarch64; DENO_ARCH=aarch64 ;;
    *) echo "Architettura non supportata: $(uname -m)" >&2; exit 1 ;;
esac

# Versione autonoma di yt-dlp: non dipende dal Python del sistema.
echo ">>> Scarico yt-dlp"
fetch "https://github.com/yt-dlp/yt-dlp/releases/latest/download/$YTDLP" yt-dlp.tmp
chmod +x yt-dlp.tmp && mv yt-dlp.tmp yt-dlp

# Runtime JavaScript per yt-dlp: se non c'è Deno né Node 22+, Deno va nella cartella del progetto.
node_major=$(node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0)
if [ ! -x deno ] && ! command -v deno >/dev/null 2>&1 && [ "$node_major" -lt 22 ]; then
    echo ">>> Scarico Deno"
    fetch "https://github.com/denoland/deno/releases/latest/download/deno-$DENO_ARCH-unknown-linux-gnu.zip" deno.zip
    unzip -oq deno.zip deno && rm deno.zip
    chmod +x deno
fi

echo "Fatto. Avvia con:  python3 $DIR/rounded-player.py"
