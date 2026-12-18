# !!!!The exe file must be built from the bat file so all files are there!!!

 The bat file checks if you have all thats needed and then it builds the exe, if not it prompts to install whats missing just a y/n answer and it does the rest.

 Adding from url at the moment best compatible with https://www.myinstants.com/ samples.

# Soundboard

A small Windows soundboard that plays your audio clips **mixed with your microphone** into a virtual audio cable, so people in your game, voice chat or stream hear both your voice and your sounds. You hear the clips in your own headphones at a separate volume.

It comes with an installer that sets up everything it needs (Python, the audio libraries and the VB-CABLE virtual audio driver), asking before it installs anything.

## Features

- Square buttons for every sample, in a scrollable grid
- Supports WAV, MP3, OGG and FLAC files
- Your microphone is passed through and mixed with the sounds, with at most 60 ms of added delay
- Separate volume sliders for your mic, what others hear, and what you hear (0–150%)
- Per-sample volume (0–200%)
- Global hotkeys that work while a game has focus, with optional Ctrl, Shift and Alt
- Give each button its own colour, text colour, font and text size
- Rename, re-volume and remove samples from a right-click menu
- **Stop all** button to cut every playing sound
- Settings and samples are saved automatically

## Requirements

- 64-bit Windows on an Intel or AMD processor (ARM is not supported)
- Python 3.11 to 3.14, 64-bit, with tkinter (the installer can install Python 3.12 for you)
- [VB-CABLE](https://vb-audio.com/Cable/) (the installer can install it for you)

## Install

1. Run `SoundboardSetup.exe`.
2. Read the list of included software and choose a folder. The default is `%LOCALAPPDATA%\Soundboard`; protected folders such as Program Files will not work.
3. If Python is not found, setup offers to install the included Python 3.12.
4. If VB-CABLE is not found, setup offers to install it. In the window that opens, click **Install Driver**. This is the only step that asks for administrator rights, and Windows may ask to restart afterwards.
5. Start Soundboard from the desktop or Start menu shortcut.

Setup needs no internet connection: the libraries are bundled inside it.

## How to use it

### First-time setup

At the top of the window, pick your three devices:

| Setting | Choose |
| --- | --- |
| **Your microphone** | The microphone you normally talk into |
| **Send to (CABLE Input)** | `CABLE Input (VB-Audio Virtual Cable)` |
| **Your headphones** | The headphones or speakers you listen on |

Then, in your game, voice chat or streaming app, set the **microphone / input device** to `CABLE Output (VB-Audio Virtual Cable)`. That app now receives your voice and your sounds together.

Any device can be set to `(none)`. If nothing is chosen for **Send to**, the app reminds you that others cannot hear you.

### Adding and playing sounds

- Click **+ Add samples** and choose one or more audio files. Each file is copied into the app's `samples` folder, so the originals can be moved or deleted.
- Click **+ Add from link** and paste a direct link to a WAV, MP3, OGG or FLAC file (up to 50 MB). The app downloads it into the `samples` folder, so it keeps working offline. Links to web pages, such as YouTube, do not work.
- Click a button to play it. Sounds overlap if you press several.
- Click **Stop all** to silence everything.

### Right-click a sample to

- **Customise...** it: change its name, button colour, text colour, font, text size, hotkey and sound link in one window, with a live preview. Paste a link under **Sound link** and press **Load** (or just **Save**) to swap that button's sound for the one at the link. **Default** puts a colour back to the rainbow one.
- **Rename** it
- **Set hotkey**: press the key or combination you want (Esc cancels). A combination already used by another sample moves to the new one.
- **Clear hotkey**
- **Volume...**: set this sample's own volume
- **Remove**: deletes the app's copy of the file, never your original

### Volume sliders

- **Mic volume**: how loud your voice is for others
- **Sounds (others hear)**: how loud the samples are for others
- **Sounds (you hear)**: how loud the samples are in your headphones

## Run from source

```sh
pip install numpy sounddevice soundfile pynput
python soundboard.py
```

Hotkeys are disabled if `pynput` is not installed; everything else still works. You still need VB-CABLE installed for others to hear your sounds.

## Build the installer

On Windows, double-click `build.bat` (it runs `build.ps1`). The script:

1. Downloads the official Python 3.12.10 installer and checks its signature
2. Downloads the VB-CABLE driver pack
3. Installs [NSIS](https://nsis.sourceforge.io) with `winget` if it is missing
4. Builds `SoundboardSetup.exe` from `installer.nsi`

The build needs the `wheels` folder next to the scripts. It holds the 64-bit Windows packages that setup installs offline, so the installer never downloads anything from the internet for them:

| Package | Version | Python versions |
| --- | --- | --- |
| NumPy | 2.4.6 (Python 3.11), 2.5.5 (Python 3.12 to 3.14) | one file per version |
| cffi | 2.1.1 | one file per version |
| sounddevice | 0.5.6 | all |
| soundfile | 0.14.0 | all |
| pynput | 1.8.2 | all |
| pycparser, six, typing_extensions | 3.12, 1.17.0, 4.16.0 | all |

If the build stops with "Files are missing", the `wheels` folder is absent or incomplete: it must contain a NumPy file for each of Python 3.11, 3.12, 3.13 and 3.14.

## Files

| File | Purpose |
| --- | --- |
| `soundboard.py` | The app |
| `installer.nsi` | Installer script (NSIS) |
| `build.ps1`, `build.bat` | Download the dependencies and build the installer |
| `logo.gif` | Animated logo shown at the top of the app |
| `logo.ico` | Icon for the window, the shortcuts and the installer |
| `wheels/` | Python packages bundled into the installer |
| `check_cable.py` | Used by setup to detect whether VB-CABLE is installed |
| `notice.txt` | The included-software notice shown during setup |

After installing, the app keeps `config.json` (devices, volumes, samples, hotkeys) and a `samples` folder next to `soundboard.py`.

## Uninstall

Use **Apps** in Windows Settings, or run `uninstall.exe` in the install folder. You are asked whether to also delete your samples and settings. Python and VB-CABLE are left in place; remove them separately if you no longer need them.

## Troubleshooting

- **Others cannot hear the sounds**: check that **Send to** is `CABLE Input` and that the other app's microphone is `CABLE Output`. If VB-CABLE was skipped during setup, run setup again.
- **"Audio device problem" message**: another device was unplugged or is in use. Pick a different device from the lists at the top.
- **Python could not be set up**: if Python 3.12 is already installed without tkinter, open Windows Settings > Apps, choose Python 3.12 > Modify, add "tcl/tk and IDLE", then run setup again.
- **Could not install the libraries**: close Soundboard if it is running, then run setup again.

## Credits

- [Python](https://www.python.org) by the Python Software Foundation (PSF License)
- [VB-CABLE](https://www.vb-cable.com) by VB-Audio Software. VB-CABLE is donationware: if you find it useful, please donate or buy a license on the VB-Audio website.
- NumPy, sounddevice, soundfile, pynput and their dependencies, each under its own license
