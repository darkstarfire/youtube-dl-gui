# yt-dlg
A cross platform front-end GUI for [yt-dlp](https://github.com/yt-dlp/yt-dlp), also compatible with [youtube-dl](https://github.com/ytdl-org/youtube-dl/), written in wxPython. [Supported sites](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md)

> **Forked from [oleksis/youtube-dl-gui](https://github.com/oleksis/youtube-dl-gui)**, which continued [MrS0m30n3/youtube-dl-gui](https://github.com/MrS0m30n3/youtube-dl-gui). This fork is maintained by [darkstarfire](https://github.com/darkstarfire) and starts at the version **2.0.0**. The last version of the original project was 1.8.6.

## Screenshots
![yt-dlg 2.0.0: paste the links, change their order, download them and switch the theme](docs/img/yt-dlg_2.0.0.gif)

| Light | Dark |
| --- | --- |
| ![Main window with the light theme](docs/img/yt-dlg_2.0.0_light.png) | ![Main window with the dark theme](docs/img/yt-dlg_2.0.0_dark.png) |

<sub>Real downloads of the [Blender open movies](https://studio.blender.org/films/).</sub>

## What is new in 2.0.0
The main window was designed again:

* **Only one line for the links.** Paste, drop or write one or several links, they are separated and added to the list without duplicates
* **One list for everything.** The preview (title, channel, duration and thumbnail), the queue and the progress are in the same row, and the preview stays there after the download
* **Actions for each video.** Download or remove only one video, even while it is being downloaded, or use `Download all` for the whole list
* **Change the order** dragging the videos, or with `Alt+Up` and `Alt+Down`
* **The previews are reused.** yt-dlp starts the download with the information of the preview, and only looks for the video again if that fails
* **Light and dark themes**, or the one of the system. There is a button to switch between them without a restart
* **Smooth with a lot of videos.** The changes of the downloads are drawn in groups, and the CLI Backend has less priority than the window

It also has new presets, categories in the preferences, FFmpeg installation and notices for the new versions. See the [ChangeLog](ChangeLog) for the complete list.

## Requirements
* [Python 3](https://www.python.org/downloads)
* [wxPython 4 Phoenix](https://wxpython.org/download.php) 4.2.0 or newer. The wheels of wxPython 4.1.x linked below only work with yt-dlg 1.8.6 or older
* [PyPubSub](https://pypi.org/project/PyPubSub)
* [FFmpeg](https://ffmpeg.org/download.html) (optional, to postprocess video files)
  * yt-dlg looks for `ffmpeg` and `ffprobe` in the location selected in Preferences -> Formats, the system `PATH` and its own data directory, in that order
  * If they are missing yt-dlg asks before downloading a static build from [yt-dlp/FFmpeg-Builds](https://github.com/yt-dlp/FFmpeg-Builds) (Windows x86/x64/arm64, Linux x64/arm64) or [Martin Riedl's build server](https://ffmpeg.martin-riedl.de) (macOS Intel/Apple Silicon)
  * It is not updated with the CLI Backend. Use `Install or update FFmpeg` in the settings menu
* A JavaScript runtime (optional, yt-dlp needs it for some formats of YouTube): [Deno](https://deno.com) 2.3, Node 22, QuickJS 2023-12-9 or Bun 1.2.11, or newer versions
  * yt-dlg looks for them in that order in the system `PATH`, and also for Deno in its own data directory
  * If they are missing yt-dlg offers to install Deno. It can also be done later with `Install or update Deno` in the settings menu or in Preferences -> Advanced
  * `--js-runtimes` and `--no-js-runtimes` in the extra arguments have priority

### Requirement for build Binaries/Executables
* [polib](https://pypi.org/project/polib)
* [PyInstaller](https://www.pyinstaller.org/)

### Optionals
* [GNU gettext](https://www.gnu.org/software/gettext/)

## Downloads
From the [latest release](https://github.com/darkstarfire/youtube-dl-gui/releases/latest) of this fork:

| System | 64 bits | 32 bits |
| --- | --- | --- |
| Windows | [yt-dlg.exe](https://github.com/darkstarfire/youtube-dl-gui/releases/latest/download/yt-dlg.exe) | [yt-dlg_x86.exe](https://github.com/darkstarfire/youtube-dl-gui/releases/latest/download/yt-dlg_x86.exe) |
| Linux | [yt-dlg](https://github.com/darkstarfire/youtube-dl-gui/releases/latest/download/yt-dlg) (glibc 2.28 or later) | [yt-dlg_x86](https://github.com/darkstarfire/youtube-dl-gui/releases/latest/download/yt-dlg_x86) (glibc 2.36 or later) |
| Linux, also old distributions and the ones without glibc | [yt-dlg-x86_64.AppImage](https://github.com/darkstarfire/youtube-dl-gui/releases/latest/download/yt-dlg-x86_64.AppImage) | [yt-dlg-i686.AppImage](https://github.com/darkstarfire/youtube-dl-gui/releases/latest/download/yt-dlg-i686.AppImage) |

The checksums are in [SHA2-256SUMS](https://github.com/darkstarfire/youtube-dl-gui/releases/latest/download/SHA2-256SUMS).

> **Note**
> There are no builds of Deno for 32 bits, nor of FFmpeg for Linux of 32 bits. Install FFmpeg and other JavaScript runtime with the package manager of the distribution

### Updates of yt-dlg
yt-dlg looks for a new release of this fork when it starts and once a day. Nothing is downloaded without asking, and it can be disabled in Preferences -> General.

| Installation | What yt-dlg does |
| --- | --- |
| Standalone executable of the releases, in a directory where you can write | Offers the update. It downloads the new executable, verifies its SHA256 and asks if you want to restart now. Otherwise it's installed when you close the window |
| AppImage | Only shows a notice, download the new file from the release |
| Package of a distribution, wheel, installer or source code | Only shows a notice, use your package manager |

The AppImage follows the guidelines of [Anylinux](https://github.com/pkgforge-dev/Anylinux-AppImages): it has all the libraries that it needs, so it does not depend on the ones of the system. Make it executable with `chmod +x yt-dlg-x86_64.AppImage` and open it. The tools of Anylinux don't exist for 32 bits, `yt-dlg-i686.AppImage` is built in the same way with the scripts of the `i686` directory. It does not have the input methods of GTK (IBus, Fcitx).

With `Restart now` yt-dlg is closed, the new version is installed and it opens by itself. The list of videos is not kept, so there is a warning if there are videos waiting or being downloaded. It's also in the settings menu, as `Restart and update`.

An executable inside of `/usr` (except `/usr/local`), `/opt` or `Program Files` belongs to a package manager. The packages can also be built with the updates disabled, see `python setup.py no_updates`.

### Versions
The versions of this fork are `version.major.minor`:

| Number | Example | When it changes |
| --- | --- | --- |
| version | **2**.0.0 | Big changes |
| major | 2.**1**.0 | Basic changes |
| minor | 2.0.**1** | Fixes |

## Installation
> **Note**
> The packages of the Microsoft Store, winget, Snap, openSUSE, Mageia and PyPI (`pip install yt-dlg`) belong to the original project, they don't have the changes of this fork

### Install From Source
> **Note**
> The latest version compatible with Python 3.6.1 is [yt-dlg v1.8.2](https://github.com/oleksis/youtube-dl-gui/releases/tag/v1.8.2)

In Windows we have the following options:
- Use the [Dev Container](.devcontainer/devcontainer.json) configuration file
- Windows [Development](https://github.com/oleksis/youtube-dl-gui/wiki/development#windows-development-environment) Environment
- Set up a [WSL development environment](https://learn.microsoft.com/en-us/windows/wsl/setup/environment)

In GNU/Linux install `make`. Ubuntu:
```bash
sudo apt install make
```

* Download & extract the source
* Change directory into *youtube-dl-gui-2.2.1*
* Create virtual environment
```bash
make clean-requirements
make venv
```
* Activate virtual environment
```bash
source venv/bin/activate
```
* Install requirements, build translations and install
```bash
make install
```

### Binaries
Create binaries using [PyInstaller](https://www.pyinstaller.org/)
* Install requirements, build translations and create binaries
```bash
make pyinstaller
```

### Run yt-dlg
* Activate virtual environment and run
```bash
source venv/bin/activate
yt-dlg
```

> **Note**
> The default CLI Backend is `yt-dlp` you can change to `youtube-dl` CLI Backend in:
>
>   Settings -> Preferences -> Advanced -> Program and select `youtube-dl`
>
> yt-dlg installs its [nightly version](https://github.com/ytdl-org/ytdl-nightly/releases), because the last stable one is from 2021

## Debian 11
Install the following packages and their dependences:

```bash
sudo apt-get update
sudo apt-get install -y apt-utils build-essential dpkg-dev \
    freeglut3 freeglut3-dev libgl1-mesa-dev libglu1-mesa-dev \
    libgstreamer-plugins-base1.0-dev libgtk-3-dev libjpeg-dev \
    libnotify-dev libsdl2-dev libsm-dev libtiff-dev \
    libwebkit2gtk-4.0-dev libxtst-dev
```

### Setting the virtual environment and activate
```bash
sudo apt-get install -y python3.9 python3.9-dev libpython3.9-dev python3.9-venv
python3.9 -m venv venv
source venv/bin/activate
python3 -m pip install --upgrade pip setuptools wheel
```

### Install wxPython , requirements and yt-dlg
> * See **[Notes](#notes)** for install wxPython on Ubuntu
>
> * For install **wxPython on Debian 11 "bullseye"** download the wheel from the release:
>
>   [wxPython-4.2.1a1-cp310-cp310-linux_x86_64.whl](https://github.com/oleksis/youtube-dl-gui/releases/download/v1.8.4/wxPython-4.2.1a1-cp310-cp310-linux_x86_64.whl)
>
> * For install **wxPython on Ubuntu 22.04.1 "jammy"** download the wheel from the release:
>
>   [wxPython-4.2.1a1-cp310-cp310-linux_x86_64-jammy.whl](https://github.com/oleksis/youtube-dl-gui/releases/download/v1.8.4/wxPython-4.2.1a1-cp310-cp310-linux_x86_64-jammy.whl)
>
> * For install **wxPython on Ubuntu 21.04 "hirsute"** download the wheel from the release:
>
>   [wxPython-4.1.1-cp39-cp39-linux_x86_64.whl](https://github.com/oleksis/youtube-dl-gui/releases/download/v1.8.3/wxPython-4.1.1-cp39-cp39-linux_x86_64.whl)
>
> * For install **wxPython on Ubuntu 20.04.5 "focal"** download the wheel from the release:
>
>   [wxPython-4.2.0-cp310-cp310-linux_x86_64.whl](https://github.com/oleksis/youtube-dl-gui/releases/download/v1.8.4/wxPython-4.2.0-cp310-cp310-linux_x86_64.whl)
>
> * For install **wxPython ManyLinux 2.28** download the wheel from the release:
>
>   [wxPython-4.2.1a1-cp310-cp310-manylinux_2_28_x86_64.whl](https://github.com/oleksis/youtube-dl-gui/releases/download/v1.8.3/wxPython-4.2.1a1-cp310-cp310-manylinux_2_28_x86_64.whl)

```bash
python3 -m pip install wxPython-4.2.1a1-cp310-cp310-linux_x86_64.whl
python3 -m pip install -r requirements/requirements.in polib
python3 setup.py build_trans
python3 -m pip install --no-deps .
yt-dlg
```

### Comprobar wxPython 4
```bash
python3 -c "import wx ; print(wx.__version__)"
```

### List and configure Locales
```bash
locale -a
sudo dpkg-reconfigure locales
```

## openSUSE Tumbleweed
Install the original project using `zypper`

### Open Build Service
```bash
sudo zypper ar -cfp 90 https://download.opensuse.org/repositories/home:oleksis/openSUSE_Tumbleweed/home:oleksis.repo
sudo zypper install python38-yt-dlg
yt-dlg
```

### With Python 3.8
The following steps can be executed if you use the Python version of the system (3.8, 3.9, 3.10)

```bash
sudo zypper dup  # Distribition Upgrade
sudo zypper -n update  # Non Interactive
sudo zypper -n install yum-utils
```

### Add openSUSE Factory repository for wxPython 4
```bash
sudo zypper addrepo -f http://download.opensuse.org/tumbleweed/repo/oss/ openSUSE-Factory
```

### Install wxPython 4 global (system level)

> * For install **wxPython on openSUSE Tumbleweed** download the wheel from the release:
>
>   [wxPython-4.1.2a1-cp38-cp38-linux_x86_64.whl](https://github.com/oleksis/youtube-dl-gui/releases/download/v1.8.3/wxPython-4.1.2a1-cp38-cp38-linux_x86_64.whl)

Need at least one font installed

```bash
sudo zypper -n install python38-wxPython google-opensans-fonts
```

### Install other dev packages/tools for Python 3.8
```bash
sudo zypper -n install python38-pip python38-setuptools python38-devel python38-tools python38-virtualenv python38-requests
```

### Install the original `yt-dlg` global from PyPI
```bash
pip3 install yt-dlg
```

### Add `yt-dlg` executable to the PATH and run
```bash
PATH=$HOME/.local/bin:$PATH
yt-dlg
```

<details>
<summary>openSUSE 15.3</summary>
We need build **wxPython 4.1.1** for **Python 3.6**

> * For install **wxPython on openSUSE 15.3** download the wheel from the release:
>
>   [wxPython-4.1.1-cp36-cp36m-linux_x86_64.whl](https://github.com/oleksis/youtube-dl-gui/releases/download/v1.8.1/wxPython-4.1.1-cp36-cp36m-linux_x86_64.whl)

### Dev Tools
```bash
sudo zypper -n install -t pattern devel_basis
sudo zypper -n install gcc-c++
sudo zypper -n install git wget
```

### Requirement for install Python from source (Build dependencies)
```bash
sudo zypper -n install \
    readline-devel sqlite3-devel libbz2-devel \
    zlib-devel libopenssl-devel libffi-devel \
    ncurses-devel tk-devel libgdbm4 \
    ca-certificates gcc
```

### Install wxPython 4 Dependencies
```bash
sudo zypper -n install \
    gtk3-devel gtk3-tools webkit2gtk3-devel \
    libjbig2 libjbig-devel libjpeg8 libjpeg8-devel \
    libpng16-16 libpng16-devel libtiff-devel \
    libSDL2-2_0-0 libSDL2-devel libSM6 libSM-devel\
    gstreamer gstreamer-devel gstreamer-plugins-base-devel \
    freeglut-devel libnotify4 libnotify-devel \
    libSM6 libSM-devel liblzma5 libXtst6 libXv1 \
    gdk-pixbuf-loader-rsvg gdk-pixbuf-query-loaders \
```

### Install Pyenv
```bash
curl -L https://github.com/pyenv/pyenv-installer/raw/master/bin/pyenv-installer | bash
echo 'export PYENV_ROOT="$HOME/.pyenv"' >> $HOME/.bashrc
echo 'export PATH="$HOME/.pyenv/bin:$PATH"' >> $HOME/.bashrc
echo 'eval "$(pyenv init -)"' >> $HOME/.bashrc
echo 'eval "$(pyenv virtualenv-init -)"' >> $HOME/.bashrc
source $HOME/.bashrc
```

### Custom Python build with `--enable-shared`
```bash
PYTHON_CONFIGURE_OPTS="--enable-shared" \
    pyenv install 3.6.13

pyenv shell 3.6.13
```

### Add python-config to the PATH
```bash
PATH=$(pyenv root)/versions/${PYENV_VERSION}/bin:$PATH
```

### Install requirements and run `yt-dlg`
```bash
python -m pip install --upgrade pip six setuptools wheel
python -m pip install -r requirements/requirements.in
pip install yt-dlg
yt-dlg
```

### List locales
```bash
locale  -av
```

### Windows Subsystem for Linux
Some issues is possible. Can read more in: [Troubleshooting GUI Linux apps on openSUSE on WSLg](https://boxofcables.dev/why-do-apps-look-weird-on-wslg-on-opensuse/)

```bash
sudo zypper -n install --no-recommends -t pattern gnome
sudo /usr/bin/gdk-pixbuf-query-loaders-64 --update-cache
```
</details>

<details>
<summary>Mageia 8</summary>
Exists a third-party repository for Mageia 8 that have a rpm package for the original youtube-dl-gui.
The repository comes from [BlogDrake](https://blogdrake.net/) The Official Community for Spanish Talking Users

### Instructions
First you have to configure the Official Mageia repositories then

For i586 - 32bit systems
```
su -
urpmi.addmedia --wget --distrib https://ftp.blogdrake.net/mageia/mageia8/i586
urpmi yt-dlg
exit
```
For x86_64 - 64bit systems
```
su -
urpmi.addmedia --wget --distrib https://ftp.blogdrake.net/mageia/mageia8/x86_64
urpmi yt-dlg
exit
```

### Source and RPM on Mageia 8
* [SRC](https://ftp.blogdrake.net/mageia/mageia8/free/SRPMS/yt-dlg-1.8.5-1bdk_mga8.src.rpm)
* [RPM](https://ftp.blogdrake.net/mageia/mageia8/free/noarch/yt-dlg-1.8.5-1bdk_mga8.noarch.rpm)
</details>

## macOS Monterey
* Install Pyenv using [Homebrew](https://github.com/pyenv/pyenv#homebrew-in-macos)
* Suggested [build environment](https://github.com/pyenv/pyenv/wiki#suggested-build-environment)


### Custom Python build with `--enable-framework`
* [How to use wxPython with virtualenv on Mac OSX](https://wiki.wxpython.org/wxPythonVirtualenvOnMac)

```bash
PYTHON_CONFIGURE_OPTS="--enable-framework" pyenv install 3.10.6
pyenv shell 3.10.6
python -m pip install -r requirements/requirements.in
pip install yt-dlg
yt-dlg
```

## Notes
An alternative to install wxPython 4 **Phoenix** from the Extras section

For Ubuntu 20.04

```bash
wget https://extras.wxpython.org/wxPython4/extras/linux/gtk3/ubuntu-20.04/wxPython-4.1.1-cp38-cp38-linux_x86_64.whl
pip3 install wxPython-4.1.1-cp38-cp38-linux_x86_64.whl
```

* [wxPython 4 builds on various linux distros with Vagrant](https://github.com/wxWidgets/Phoenix/blob/wxPy-4.0.x/vagrant/debian-9/bootstrap.sh)

* [Building wxPython for Linux via Pip](https://wxpython.org/blog/2017-08-17-builds-for-linux-with-pip/index.html)

* [wxPython Phoenix Snapshot Builds](https://github.com/wxWidgets/Phoenix/blob/af85b5811b53ffe09153d357a3f515e90e4afdfa/packaging/README-snapshots.txt#L71)

* [Building wxPython4 with Docker](https://github.com/wxWidgets/Phoenix/blob/master/docker/build/debian-10/Dockerfile#L25)

* [Compile wxPython 4.1.2a1 using Microsoft C++ Build Tools 2019](https://gist.github.com/oleksis/8637f096b97e18e00786e46465e97b34)

* [Compile wxPython 4.1.1 using Ubuntu on Windows Community Preview](https://gist.github.com/oleksis/2d84b9eefe1fef038619439168f3768e)

* [Compile wxPython 4.1.2a1 on openSUSE Tumbleweed](https://gist.github.com/oleksis/0746bff4db6e2fc58c3bddf3f2672887)

* [wxPython Windows artifacts for Python 3.7 to 3.11](https://dev.azure.com/oleksis/wxPython/_build/results?buildId=132&view=artifacts&pathAsName=false&type=publishedArtifacts)

## Contributing
* **Add support for new language:** See [Localization Howto](https://yt-dlg.github.io/yt-dlg/Localization-Howto.html)
* **Report a bug:** See [issues](https://github.com/darkstarfire/youtube-dl-gui/issues)

### Support the original project
<a href="https://www.buymeacoffee.com/oleksis" target="_blank"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-blue.png" alt="Buy Me A Coffee" style="height: 60px !important;width: 217px !important;" ></a>

You can send bitcoins to Oleksis Fraga, the maintainer of the original project, to the following address:
<a href="https://blockchain.info/address/bc1qnlea6zlfca9fpk62pzedrh6z20w0pxn2ujslztw8t84spprlr4cqdeg8u5" target="_blank">bc1qnlea6zlfca9fpk62pzedrh6z20w0pxn2ujslztw8t84spprlr4cqdeg8u5</a>

![Bitcoin Address](https://github.com/oleksis/youtube-dl-gui/raw/master/docs/img/qr-bitcoin.png)

## Authors
* Sotiris Papadopoulos ([MrS0m30n3](https://github.com/MrS0m30n3)), author
* Oleksis Fraga ([oleksis](https://github.com/oleksis)), maintainer of the original project until 1.8.6
* [darkstarfire](https://github.com/darkstarfire), maintainer of this fork

See the [AUTHORS](AUTHORS) file for the complete list

## License
The [Public Domain License](LICENSE)

## Frequently Asked Questions
See [FAQs](https://yt-dlg.github.io/yt-dlg/Faq.html)

## Thanks
Thanks to everyone who contributed to this project and to [@philipzae](https://github.com/philipzae) for designing the new UI layout.
