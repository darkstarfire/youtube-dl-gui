#!/bin/sh

# Install the build dependencies of the files for 32 bits, inside of an i386 container of
# Debian 12: it has wxPython for i686, and PyPI does not. From the root of the project:
#
#   docker run --rm --platform linux/386 -v "$PWD":/src -w /src i386/debian:12-slim \
#     sh -c "i686/get-dependencies.sh && i686/make-appimage.sh"
#
# Docker 29.4.2 also needs --security-opt seccomp=unconfined

set -eu

export DEBIAN_FRONTEND=noninteractive

# Without the option it does not fail when there is no network
apt-get update -q -o APT::Update::Error-Mode=any
apt-get install -yq --no-install-recommends \
	adwaita-icon-theme \
	binutils \
	ca-certificates \
	curl \
	fontconfig-config \
	libgtk-3-0 \
	libnotify4 \
	libpython3.11 \
	librsvg2-common \
	python3 \
	python3-polib \
	python3-pubsub \
	python3-setuptools \
	python3-venv \
	python3-wxgtk4.0 \
	shared-mime-info \
	squashfs-tools \
	xkb-data
