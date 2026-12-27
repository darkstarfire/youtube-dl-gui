#!/bin/sh

# Install yt-dlg in /usr, inside of the Arch Linux container of Anylinux.
# See https://github.com/pkgforge-dev/TEMPLATE-AppImage

set -eu

BUILD_PACKAGES="
	python-build
	python-installer
	python-polib
	python-setuptools
	python-wheel
"

echo "Installing package dependencies..."
echo "---------------------------------------------------------------"
# shellcheck disable=SC2086
pacman -Syu --noconfirm \
	libnotify       \
	python-pypubsub \
	python-wxpython \
	$BUILD_PACKAGES

echo "Building yt-dlg..."
echo "---------------------------------------------------------------"
python setup.py build_trans
python -m build --wheel --no-isolation --outdir ./appimage-wheel .
python -m installer --destdir=/ ./appimage-wheel/*.whl

# All the modules of Python are added to the AppImage
# shellcheck disable=SC2086
pacman -Rns --noconfirm $BUILD_PACKAGES

# It must be the last one, pacman would install the original packages again
echo "Installing debloated packages..."
echo "---------------------------------------------------------------"
get-debloated-pkgs --add-common --prefer-nano ! mesa ! vulkan
