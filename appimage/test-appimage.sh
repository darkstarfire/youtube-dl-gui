#!/bin/sh

# Check that the AppImage opens its window in several distributions, on X11 and on
# Wayland without XWayland. The containers don't have GTK, Python nor FUSE.
#
# Usage: [IMAGES="debian:12..."] ./test-appimage.sh yt-dlg-x86_64.AppImage
# It needs docker, Xvfb, xwininfo and weston

set -eu

APPIMAGE=$(readlink -f "$1")
# Old and new ones, Alpine uses musl instead of glibc
IMAGES=${IMAGES:-ubuntu:16.04 debian:12 fedora:latest alpine:latest}
WAIT=25
LOGS=$(mktemp -d)
XDG_RUNTIME_DIR=$(mktemp -d)
export XDG_RUNTIME_DIR
FAILED=0

chmod +x "$APPIMAGE"

start() { # name image options...
	container=$1 container_image=$2
	shift 2
	# shellcheck disable=SC2086
	docker run --detach --name "$container" ${DOCKER_OPTIONS:-} \
		--volume "$APPIMAGE":/yt-dlg.AppImage:ro \
		--env APPIMAGE_EXTRACT_AND_RUN=1 \
		"$@" "$container_image" /yt-dlg.AppImage >/dev/null
}

check() { # name
	if [ "$(docker inspect --format '{{.State.Running}}' "$1")" != true ]; then
		echo "::error::$1: yt-dlg was closed"
		FAILED=1
	else
		echo "$1: yt-dlg is running"
	fi
	docker logs "$1" 2>&1 | tail -n 20
	docker rm --force "$1" >/dev/null
}

weston --backend=headless-backend.so --socket=wayland-test \
	--idle-time=0 >"$LOGS"/weston.log 2>&1 &
WESTON=$!
XVFBS=""
number=90

for image in $IMAGES; do
	docker image inspect "$image" >/dev/null 2>&1 || docker pull --quiet "$image"
	# Every container has its own X server
	number=$((number + 1))
	Xvfb ":$number" -ac -screen 0 1280x800x24 >/dev/null 2>&1 &
	XVFBS="$XVFBS $!"
done

sleep 3
if [ ! -S "$XDG_RUNTIME_DIR"/wayland-test ]; then
	cat "$LOGS"/weston.log
	echo "::error::weston was not started"
	exit 1
fi
number=90

for image in $IMAGES; do
	number=$((number + 1))
	name=$(echo "$image" | tr ':/' '--')
	start "x11-$name" "$image" \
		--volume /tmp/.X11-unix:/tmp/.X11-unix --env DISPLAY=":$number"
	start "wayland-$name" "$image" \
		--volume "$XDG_RUNTIME_DIR":/run/wayland \
		--env XDG_RUNTIME_DIR=/run/wayland --env WAYLAND_DISPLAY=wayland-test
done

sleep "$WAIT"
number=90

for image in $IMAGES; do
	number=$((number + 1))
	name=$(echo "$image" | tr ':/' '--')
	if ! DISPLAY=":$number" xwininfo -root -tree | grep '"yt-dlg'; then
		echo "::error::$name: there is not a window on X11"
		FAILED=1
	fi
	check "x11-$name"
	check "wayland-$name"
done

# shellcheck disable=SC2086
kill $WESTON $XVFBS || :
exit "$FAILED"
