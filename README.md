English | [日本語](README.ja.md)

# TrapNote

TrapNote is an app for organising camera-trap videos and still images and identifying the species in them, entirely on your own PC.

The AI (MegaDetector and SpeciesNet) suggests a species for each video, a person checks the suggestion, and the checked results can be used to retrain the AI for your own study site. Results are exported as CSV.

![TrapNote screen layout](docs/images/screen-layout.svg)

## Features

- **Built for video**: plays the MJPEG AVI files common in camera traps without waiting for conversion. Still images work too.
- **Runs on your own PC**: videos are never uploaded to the cloud, and the original files are left untouched.
- **No programming**: everything is done in a browser window. The interface can be switched between English and Japanese.
- **Adapts the AI to your study site**: retrain from your verified judgements and compare the accuracy before and after training.
- **Reuses your existing records**: import existing CSV files and Timelapse2 records.
- **Exports in standard formats**: besides CSV, export as Camtrap DP (the standard format for publishing and sharing camera-trap data) or in YOLO format (training data for object detection: images of video frames with their labels).
- **Measurements for density estimation**: draw the effective area in front of each camera and time how long animals stay inside it with the Enter key, as needed for the REST model. The times and the number of entries are written to the CSV.
- **Reproducible**: writes Python scripts that re-run the automated steps (detection, species classification and retraining) with the recorded settings, without the interface.

## Requirements

| Item | Details |
|---|---|
| OS | Windows (installer available). macOS on Apple silicon (a package with an install script). Linux: install from the source code. Intel Macs are not supported |
| Browser | Edge or Chrome |
| Disk | About 10 GB (Python environment and AI models) |
| Network | Only during installation and the first time the AI is used |
| GPU | Not required. An NVIDIA GPU (driver 570 or later) makes Auto ID and training faster |

## Installation

Most users install TrapNote with the **installer** (Windows) or the **install package** (macOS). Both are downloaded from the [Releases page](https://github.com/YoshihiroNakashima/trapnote/releases/latest) and create the Python environment by themselves, so conda does not have to be installed beforehand.

If you have the source code instead (a clone of this repository, or a copy downloaded as a ZIP file), follow "From the source code" below. That is also the way to install on Linux, and the only way with an anonymised copy of this repository (for example, one prepared for peer review): the Releases page cannot be opened from such a copy, so the installer and the install package are not available there. The program is the same in every case; only the way of installing it differs.

### Windows

1. Download `TrapNote-Setup-….exe` from the [Releases page](https://github.com/YoshihiroNakashima/trapnote/releases/latest) and run it.
   If Windows shows "Windows protected your PC", click "More info" and then "Run anyway".
2. Check the install folder (default `C:\TrapNote`) and click "Install". Installation takes 10–30 minutes.
3. Start TrapNote from the "TrapNote" icon on the desktop.

### macOS (Apple silicon)

1. Download `TrapNote-…-macOS-apple-silicon.zip` from the [Releases page](https://github.com/YoshihiroNakashima/trapnote/releases/latest) and unzip it.
   Put the `TrapNote` folder somewhere whose path has no spaces (for example, directly in your home folder).
2. Double-click `install-mac.command` in the folder. A Terminal window opens and creates the Python environment (about 10 minutes; an internet connection is needed).
   conda does not have to be installed: the script puts its own copy (Miniforge) inside the `TrapNote` folder.
   If macOS refuses to open the file because it cannot verify the developer, allow it under System Settings → Privacy & Security ("Open Anyway"), or open Terminal, type `sh ` (with a space after it), drag `install-mac.command` into the window and press Return.
3. Start TrapNote by double-clicking `TrapNote.command` on the desktop.

### From the source code (Windows, macOS and Linux)

1. Install conda if you do not have it ([Miniforge](https://github.com/conda-forge/miniforge) is enough).
2. Get the source code. Either clone the repository:

   ```
   git clone https://github.com/YoshihiroNakashima/trapnote.git
   ```

   or download it as a ZIP file and unzip it.
3. Open a terminal in the folder that contains `app.py`. On Windows, open "Miniforge Prompt" (or "Anaconda Prompt") from the Start menu and type `cd /d ` followed by the path of that folder.
4. Run these four commands. The first three create the Python environment (5 to 20 minutes; an internet connection is needed), and the last one starts TrapNote:

   ```
   conda env create -f env/trapnote-env.yml
   conda activate trapnote
   pip install --no-deps megadetector==10.0.28
   python app.py
   ```

TrapNote opens in a browser window. Leave the terminal open while TrapNote is running; it shows a log. From the second time on, open a terminal in the same folder and run `conda activate trapnote` and then `python app.py`.

- **Windows PC with an NVIDIA GPU**: the commands above install the CPU build of PyTorch. To use the GPU, quit TrapNote if it is running, and run the following once after `conda activate trapnote` (the installer does this by itself):

  ```
  pip install --upgrade --force-reinstall --no-deps --index-url https://download.pytorch.org/whl/cu128 torch torchvision
  ```

- These steps do not use the `.bat` and `.command` files in the folder. The `.bat` files, which have Japanese names, are helper scripts for Japanese-language Windows. They are saved in the character encoding of Japanese Windows (Shift_JIS), so their messages can look garbled in a web browser.

Updating to a new version, uninstalling and fixing installation problems are covered in [chapter 2 of the user manual](docs/manual.md#2-installing-and-starting).

## Getting started

The first time, TrapNote opens in the display language of the computer: in Japanese on a Japanese-language system, and in English on any other. To change the language, click the button at the top right (it reads "EN" on the Japanese screen and "日本語" on the English screen). If a window is open on the screen, the first click only closes it, so click the button once more. The choice is kept for the next start.

1. Click "Open project" and choose your video folder (the parent folder that contains one folder per station).
2. In the "Choose the station folder" window, select the folders that correspond to your camera stations.
3. Click "Register species" and register the species that can occur at your study site (a project created with the English screen starts with an empty list; you can pick species from the list the AI knows for your country).
4. Click "Auto ID", then "Start". The AI suggests a species for each video, choosing among the species you registered.
5. Watch each video. If the suggestion is right, press Enter to confirm it. If it is wrong, choose the correct species first, then press Enter.
6. Save the results as CSV with "Export data".

Once you have verified enough videos, "Retrain" adapts the AI to your study site. See the **[user manual](docs/manual.md)** for the full procedure.

## Documentation

| Document | Contents |
|---|---|
| [User manual](docs/manual.md) ([Japanese](docs/manual.ja.md)) | How to use the app: installation, verification, retraining, export, keyboard shortcuts and troubleshooting |
| [Technical notes](docs/technical-notes.md) (in Japanese) | Thresholds of the judgement rules, procedures of the research edition, storage format, program structure and testing |
| [確認事項.md](確認事項.md) (in Japanese) | Change log |
| [worked_example/](worked_example/README.md) | Material of the worked example in the paper: analysis code, lists of the evaluation videos with the output of each model, and the reproducibility scripts |

## Citation

A paper is in preparation. Until it is published, please cite the URL of this repository and the version you used (for example, v0.5.0).

## License

MIT License ([LICENSE](LICENSE)). The MegaDetector (MIT) and SpeciesNet (Apache 2.0) models are downloaded from their distributors the first time they are used and are not included in this repository.
