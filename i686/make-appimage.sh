#!/bin/sh

# Create dist/yt-dlg-i686.AppImage, run get-dependencies.sh first.
#
# The tools of Anylinux (quick-sharun, sharun, uruntime) don't exist for i686. This does
# the same by hand: all the libraries, even glibc, are in the AppImage and they are
# loaded with its own ld-linux.so.2.

set -eu

# Static, it does not need the libfuse of the system. Always the same version
RUNTIME=https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-i686
RUNTIME_SHA256=e72ea0b140a0a16e680713238a6f30aad278b62c4ca17919c554864124515498

SOURCE=$(dirname "$(readlink -f "$0")")
VERSION=$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' youtube_dl_gui/version.py)
OUTPUT=dist/yt-dlg-i686.AppImage
WORK=$(mktemp -d)
APPDIR=$WORK/AppDir
# Paths of Debian
MULTIARCH=/usr/lib/i386-linux-gnu
PYTHON=$(python3 -c 'import sysconfig; print(sysconfig.get_path("stdlib"))')
PACKAGES=/usr/lib/python3/dist-packages
LOADER=$MULTIARCH/gdk-pixbuf-2.0/2.10.0/loaders/libpixbufloader-svg.so
# It must have the length of $MULTIARCH
NOWHERE=/nonexistent/yt-dlg-x86

mkdir -p "$APPDIR$MULTIARCH" "$APPDIR$PACKAGES" "$APPDIR"/usr/bin \
	"$APPDIR"/usr/share/glib-2.0 "$APPDIR"/usr/share/mime \
	"$APPDIR"/etc/ssl/certs dist

echo "Adding Python and yt-dlg..."
echo "---------------------------------------------------------------"
python3 setup.py build_trans
cp -RL "$PYTHON" "$APPDIR"/usr/lib/
cp -L /usr/bin/python3 "$APPDIR"/usr/lib/python3-i686
cp -R "$PACKAGES"/wx "$PACKAGES"/pubsub "$PACKAGES"/six.py youtube_dl_gui \
	"$APPDIR$PACKAGES"
rm -rf "$APPDIR$PYTHON"/config-* "$APPDIR$PYTHON"/dist-packages \
	"$APPDIR$PYTHON"/ensurepip \
	"$APPDIR$PYTHON"/idlelib "$APPDIR$PYTHON"/lib2to3 "$APPDIR$PYTHON"/test \
	"$APPDIR$PYTHON"/tkinter "$APPDIR$PYTHON"/turtledemo
# They need big libraries (WebKit, GStreamer, OpenGL) and yt-dlg does not use them
rm -f "$APPDIR$PACKAGES"/wx/_glcanvas.*.so "$APPDIR$PACKAGES"/wx/_html2.*.so \
	"$APPDIR$PACKAGES"/wx/_media.*.so
find "$APPDIR"/usr/lib -name __pycache__ -prune -exec rm -rf {} +
find "$APPDIR$PACKAGES"/youtube_dl_gui -name '*.po*' -delete

echo "Adding the libraries..."
echo "---------------------------------------------------------------"
cp "$LOADER" "$APPDIR$MULTIARCH"
# libgcc_s is loaded by glibc when a thread ends, no other file depends on it
find "$APPDIR" "$MULTIARCH"/libnotify.so.4 "$MULTIARCH"/libgcc_s.so.1 \
	/lib/i386-linux-gnu/libgcc_s.so.1 \
	\( -name '*.so' -o -name '*.so.*' -o -name python3-i686 \) 2>/dev/null |
	while read -r file; do
		# The libraries that are loaded by name are not in the output of ldd
		case $file in "$APPDIR"/*) ;; *) echo "$file" ;; esac
		ldd "$file"
	done >"$WORK"/ldd
if grep 'not found' "$WORK"/ldd; then
	echo "There are libraries that are not installed" >&2
	exit 1
fi
grep -o '/[^ ]*' "$WORK"/ldd | sort -u | xargs cp -Lt "$APPDIR$MULTIARCH"

# The libraries never load the modules (GIO, GTK, iconv...) of a Debian of 32 bits, they
# may need other versions of the libraries
[ ${#MULTIARCH} = ${#NOWHERE} ]
find "$APPDIR$MULTIARCH" -type f -exec sed -i "s|$MULTIARCH|$NOWHERE|g" {} +

echo "Adding the data..."
echo "---------------------------------------------------------------"
# The name does not have a path, so it's in the directory of the libraries
"$MULTIARCH"/gdk-pixbuf-2.0/gdk-pixbuf-query-loaders "$LOADER" |
	sed "s|$(dirname "$LOADER")/||" >"$APPDIR"/usr/share/loaders.cache
grep -q '^"libpixbufloader-svg.so"' "$APPDIR"/usr/share/loaders.cache
# The file dialog of GTK can't be opened without its schemas
cp -R /usr/share/glib-2.0/schemas "$APPDIR"/usr/share/glib-2.0/
# GdkPixbuf needs it to know the format of the images, even with the PNG files
cp /usr/share/mime/mime.cache "$APPDIR"/usr/share/mime/
cp --parents -R /usr/share/icons/Adwaita/index.theme /usr/share/icons/Adwaita/scalable \
	/usr/share/icons/Adwaita/16x16 /usr/share/icons/Adwaita/48x48 "$APPDIR"
cp --parents -R /usr/share/X11/locale /usr/share/X11/xkb "$APPDIR"
cp --parents /usr/share/doc/*/copyright "$APPDIR"
cp -RL /etc/fonts "$APPDIR"/etc/
cp -L /etc/ssl/certs/ca-certificates.crt "$APPDIR"/etc/ssl/certs/

cp "$SOURCE"/launcher.py "$APPDIR"/
cp "$SOURCE"/python3 "$APPDIR"/usr/bin/
cp "$SOURCE"/AppRun "$APPDIR"/
chmod 755 "$APPDIR"/AppRun "$APPDIR"/usr/bin/python3
cp youtube_dl_gui/data/icons/hicolor/256x256/apps/youtube-dl-gui.png "$APPDIR"/
cp "$APPDIR"/youtube-dl-gui.png "$APPDIR"/.DirIcon
{
	sed 's/^\[Desktop Entry\]$/&\nStartupWMClass=yt-dlg/' yt-dlg.desktop
	echo "X-AppImage-Version=$VERSION"
	echo "X-AppImage-Arch=i686"
} >"$APPDIR"/yt-dlg.desktop

# The AppImage is read-only. The dates of the files are not checked
"$APPDIR"/usr/bin/python3 -m compileall -q --invalidation-mode unchecked-hash \
	-s "$APPDIR" "$APPDIR$PYTHON" "$APPDIR$PACKAGES"

echo "Creating $OUTPUT..."
echo "---------------------------------------------------------------"
curl --fail --silent --show-error --location --retry 3 --output "$WORK"/runtime "$RUNTIME"
echo "$RUNTIME_SHA256  $WORK/runtime" | sha256sum --check
rm -f "$WORK"/squashfs
mksquashfs "$APPDIR" "$WORK"/squashfs -root-owned -noappend -quiet -no-progress -comp zstd \
	-Xcompression-level 19
cat "$WORK"/runtime "$WORK"/squashfs >"$OUTPUT"
chmod 755 "$OUTPUT"
rm -rf "$WORK"
ls -l "$OUTPUT"
