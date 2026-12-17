ARG SCREEN_CONTROL_LAB_BASE=ubuntu:26.04
FROM ${SCREEN_CONTROL_LAB_BASE}
RUN --mount=type=cache,target=/var/cache/sc-apt,sharing=locked,id=screen-control-next-lab-2604 \
    apt-get -o Acquire::Retries=3 update && \
    DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::Retries=3 -o Dir::Cache::archives=/var/cache/sc-apt install -y --no-install-recommends \
    ca-certificates dbus-daemon dbus-x11 mutter-common-bin gnome-shell pipewire wireplumber \
    libgl1-mesa-dri libegl-mesa0 gstreamer1.0-pipewire gstreamer1.0-nice \
    gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-tools python3-gi \
    python3-gst-1.0 gir1.2-gst-plugins-bad-1.0 gir1.2-gtk-4.0 python3-websocket \
    libnss3 libasound2t64 fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
USER ubuntu
WORKDIR /tmp
