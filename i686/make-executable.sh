#!/bin/sh

# Create dist/yt-dlg_x86, run get-dependencies.sh first.

set -eu

LIBRARIES=/usr/lib/i386-linux-gnu
VENV=$(mktemp -d)

python3 setup.py build_trans

# wxPython is the one of Debian. The wheel of PyInstaller has a bootloader of 32 bits
python3 -m venv --system-site-packages "$VENV"
# The executables of PyInstaller 5, the version of the other ones, can't be opened with
# the security fixes of this Python: "No module named 'ipaddress'"
"$VENV"/bin/python -m pip install "setuptools<81" pyinstaller==6.16.0

# The same options as the executable of 64 bits, see .github/workflows/release.yml. It
# also has the libraries of Wayland, but PyInstaller 6 does not add them by itself
"$VENV"/bin/python -m PyInstaller -w -F \
	--add-data=youtube_dl_gui/data:youtube_dl_gui/data \
	--add-data=youtube_dl_gui/locale:youtube_dl_gui/locale \
	--add-binary="$LIBRARIES"/gdk-pixbuf-2.0/2.10.0/loaders/libpixbufloader-svg.so:pixbuf \
	--add-binary="$LIBRARIES"/libwayland-client.so.0:. \
	--add-binary="$LIBRARIES"/libwayland-cursor.so.0:. \
	--add-binary="$LIBRARIES"/libwayland-egl.so.1:. \
	--exclude-module=tests \
	--runtime-hook=runtime_hooks/system_modules.py \
	--strip \
	--noconfirm \
	--name=yt-dlg_x86 \
	youtube_dl_gui/__main__.py

rm -rf "$VENV"
