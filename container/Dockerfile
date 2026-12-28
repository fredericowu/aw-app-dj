# syntax=docker/dockerfile:1
# Build context is the repository root:  docker build -f container/Dockerfile .
#
# Four offline engines (Csound, Python/FluidSynth/Pedalboard, Strudel, scsynth)
# in one image. The last build stage renders every seed song with the network
# disabled and runs the checks, so an image whose engines cannot render offline
# does not build. Only .github/workflows/release.yml pushes it (manual dispatch).

# Sampled instrument banks. p7zip lives in this stage only; the banks are copied into the engines stage.
FROM ubuntu:24.04 AS instruments
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl p7zip-full bzip2 xz-utils \
 && rm -rf /var/lib/apt/lists/*
COPY container/install-instruments.sh /install-instruments.sh
RUN sh /install-instruments.sh

FROM ubuntu:24.04 AS engines
ENV DEBIAN_FRONTEND=noninteractive
# bubblewrap: every engine child runs inside it (dj/sandbox.py); util-linux supplies prlimit.
# supercollider-server only: scsynth, never supercollider-language (QtWebEngine).
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl git xz-utils ffmpeg libpipewire-0.3-0t64 libatomic1 bubblewrap util-linux \
        csound fluidsynth libfluidsynth3 supercollider-server python3 python3-venv \
        ruby sc3-plugins-server sonic-pi-samples \
 && rm -rf /var/lib/apt/lists/*

# Sonic Pi's own compiled synth defs, for the sonicpi engine: ONLY usr/share/sonic-pi/synthdefs/compiled is taken
# from the sonic-pi-server .deb (the package, its Erlang/JACK dependencies and its server are never installed).
# Pinned by version and sha256; VERSION records both plus a hash of the extracted tree, and is in the fingerprint.
ARG SONICPI_SERVER_VERSION=3.2.2~repack-8ubuntu3
ARG SONICPI_SERVER_DEB_SHA256=56771d9e205f81220e63ed88d6f307db27111c510bbbbdc764211789152f9260
RUN apt-get update && mkdir /tmp/sonicpi && cd /tmp/sonicpi \
 && apt-get download "sonic-pi-server=${SONICPI_SERVER_VERSION}" \
 && echo "${SONICPI_SERVER_DEB_SHA256}  sonic-pi-server_${SONICPI_SERVER_VERSION}_all.deb" | sha256sum -c - \
 && dpkg-deb -x sonic-pi-server_*.deb x \
 && mkdir -p /opt/dj/assets/sonicpi \
 && cp -r x/usr/share/sonic-pi/synthdefs/compiled /opt/dj/assets/sonicpi/compiled \
 && cp x/usr/share/doc/sonic-pi-server/copyright /opt/dj/assets/sonicpi/COPYRIGHT \
 && echo "sonic-pi-server ${SONICPI_SERVER_VERSION} deb-sha256=${SONICPI_SERVER_DEB_SHA256} compiled-sha256=$(cd /opt/dj/assets/sonicpi/compiled && sha256sum * | sha256sum | cut -d' ' -f1) defs=$(ls /opt/dj/assets/sonicpi/compiled | wc -l)" > /opt/dj/assets/sonicpi/VERSION \
 && cat /opt/dj/assets/sonicpi/VERSION \
 && cd / && rm -rf /tmp/sonicpi /var/lib/apt/lists/*

# Node 22 from the official tarball, sha256-verified.
ARG NODE_VERSION=22.23.5
ARG NODE_SHA256=cdeb8670a0c81f51b4dc4ac61919f9b1ad917b304bf8221eb939570663d240f8
RUN curl -fsSL -o /tmp/node.tar.xz "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-x64.tar.xz" \
 && echo "${NODE_SHA256}  /tmp/node.tar.xz" | sha256sum -c - \
 && tar -xJf /tmp/node.tar.xz -C /usr/local --strip-components=1 --no-same-owner \
 && rm /tmp/node.tar.xz

# Python venv, every package pinned.
COPY requirements.txt /tmp/requirements.txt
RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt
ENV PATH=/opt/venv/bin:$PATH

# Server-only dependencies (the DJ agent's MCP server). Not in the toolchain fingerprint on purpose: a change
# here never invalidates rendered audio. Constrained by requirements.txt so no pin there can move.
COPY requirements-server.txt /tmp/requirements-server.txt
RUN /opt/venv/bin/pip install --no-cache-dir -c /tmp/requirements.txt -r /tmp/requirements-server.txt \
 && /opt/venv/bin/python -c "import mcp, uvicorn; from mcp.server.fastmcp import FastMCP"

# Strudel: package-lock + npm ci.
WORKDIR /app/strudel-harness
COPY strudel-harness/package.json strudel-harness/package-lock.json ./
RUN npm ci --omit=dev --no-audit --no-fund && npm cache clean --force

# GeneralUser GS from a pinned commit (not main), sha256-verified, licence shipped.
ARG GUGS_COMMIT=684543d5e5efaef08d02be50dcda8d552478fa60
ARG GUGS_SF2_SHA256=9575028c7a1f589f5770fccc8cff2734566af40cd26ed836944e9a5152688cfe
ARG GUGS_LICENSE_SHA256=7b32efefdf95ce38a043799f0659853ddc00fbaa14d8c50f0aca16b9b8b405be
RUN mkdir -p /opt/dj/assets \
 && curl -fsSL -o /opt/dj/assets/GeneralUser-GS.sf2 "https://raw.githubusercontent.com/mrbumpy409/GeneralUser-GS/${GUGS_COMMIT}/GeneralUser-GS.sf2" \
 && echo "${GUGS_SF2_SHA256}  /opt/dj/assets/GeneralUser-GS.sf2" | sha256sum -c - \
 && curl -fsSL -o /opt/dj/assets/GeneralUser-GS-LICENSE.txt "https://raw.githubusercontent.com/mrbumpy409/GeneralUser-GS/${GUGS_COMMIT}/documentation/LICENSE.txt" \
 && echo "${GUGS_LICENSE_SHA256}  /opt/dj/assets/GeneralUser-GS-LICENSE.txt" | sha256sum -c - \
 && dpkg-query -W -f='${Package} ${Version}\n' csound fluidsynth libfluidsynth3 supercollider-server ffmpeg libpipewire-0.3-0t64 bubblewrap ruby3.2 sc3-plugins-server sonic-pi-samples > /opt/dj/assets/apt-versions.txt \
 && node -v > /opt/dj/assets/node-version.txt

# Only the VST3 instruments and selected factory patches survive this layer.
COPY container/install-synths.sh /opt/dj/assets/install-synths.sh
RUN sh /opt/dj/assets/install-synths.sh
# Sampled real instruments (FreePats, MuseScore General) under /usr, which every sandbox binds.
COPY --from=instruments /usr/share/dj-instruments /usr/share/dj-instruments
COPY container/install-instruments.sh /opt/dj/assets/install-instruments.sh
# python -I can import the helper without exposing /app to sandboxed songs.
COPY dj/dj_synth.py /opt/venv/lib/python3.12/site-packages/dj_synth.py

# Application code.
COPY strudel-harness/render.mjs /app/strudel-harness/render.mjs
COPY sonicpi-harness/render.rb /app/sonicpi-harness/render.rb
COPY dj /app/dj
COPY songs /app/songs
COPY knowledge /app/knowledge
COPY skills /app/skills
COPY container/ui /app/ui
COPY container/server.py /app/server.py
ENV PYTHONPATH=/app
WORKDIR /app

# Toolchain fingerprint: sha256 over apt versions, requirements, package-lock, node, the soundfont,
# the Strudel and Sonic Pi harnesses, the Sonic Pi synth-def VERSION record, dj/engines.py and dj/checks.py. Its first 16 hex characters key the render
# cache. image_digest is not knowable here (card 07 supplies DJ_IMAGE_DIGEST at runtime).
ARG DJ_GIT_SHA=unknown
RUN python -m dj.imageid --git-sha "${DJ_GIT_SHA}"

# Render the seed set with NO network and run the checks. A failure fails the build.
FROM engines AS baked
RUN --network=none python -m dj.seedset /app/songs /opt/dj/baked --assets /opt/dj/assets

FROM engines AS final
COPY --from=baked /opt/dj/baked /opt/dj/baked
RUN chmod -R a+rX /opt/dj /app
LABEL org.opencontainers.image.source="https://github.com/fredericowu/aw-app-dj" \
      org.opencontainers.image.licenses="GPL-3.0-or-later"
USER 65534
EXPOSE 8080 8081 8082
# The core adds CAP_CHOWN to every container, and podman turns that into an ambient capability for a non-root
# user. bubblewrap refuses to start while any capability is held, so drop them all before the server starts.
# (docker exec does not pass through here: prefix exec'd sandbox checks with the same wrapper.)
ENTRYPOINT ["setpriv", "--inh-caps=-all", "--ambient-caps=-all", "--"]
CMD ["python", "/app/server.py"]
