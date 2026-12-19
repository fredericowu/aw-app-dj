#!/bin/sh
# Sampled instrument banks (SoundFont) for dj_synth.instrument("Grand Piano") and friends.
# Runs in its own Dockerfile stage (needs curl, 7z, bzip2, xz-utils; none of them reach the final image).
# Linux amd64 only, like the rest of the image. Every archive is sha256-pinned; each bank lands in
# $DEST/<slug>/<slug>.sf2 (MuseScore General: .sf3) with its licence/readme text beside it.
set -eu
DEST=${DJ_INSTRUMENTS_DIR:-/usr/share/dj-instruments}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$DEST"

# bank <slug> <archive sha256> <url>
bank() {
    slug=$1 sha=$2 url=$3
    dl="$work/$slug.dl"
    out="$work/$slug"
    mkdir -p "$out" "$DEST/$slug"
    curl -fsSL --retry 3 -o "$dl" "$url"
    echo "$sha  $dl" | sha256sum -c -
    case "$url" in
        *.7z) 7z x -y -o"$out" "$dl" >/dev/null ;;
        *) tar -xf "$dl" -C "$out" ;;
    esac
    sf=$(find "$out" -type f -name '*.sf2')
    [ "$(printf '%s\n' "$sf" | wc -l)" = 1 ] || { echo "$slug: expected exactly one .sf2" >&2; exit 1; }
    cp "$sf" "$DEST/$slug/$slug.sf2"
    find "$out" -type f \( -iname '*.txt' -o -iname '*.md' \) -exec cp {} "$DEST/$slug/" \;
    rm -rf "$dl" "$out"
}

bank grand-piano d243dc3e182a60df2a16e92828c1821cf3eb5748b45e2e2bdcfa9cf7af056026 \
    https://freepats.zenvoid.org/Piano/YDP-GrandPiano/YDP-GrandPiano-SF2-20160804.tar.bz2
bank upright-piano 17c084c6e4205233dc49b34e4bc44a9b2d7c7a2c02b04729ecda77079b07c826 \
    https://freepats.zenvoid.org/Piano/UprightPianoKW/UprightPianoKW-SF2-20220221.7z
bank nylon-guitar 8c192f1fc640a553199a4a43a17ae12354a6a05e3d6aad79bd43b5d29314ff51 \
    https://freepats.zenvoid.org/Guitar/SpanishClassicalGuitar/SpanishClassicalGuitar-SF2-20190618.7z
bank steel-guitar 16ce465c5863aa04f209b52db399c2b7192a96e7509ab32ed547d403b59f48f1 \
    https://freepats.zenvoid.org/Guitar/FSS-SteelStringGuitar/FSS-SteelStringGuitar-SF2-20200521.tar.xz
bank electric-guitar-clean bcea7d4c92a1cc6a26e545a218b34e59037d4bab6cf0fce24396428e6934d69c \
    https://github.com/freepats/electric-guitar-FSBS-clean/releases/download/2026-08-07/EGuitarFSBS-clean-bridge-small-SF2-20260807.7z
bank electric-guitar-jazz d2090931a0339ba6b60c6713bc6d701393d3a420c20e56ad69a8d50de645135d \
    https://github.com/freepats/electric-guitar-FSBS-jazz/releases/download/2026-08-07/EGuitarFSBS-jazz-bridge-small-SF2-20260807.7z
bank electric-bass f5b5cfe04435a9e9037d1f97d515dc596535acf26637db9579d724cd757f179e \
    https://github.com/freepats/electric-bass-YR/releases/download/2019-09-30/FingerBassYR-SF2-20190930.7z
bank tenor-sax f7640cf2039662b15b4521bb5615e1ddc426731559b4c31079cb5e9f50e16fa0 \
    https://freepats.zenvoid.org/Reed/TenorSaxophone/TenorSaxophone-SF2-20200717.tar.bz2
bank clarinet 3f06aa4747cf52fb595d5778b147070a2a0213bcea331005e319d8b11d606a5e \
    https://freepats.zenvoid.org/Reed/Clarinet1/Clarinet-SF2-20190818.tar.xz
bank drum-kit aef4c9e0a96f9a899a7838f65ff07565f6af247bbb4ff31e24dba3331a671a96 \
    https://github.com/freepats/muldjordkit/releases/download/2020-10-18/MuldjordKit-SF2-20201018.7z

# MuseScore General v0.2 (MIT): violin, viola, cello, contrabass, strings, brass, winds. A single compressed .sf3.
ms=https://ftp.osuosl.org/pub/musescore/soundfont/MuseScore_General
mkdir -p "$DEST/musescore-general"
curl -fsSL --retry 3 -o "$DEST/musescore-general/musescore-general.sf3" "$ms/MuseScore_General.sf3"
curl -fsSL --retry 3 -o "$DEST/musescore-general/MuseScore_General_License.md" "$ms/MuseScore_General_License.md"
sha256sum -c - <<'SUMS'
5b85b6c2c61d10b2b91cddd41efcce7b25cd31c8271d511c73afafbef20b6fa3  /usr/share/dj-instruments/musescore-general/musescore-general.sf3
5ad8d737e13c7f01f5b9674872a82a92b4ba253603e8ed14b9db12293550b4b9  /usr/share/dj-instruments/musescore-general/MuseScore_General_License.md
SUMS

chmod -R a+rX "$DEST"
(cd "$DEST" && find . -type f \( -name '*.sf2' -o -name '*.sf3' \) | sort | xargs sha256sum > SHA256SUMS)
