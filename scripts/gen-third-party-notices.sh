#!/usr/bin/env bash
# Erzeugt THIRD-PARTY-NOTICES.txt fuer das Offline-Bundle (OSS-CLEARING.md, O-391): Liste aller
# GPL-/LGPL-/AGPL-lizenzierten Systempakete in den ausgelieferten Images mit Version, Lizenzkennung
# und Copyright-Datei, ein schriftliches Quellcode-Angebot fuer alle diese Pakete und die
# Lizenzvolltexte. Die Angaben kommen aus den fertig gebauten Images, damit sie nicht von der
# ausgelieferten Version abweichen. Debian/Ubuntu-Images werden ueber dpkg, Alpine-Images ueber
# apk gelesen.
#
# Aufruf: CODENA_NOTICE_CONTACT="<Adresse fuer Quellcode-Anfragen>" \
#         gen-third-party-notices.sh <ausgabedatei> <image> [<image> ...]
set -euo pipefail

out="$1"; shift
contact="${CODENA_NOTICE_CONTACT:-}"
if [ -z "$contact" ]; then
    echo "CODENA_NOTICE_CONTACT fehlt: Postanschrift oder E-Mail fuer Quellcode-Anfragen (GPL/LGPL)." >&2
    exit 1
fi

# Liest im Image: je Paket "name<TAB>version<TAB>lizenzen" fuer alle Pakete mit (A/L)GPL-Anteil.
list_script='
if command -v dpkg-query >/dev/null 2>&1; then
    dpkg-query -W -f="\${binary:Package}\t\${Version}\n" | while IFS="	" read -r pkg version; do
        base=${pkg%%:*}
        file=/usr/share/doc/$base/copyright
        [ -f "$file" ] || continue
        lic=$(grep -oE "\b(AGPL|LGPL|GPL)(-[0-9.]+(\+|-or-later|-only)?)?\b" "$file" | sort -u | tr "\n" " ")
        [ -z "$lic" ] && grep -qiE "GNU (Affero |Lesser |Library )?General Public License" "$file" && lic="GPL-Familie"
        [ -n "$lic" ] && printf "%s\t%s\t%s\n" "$base" "$version" "$lic"
    done
elif command -v apk >/dev/null 2>&1; then
    apk list -I 2>/dev/null | sed -n "s/^\([^ ]*\) [^ ]* {[^}]*} (\(.*\)) \[installed\]$/\1\t\2/p" | while IFS="	" read -r nv lic; do
        case "$lic" in *GPL*) printf "%s\t%s\t%s\n" "${nv%-*-r*}" "${nv#${nv%-*-r*}-}" "$lic" ;; esac
    done
fi
'

workdir=$(mktemp -d)
trap 'rm -rf "$workdir"' EXIT
seen=" "
debian_image=""

for image in "$@"; do
    docker run --rm --entrypoint sh "$image" -c "$list_script" | sort -u > "$workdir/list" || true
    if docker run --rm --entrypoint sh "$image" -c 'command -v dpkg-query' >/dev/null 2>&1; then
        [ -n "$debian_image" ] || debian_image="$image"
        kind=debian
    else
        kind=alpine
    fi
    {
        echo "== $image"
        printf '%-40s %-40s %s\n' "Paket" "Version" "Lizenzkennung(en)"
        while IFS="$(printf '\t')" read -r pkg version lic; do
            printf '%-40s %-40s %s\n' "$pkg" "$version" "$lic"
        done < "$workdir/list"
        echo
    } >> "$workdir/tables"
    # Copyright-Dateien nur fuer noch nicht aufgefuehrte Paketversionen, alle in einem Lauf je Image.
    new=""
    while IFS="$(printf '\t')" read -r pkg version _; do
        case "$seen" in *" $pkg=$version "*) continue ;; esac
        seen="$seen$pkg=$version "
        new="$new $pkg"
    done < "$workdir/list"
    if [ "$kind" = debian ] && [ -n "$new" ]; then
        # shellcheck disable=SC2016
        docker run --rm --entrypoint sh "$image" -c '
            for pkg in "$@"; do
                echo "== $pkg $(dpkg-query -W -f="\${Version}" "$pkg" 2>/dev/null) — /usr/share/doc/$pkg/copyright"
                cat "/usr/share/doc/$pkg/copyright"
                echo
            done' sh $new >> "$workdir/copyrights"
    fi
done

{
    echo "THIRD-PARTY NOTICES — Codena"
    echo "============================"
    echo
    echo "Die Codena-Images enthalten neben Codena-Code und Python-/Node-Bibliotheken (Lizenzuebersicht:"
    echo "OSS-CLEARING.md) Systempakete der Basisdistributionen (Debian, Alpine). Die unten aufgefuehrten"
    echo "Pakete stehen ganz oder teilweise unter der GNU General Public License (GPL), der GNU Lesser/"
    echo "Library General Public License (LGPL) oder der GNU Affero General Public License (AGPL)."
    echo "Codena-Code ist mit GPL-Programmen nicht gelinkt; sie werden, wo Codena sie nutzt, als eigene"
    echo "Prozesse aufgerufen. Keines der Pakete ist veraendert."
    echo
    echo "ANGEBOT ZUR QUELLCODE-ABGABE (GPL-2.0 §3 b, GPL-3.0 §6 b, LGPL-2.1 §6 c, LGPL-3.0 §4)"
    echo "-------------------------------------------------------------------------------------"
    echo "Fuer mindestens drei Jahre ab Auslieferung und solange Ersatzteile oder Support angeboten werden,"
    echo "erhaelt jeder Dritte auf Anfrage den vollstaendigen korrespondierenden Quellcode aller unten"
    echo "aufgefuehrten Pakete in genau der ausgelieferten Version, auf einem ueblichen Datentraeger oder"
    echo "zum Download, zu nicht mehr als den Kosten der Abgabe. Anfragen an:"
    echo
    echo "    $contact"
    echo
    echo "Die Quellen sind ausserdem oeffentlich verfuegbar: Debian 'apt-get source <paket>=<version>',"
    echo "https://snapshot.debian.org/ und https://sources.debian.org/; Alpine ueber"
    echo "https://gitlab.alpinelinux.org/alpine/aports (Paketversion -rN entspricht dem aports-Stand)."
    echo
    echo "PAKETE JE IMAGE"
    echo "---------------"
    cat "$workdir/tables"
    echo "COPYRIGHT-DATEIEN (Debian, je Paketversion einmal)"
    echo "-------------------------------------------------"
    [ -f "$workdir/copyrights" ] && cat "$workdir/copyrights"
    if [ -n "$debian_image" ]; then
        for text in GPL-2 GPL-3 LGPL-2.1 LGPL-3; do
            echo "== Volltext $text (Debian /usr/share/common-licenses/$text)"
            docker run --rm --entrypoint cat "$debian_image" "/usr/share/common-licenses/$text" || true
            echo
        done
    fi
} > "$out"
echo "THIRD-PARTY-NOTICES: $(grep -c '' "$workdir/tables") Tabellenzeilen, $(grep -c '^== .* — /usr/share/doc/' "$workdir/copyrights" 2>/dev/null || echo 0) Copyright-Dateien -> $out" >&2
