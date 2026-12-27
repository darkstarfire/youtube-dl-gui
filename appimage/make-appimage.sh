#!/bin/sh

# Create dist/yt-dlg-<architecture>.AppImage, run get-dependencies.sh first.

set -eu

ARCH=$(uname -m)
VERSION=$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' youtube_dl_gui/version.py)
export ARCH VERSION
export OUTPATH=./dist
export OUTNAME="yt-dlg-$ARCH.AppImage"
export ICON=/usr/share/icons/hicolor/256x256/apps/youtube-dl-gui.png
export DESKTOP="$PWD"/yt-dlg.desktop
export DEPLOY_PYTHON=1
# GTK 3 does not need OpenGL, don't include the drivers. They are only loaded from the
# system if something asks for them
export USE_HOST_DRIVERS=1

# The releases don't have the .zsync file that the update information needs, and
# quick-sharun guesses it from this variable. yt-dlg notifies the new versions
unset GITHUB_REPOSITORY

# Python is not linked to GTK, so it has to be here. quick-sharun skips the ssl and
# hashlib modules by default, but the downloads need them
quick-sharun \
	/usr/bin/yt-dlg \
	/usr/lib/libgtk-3.so* \
	/usr/lib/libnotify.so* \
	/usr/lib/python3*/lib-dynload/_ssl.*.so \
	/usr/lib/python3*/lib-dynload/_hashlib.*.so \
	/usr/lib/python3*/site-packages/wx/_core.*.so \
	/usr/lib/python3*/site-packages/wx/_adv.*.so \
	/usr/lib/python3*/site-packages/wx/_dataview.*.so

quick-sharun --make-appimage
quick-sharun --test ./dist/*.AppImage
