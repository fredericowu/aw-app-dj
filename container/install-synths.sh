#!/bin/sh
# Linux amd64 only, like the Node distribution in this image.
set -eu
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
curl -fsSL --retry 3 -o surge.deb https://github.com/surge-synthesizer/releases-xt/releases/download/1.3.4/surge-xt-linux-x64-1.3.4.deb
curl -fsSL --retry 3 -o dexed.zip https://github.com/asb2m10/dexed/releases/download/v1.1.1/Dexed-1.1.1-lnx.zip
sha256sum -c - <<'SUMS'
a6e55064487f624147d515b9ae5fc79a568b69746675b2083abde628ca7bb151  surge.deb
54127bb66a88e5dff23001d2c4141b47da233f71290b02be070e3f7326cb7ba6  dexed.zip
SUMS
dpkg-deb -x surge.deb surge
python -m zipfile -e dexed.zip dexed
mkdir -p /usr/lib/vst3 /usr/share/doc/dexed /usr/share/doc/surge-xt
mv dexed/Dexed.vst3 'surge/usr/lib/vst3/Surge XT.vst3' /usr/lib/vst3/
mv dexed/LICENSE /usr/share/doc/dexed/copyright
mv surge/usr/share/surge-xt/doc/copyright /usr/share/doc/surge-xt/
cd surge
for patch in 'Leads/Classic Lead 1' 'Leads/Sine Lead' 'Pads/Bell Pad' 'Pads/Choir Pad Thing' 'Pads/Ghost Pad' \
    'Basses/Sub 1' 'Basses/FM Bass 1' 'Basses/Rubber Bass' 'Keys/EP 1' 'Keys/Soft Suitcase' 'Keys/House Organ' \
    'Plucks/Clean' 'Plucks/Bell 1' 'Brass/Synth Brass 1' 'Winds/Flute 1'; do
    cp --parents "usr/share/surge-xt/patches_factory/$patch.fxp" /
done
