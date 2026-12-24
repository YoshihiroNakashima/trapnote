English | [日本語](manual.ja.md)

# TrapNote User Manual

This manual describes how to use the public edition of TrapNote v0.5.1 (the edition started from the normal desktop icon).
If you are new to TrapNote, read chapters 1–4 in order; they take you from opening your videos to exporting a CSV. Read chapter 5 onward when you need it.

## Contents

1. [What TrapNote does](#1-what-trapnote-does)
2. [Installing and starting](#2-installing-and-starting)
3. [The screen](#3-the-screen)
4. [Getting started](#4-getting-started)
5. [Verifying faster](#5-verifying-faster)
6. [Recording more information](#6-recording-more-information)
7. [Adapting the AI to your study site](#7-adapting-the-ai-to-your-study-site)
8. [Importing existing records](#8-importing-existing-records)
9. [Exporting in other formats](#9-exporting-in-other-formats)
10. [Sharing the work among people and PCs](#10-sharing-the-work-among-people-and-pcs)
11. [Merging several survey rounds](#11-merging-several-survey-rounds)
12. [Managing videos](#12-managing-videos)
13. [Where the data is kept and how to move it](#13-where-the-data-is-kept-and-how-to-move-it)
14. [Keyboard shortcuts](#14-keyboard-shortcuts)
15. [The three editions](#15-the-three-editions)
16. [Troubleshooting](#16-troubleshooting)
17. [Glossary](#17-glossary)

---

## 1. What TrapNote does

TrapNote reads camera-trap videos and still images, records the species of the animals in them, and exports the records as CSV. The work goes in this order:

1. **Open**: choose a video folder, and its videos appear in a list.
2. **Auto ID**: the AI finds animals, people and vehicles (MegaDetector) and suggests a species for each animal (SpeciesNet).
3. **Verify**: a person watches each video, confirms the suggestion if it is right and corrects it if it is wrong.
4. **Export**: the results are written to a CSV file. They can also be exported as Camtrap DP (the standard format for publishing and sharing data) or in YOLO format (training data for object detection).
5. **Retrain** (optional): the verified results are used to retrain the AI, which then judges the remaining videos and those of later surveys.

You can also record everything by eye without using the AI. For the REST model you can draw the effective area and measure staying time by hand ([6.5](#65-drawing-the-effective-area-and-measuring-staying-time-for-the-rest-model)).

Good to know:

- Videos are never sent anywhere. All processing happens on your own PC.
- The results are kept together in a `TrapNote` folder created inside the video folder you open.
- The original videos are never modified. The only exception is deleting videos, which you run yourself ([12.2](#122-deleting)).

---

## 2. Installing and starting

### 2.1 Requirements

| Item | Details |
|---|---|
| OS | Windows (installer available). macOS on Apple silicon (a package with an install script). Linux: install from the source code ([2.6](#26-installing-from-the-source-code-windows-macos-and-linux)). Intel Macs are not supported, because current versions of PyTorch are not distributed for them |
| Browser | Edge or Chrome |
| Disk | About 10 GB (Python environment and AI models) |
| Network | Only during installation and the first time the AI is used |
| GPU | Not required. An NVIDIA GPU (driver 570 or later) makes Auto ID and training faster |

### 2.2 Installing on Windows

Most Windows users install TrapNote with the installer, as described here. If you have the source code instead of the installer (a clone of the repository, or a copy downloaded as a ZIP file), see [2.6](#26-installing-from-the-source-code-windows-macos-and-linux).

1. Run `TrapNote-Setup-….exe` (from the [Releases page](https://github.com/YoshihiroNakashima/trapnote/releases/latest), or the file you were given).
   If Windows shows "Windows protected your PC", click "More info" and then "Run anyway".
2. Check the install folder and click "Install".
   - The default is `C:\TrapNote`. Use only ASCII letters and digits in the folder name.
   - Installation takes 10–30 minutes. Stay connected to the internet during that time.
   - An existing Anaconda or other Python installation on the PC is not affected (TrapNote creates its own Python environment inside the install folder).
3. When installation finishes, a "TrapNote" icon appears on the desktop.

The first time you use "Auto ID" or "Detect only", TrapNote downloads the AI models (about 0.5 GB in total; about 0.8 GB on a computer with an NVIDIA GPU, which uses a larger detection model). This also needs an internet connection.

### 2.3 Installing on macOS and Linux

On macOS, an Apple silicon Mac (M1 or later) is required.

**macOS, with the package**

1. Download `TrapNote-…-macOS-apple-silicon.zip` from the [Releases page](https://github.com/YoshihiroNakashima/trapnote/releases/latest) and unzip it. Put the `TrapNote` folder somewhere whose path has no spaces and only ASCII letters and digits (for example, directly in your home folder).
2. Double-click `install-mac.command` in the folder. A Terminal window opens and creates the Python environment (about 10 minutes). Stay connected to the internet during that time.
   - conda does not have to be installed. If the Mac has no conda environment named `trapnote` yet, the script puts its own copy of conda (Miniforge) inside the `TrapNote` folder. Your shell configuration files are not changed.
   - What it did is recorded in `install.log` in the folder. If it stops (for example, because the network was cut), run it again.
   - If macOS refuses to open the file because it cannot verify the developer, allow it under System Settings → Privacy & Security ("Open Anyway"), or open Terminal (in Applications → Utilities), type `sh ` (with a space after it), drag `install-mac.command` into the window and press Return.
3. When it finishes, `TrapNote.command` is on the desktop. Double-click it to start TrapNote.

**Linux, or macOS from the command line**

Install TrapNote from the source code, as described in [2.6](#26-installing-from-the-source-code-windows-macos-and-linux).

### 2.4 Starting and quitting

- **Start**: on Windows, double-click the "TrapNote" icon on the desktop. The screen opens in its own window. On macOS, double-click `TrapNote.command` on the desktop (or `start-mac.command` in the `TrapNote` folder); a Terminal window stays open while TrapNote is running. If TrapNote was installed from the source code, start it from a terminal ([2.6](#26-installing-from-the-source-code-windows-macos-and-linux)).
- **Quit**: click "Quit" at the top right of the screen. Closing the window alone leaves the program running in the background (clicking the icon again reopens the screen).
- **Language**: the first time, TrapNote opens in the display language of the computer: in Japanese on a Japanese-language system, and in English on any other. To change the language, click the button at the top right (it reads "EN" on the Japanese screen and "日本語" on the English screen), or use "Language" in "Settings". If a window is open on the screen, the first click only closes it, so click the button once more. The choice is kept for the next start.

### 2.5 Updating and uninstalling

- **Update**: run the new `TrapNote-Setup-….exe` and choose the same folder. Only the program is replaced; your settings, models and existing judgements are kept.
- **Uninstall**: delete the desktop icon and the install folder (`C:\TrapNote`). The `TrapNote` folders inside your video folders (the judgement results) remain unless you delete them yourself.
- **On macOS, with the package**: to update, unzip the new package and copy the *contents* of its `TrapNote` folder into your existing `TrapNote` folder, replacing the files there. **Do not replace the `TrapNote` folder itself**: that would delete your settings and models (`data`) and the Python environment (`miniforge3`). To uninstall, delete the `TrapNote` folder and `TrapNote.command` on the desktop.
- **If TrapNote was installed from the source code**: to update, run `git pull` in its folder. If the source code came as a ZIP file, download the new ZIP file and copy its contents over the old files instead; your settings and models (the `data` folder) are kept. To uninstall, delete the folder and remove the Python environment with `conda env remove -n trapnote`.
- **If installation fails**: see [chapter 16](#16-troubleshooting).

### 2.6 Installing from the source code (Windows, macOS and Linux)

Follow these steps if you have the source code instead of the installer or the macOS package: a clone of the repository, or a copy downloaded as a ZIP file. They are the way to install on Linux and an alternative on Windows and macOS. They are also the only way with an anonymised copy of the repository (for example, one prepared for peer review), because the Releases page cannot be opened from such a copy. The program is the same as the one the installer and the package install.

1. Install conda if you do not have it ([Miniforge](https://github.com/conda-forge/miniforge) is enough).
2. Get the source code. Either clone the repository:

   ```
   git clone https://github.com/YoshihiroNakashima/trapnote.git
   ```

   or download it as a ZIP file and unzip it.
3. Open a terminal in the folder that contains `app.py`. On Windows, open "Miniforge Prompt" (or "Anaconda Prompt") from the Start menu and type `cd /d ` followed by the path of that folder.
4. Run these four commands. The first three create a Python environment named `trapnote` (5 to 20 minutes; stay connected to the internet), and the last one starts TrapNote:

   ```
   conda env create -f env/trapnote-env.yml
   conda activate trapnote
   pip install --no-deps megadetector==10.0.28
   python app.py
   ```

From the second time on, open a terminal in the same folder and run `conda activate trapnote` and then `python app.py`. Leave the terminal open while TrapNote is running; it shows a log.

- **Windows PC with an NVIDIA GPU**: the commands above install the CPU build of PyTorch. To use the GPU, quit TrapNote if it is running, and run the following once after `conda activate trapnote` (the installer does this by itself):

  ```
  pip install --upgrade --force-reinstall --no-deps --index-url https://download.pytorch.org/whl/cu128 torch torchvision
  ```

- On Windows, and on macOS if Chrome or Edge is installed, the screen opens in its own window; otherwise, and on Linux, it opens in the default browser.
- If no window for choosing a folder appears (for example, on a computer without a desktop), paste the path of the folder into the box next to "Open project" (under "More ▾" when the window is not wide enough) and press Enter.
- To start another edition ([chapter 15](#15-the-three-editions)), add `--edition lite` or `--edition research` to `python app.py`.
- The "Auto ID" window shows whether a GPU will be used: "CUDA ✓" for an NVIDIA GPU, "Apple MPS ✓" for the GPU of an Apple silicon Mac, and "CUDA ✗" when TrapNote will run on the CPU.
- These steps do not use the `.bat` and `.command` files in the folder. The `.bat` files, which have Japanese names, are helper scripts for Japanese-language Windows. They are saved in the character encoding of Japanese Windows (Shift_JIS), so their messages can look garbled in a web browser. The `.command` files belong to the macOS package.

---

## 3. The screen

![TrapNote screen layout](images/screen-layout.svg)

| No. | Name | What it does |
|---|---|---|
| 1 | Toolbar | Buttons that start tasks. From the left: Open project, Rescan, Read Timelapse, Read CSV, Register species, Detect only, Auto ID, Agreement, Retrain, Staying time, Export data, Collect judgements. Buttons that do not fit in the width of the window are under "More ▾" (the figure shows a narrow window) |
| 2 | Background jobs, Settings, Quit | "Background jobs" shows the progress of scanning, Auto ID and other tasks. Click it to see details or to stop a job |
| 3 | Folder tree | Click a folder to list only the videos in it. The numbers are "verified / total" |
| 4 | Filters and sorting | Narrow down the list by station, status, species, detection result and more. Click the strip "Filters and sorting" just above to fold the boxes |
| 5 | List | One row per video. Click a row to play the video. The tag at the top right shows its status |
| 6 | Player | Shows the video (or still image). When "Boxes" is ticked, boxes are drawn where the AI found something |
| 7 | Playback controls | Previous and next video, frame stepping, playback speed, brightening dark videos and more. In a low window, the controls that do not fit in one row are under the gear (⚙) at the right end |
| 8 | AI judgement | The species suggested by the AI and its confidence (the blue box) |
| 9 | Human judgement | Species checkboxes, fixed items such as Empty, fields such as group size, the note, and "Confirm and next". What you enter here is the record. The row with "Confirm and next" stays in view at the bottom even when the panel is longer than the window |

You can drag the borders between the panes (double-click a border to reset it).

**On a small screen.** The screen adapts to the size of the window. The toolbar is always one row, and the left and right panes become narrower with the window. In a low window (a laptop, or Windows display scaling of 125–150%; less than 700 px of visible height), the playback controls are also one row and the filter boxes start folded. Click the strip to open them; your choice is kept. If it is still tight, use the full-screen mode of the browser (F11 on Windows, Control + Command + F on a Mac) or zoom out (Ctrl and −; Command and − on a Mac; Ctrl and 0 to return).

Tags in the list:

| Tag | Meaning |
|---|---|
| Unprocessed | No judgement yet |
| AI | The AI has judged the video, but no person has verified it yet |
| Imported | A judgement imported from a CSV file or Timelapse, not verified yet |
| Verified | A person has confirmed the judgement |

---

## 4. Getting started

### 4.1 Preparing the video folder

If you keep one folder per station (a place where a camera was set), the folders can be used directly for filtering by station and for the station column of the CSV.

```
Site_2026/          ← open this folder
  St01/             ← one folder per station
    IMG_0001.AVI
    IMG_0002.AVI
  St02/
  St03/
```

If you surveyed the same stations several times and each station folder is divided into one folder per survey round, open the folder that holds the station folders.

```
Site/               ← open this folder
  St01/             ← one folder per station
    2026_05/        ← one folder per survey round
      IMG_0001.AVI
      IMG_0002.AVI
    2026_10/
  St02/
    2026_05/
    2026_10/
```

With this layout, all survey rounds go into one project. You choose the station and survey-round folders in the window that opens after the project is opened ([4.3](#43-choosing-the-station-folders)).

Supported formats are AVI, MP4, MOV, MKV, M4V, MPG, WMV, MTS, 3GP and WebM for videos, and JPG and PNG for still images.

### 4.2 Opening a project

1. Click "Open project" at the top left.
2. In the card "Season project (a folder of videos)" on the left, click "Choose…", select the video folder (`Site_2026` in the example above) and click "Open".
   You can also paste the folder path into the box on the toolbar and press Enter.
3. The videos appear in the list. Their length and recording time are read one by one in the background (progress is shown under "Background jobs" at the top right).

A `TrapNote` folder is created inside the folder you opened. All results, such as judgements, are stored there.
Next time, you can choose the project from "Recent projects" under "Open project". After adding or removing videos, click "Rescan" to update the list.

> **About the recording time**: TrapNote looks for the recording time in the video's own metadata, then in the EXIF data, then in the file's modification time. AVI files often carry no recording time; the modification time is then used, and the list shows `(mtime)`. If the camera clock was wrong, you can correct it later ([6.4](#64-correcting-the-camera-clock)).

### 4.3 Choosing the station folders

For a new project, the window "Choose the station folder" opens after the folder has been read.

1. In the folder tree, click a folder that corresponds to a station (`St01` in the example above). All folders on the same level become stations.
2. Check the number of stations and videos in the table below.
3. Click "Use this level as the station".

- If you surveyed the same stations several times and each period has its own folder inside, also choose "Survey round (if any)" (see "When the station folders contain survey-round folders" below). Usually you can leave it at "none".
- To change this later, click "Choose again…" next to "Station folder" in "Settings".
- You can also work without stations. The CSV then lists each folder level in the columns `Folder1`, `Folder2` and so on.

**When the station folders contain survey-round folders** (the second example in [4.1](#41-preparing-the-video-folder))

1. The window first opens with the folder directly above the videos (`2026_05` in the example) chosen as the station. Click the folder that corresponds to a station (`St01`) to choose it instead.
2. Under "Survey round (if any)", choose the level of the survey-round folders (the level of "2026_05").
3. In the table below, check the number of stations and survey rounds, and the station and survey round given to each folder.
4. Click "Use this level as the station".

- If you do not choose again, the names of the survey-round folders (`2026_05` and so on) become the stations.
- When you add the folders of a new survey round later, click "Rescan". The added videos get their station and survey round in the same way.

### 4.4 Registering species

The species shown in the right-hand panel, and the species that Auto ID can assign, come from the species list. Auto ID assigns only species marked "Use" in the list; other animals become "Unknown". Register the species that can occur at your study site before running Auto ID.

- A project created with the Japanese screen starts with 31 entries, mainly Japanese mammals. "Bird (species not determined)" is also enabled from the start.
- A project created with the English screen starts with no species ("Empty", "Human", "Vehicle", "Area", "Unknown" and "Poor visibility" are always there). The country of the study area is not set either.

1. Click "Register species" on the toolbar.
2. Type the country name or its three-letter ISO code (for example KEN) in "Country of the study area". The candidate species of that country (the species that SpeciesNet, the AI of Auto ID, knows) appear at once in the lower part of the window. Auto ID removes candidates that do not occur in the country.
3. In the "Registered species" table, tick "Use" for the species that can occur at your site. For species that are not in the table, tick them in the candidates below and click "Register the chosen"; they move into the table (only mammals are listed at first; birds and others can be shown too).
   You can search the candidates by English name or scientific name. While you search, all candidates are searched, whatever groups (mammals, birds and so on) are ticked.
   The candidates are only the species that SpeciesNet knows (a little over 2,000 species worldwide), so they are not a complete list of the species of a region. The Oriental turtle dove, for example, is not included as a species.
   When nothing is found, the reason is shown with an "Open 'Enter one species' with this name" button. If you searched by scientific name and there are candidates in the same genus, they are listed too.
4. Add species that are not among the candidates with "+ Register species". There are three ways to register.
   - **Enter one species**: type the name and the scientific name. As you type the scientific name, TrapNote shows whether Auto ID can assign it. When SpeciesNet does not have the species but has its genus, Auto ID collects the candidates of that genus into this species (Streptopelia for the Oriental turtle dove). When it has neither, Auto ID does not assign the species, but you can still choose it by eye.
   - **Register many from a CSV**: write a CSV with "Write the template…", add one species per row in Excel or similar, then load it with "Choose the CSV…". Before anything is registered, a table shows which species will be added and which will be changed.
   - **Choose from the SpeciesNet list**: the same list as the candidates in the lower part of the window (for when you come from "+ Add" in the right-hand panel).
5. Give frequently used species a "Key" (one character) so that you can select them from the keyboard. You can also set the keys with "Keys…" on the screen where you watch videos ([4.6](#46-watching-and-confirming-videos)).
6. Click "Save". Candidates that are still ticked are registered as well.

The candidates become available after the SpeciesNet model has been downloaded. Until then, the candidates area shows a "Download the model now" button (the same download as the first Auto ID run). Species registered from the candidates get their scientific name and their link to Auto ID filled in.

Each species has three kinds of name, one for each purpose.

| Name | Where it is used |
|---|---|
| Name | Shown on the screen: the English name on the English screen, the Japanese name on the Japanese screen (or the other one, then the scientific name, when it is missing) |
| Scientific name | Links the species to Auto ID (SpeciesNet) and to Camtrap DP exports |
| CSV label | The value written to the Species column of the exported CSV. Using the same labels as your existing CSV files makes the records easier to combine later. When left empty, it is made from the name (the English name, otherwise the scientific name, otherwise the Japanese name) |

The CSV label and the key must be different for each species (their headings carry a "unique" mark). If you enter a value that another species already has, the box turns red with the reason, and the species cannot be registered or saved until it is changed. With "Enter one species", one name (English, Japanese or scientific) is enough to register.

The "Auto ID" column of the table shows whether Auto ID can assign the species.

| Shown | Meaning |
|---|---|
| species | SpeciesNet has this species |
| genus (also family, order, class) | SpeciesNet does not have this species, so candidates of the same genus are collected for it |
| none | Not assigned by Auto ID (no scientific name, or a name SpeciesNet does not have). You can still choose it by eye |
| not checked | Unknown until the SpeciesNet model has been downloaded |

> **Using TrapNote outside Japan**: set "Country of the study area" to your country (three-letter ISO code). With JPN, candidates that do not occur in Japan are removed. Leave it empty for no restriction.

### 4.5 Running Auto ID

1. Click "Auto ID" on the toolbar.
2. Check the "Range" (all videos, or the current filter). The other settings can usually stay at their defaults.
3. Click "Start". Progress is shown under "Background jobs" at the top right.

- If you stop part way, finished videos are skipped and the run continues where it left off when you start it again.
- You can keep verifying videos while Auto ID is running.
- Auto ID also works on a PC without a GPU. As a rough guide, a 20-second video takes 2–10 seconds with "Detect only" and 3–20 seconds with Auto ID (it depends on the CPU, and grows roughly in proportion to the length of the video). The actual time per video is shown under "Background jobs" (the figure before 秒/本, seconds per video). If one video takes tens of seconds, see [16. Troubleshooting](#16-troubleshooting).
- Auto ID and retraining use the CPU heavily. "Load on the PC" in the window chooses how many CPU cores they use (it is also in "Settings").
  "Automatic" (the default) leaves a few cores free so that the PC stays usable while processing (more on a laptop). If the PC is still slow, choose "Light" (half of the cores; processing becomes slower); if you do not use the PC while processing, choose "Full". The change applies from the next job you start.
- "Species that automatic identification can assign" in the window lists the species of your list that Auto ID can assign. Other animals become "Unknown". If there is none, Auto ID cannot be started: click "Register species" and register species first ([4.4](#44-registering-species)).

After Auto ID, each video ends up in one of these states:

| Result | Meaning |
|---|---|
| Species suggestion (tag "AI") | An animal was found and a species was suggested |
| Check | An animal seems to be present, but the AI was not confident enough to suggest a species |
| Empty | No animal, person or vehicle was found |
| Human, Vehicle | A person or a vehicle was found |

If you want to identify the species yourself, use "Detect only" instead of "Auto ID". It only draws boxes around animals, people and vehicles and does not suggest species.

### 4.6 Watching and confirming videos

Click a video in the list to play it. Check the judgement in the right-hand panel and confirm it.

- **The AI judgement is right**: press Enter. The judgement is confirmed and the next video opens.
- **The AI judgement is wrong**: change the species checkboxes, then press Enter. Species that have a key can also be toggled with that key. If a video shows two or more species, tick all of them.
- **No animal in the video**: press N (Empty) and then Enter. Use H for a person, V for a vehicle and U (Unknown) when the species cannot be told. A (Area) is the item for videos taken to check a camera's detection area.
- **Nothing can be judged**: tick "Poor visibility" for a video in which the view is blocked by a fogged lens, snow, a spider web, darkness and the like (it has no key). It is counted separately from "Unknown" (an animal is there, but its species cannot be told). It carries no fields such as the count, and it is not used for retraining.
- **Same as the video before**: press C, or click "Copy previous", to put the record of the video just above in the list (the species, and fields such as the count) into the panel. Nothing is saved yet: check it and confirm with Enter. Fields holding seconds (start and end of a behaviour), the note and the staying time are not copied. A video above that still carries only the AI's judgement (not verified) is not copied.
- **Confirmed by mistake**: Ctrl+Z undoes the last confirmation. To fix it later, open the video and set the judgement again, or click "Clear".

The bar under the video shows the progress of playback. Moving the round knob (or clicking on the bar) jumps to that position and pauses the video. Press Space or the play button to continue.

Setting the keys that choose species:

1. Click "Keys…" in the right-hand panel.
2. Select a species (click it or use the arrow keys) and press the key you want (a letter or a digit). The selection then moves to the next species. Backspace removes a key.
3. Click "Save" (Enter also saves). The key is shown in front of the species name in the right-hand panel.

- "Number species without a key" gives the species without a key the free digits, from the top.
- If you assign a key that another species uses, the key is taken away from that species.
- N, H, V, A and U, and Space, , . < > [ ] cannot be given to a species. F, B, L, - and + can, but while a species uses one of them, favourite, brightening or loop has no key (use the controls on the screen).

Viewing aids:

- Tick "Boxes" below the player to see where the AI found animals.
- Dark videos can be brightened with the B key (display only; the records are not affected).
- Use , and . to step frame by frame, and [ and ] to change the playback speed. All keys are listed in [chapter 14](#14-keyboard-shortcuts).

> **Careful with the → key**: → and ← move to the next and previous video, but if species are ticked, the judgement is confirmed before moving.

### 4.7 Exporting to CSV

1. Click "Export data" on the toolbar.
2. Choose the "Range" (All, Current filter, Verified only).
3. Open the "CSV (table)" card (it is open at first), check "Save to", and click "Export CSV". The proposed file name is `<season>_trapnote_<date>.csv` (for example `Site_2026_trapnote_2026-12-19.csv`).

The CSV has **one row per video and species**. A video showing two species gives two rows. The main columns are:

| Column | Contents |
|---|---|
| Season, Station, File | Survey round, station and file name |
| DateTime | Recording time (for example `2026/10/20 19:05:21`) |
| DateTimeCorrected | The time after correcting the camera clock. The same as DateTime if no correction was made |
| Species | Species ("CSV label" in the species list; Empty for no animal, Human, Vehicle, Unknown, PoorVisibility for poor visibility) |
| Species_ja, Species_sci | Japanese name and scientific name |
| Status, Verified, VerifiedBy | Verification status and who verified the video |
| Note, Favorite | Note and favourite mark |
| AutoJudgement, Agree | The AI judgement and how it compares with the human judgement (match, partial, mismatch) |
| Flag, DetAnimal, DetPerson, DetVehicle, DetMaxConf | The "Check" flag (low) and a summary of the detections |
| Columns of extra fields | Fields you added yourself, such as group size ([6.1](#61-adding-fields-such-as-group-size-or-behaviour)). A field with no value entered gets the default shown on the screen (1 for the count). Rows of Empty and Area are left empty |
| StayIn_s, StayOut_s, StayCensored, Stay_s, StayEntries | Added at the end only when staying time is measured ([6.5](#65-drawing-the-effective-area-and-measuring-staying-time-for-the-rest-model)): entry time, exit time, censored (0 / 1), staying time and number of entries |

To export in Camtrap DP or YOLO format, see [chapter 9](#9-exporting-in-other-formats).

---

## 5. Verifying faster

### 5.1 Filtering and sorting

The controls above the list narrow down which videos are shown (if they are not visible, click the strip "Filters and sorting" to open them; while they are folded, the strip shows the conditions in use).

| Control | What it does |
|---|---|
| Station, survey round | Show only the videos of that station or survey round |
| Status | Filter by Unprocessed, unverified (with a judgement) or Verified |
| Species | Filter by species, based on either the human judgement or the AI judgement |
| Extensions | Choose which file extensions are listed (only AVI, only MP4 and JPG, and so on). There are also "Videos only" and "Still images only" buttons |
| Detection | Check, disagrees with the AI, agrees with the AI, no animal detected, number of boxes and more |
| Search name / note | Find videos by text in the file name or the note |
| Sorting | Station and date, date, name, status, confidence and more |
| ★ | Show favourites only |

Filters are applied together with the folder selected in the tree, and they are kept the next time you start TrapNote. The folder tree and the station box move together: choosing the folder of a station in the tree shows that station in the box, and choosing "All stations" or another station in the box moves the selection in the tree up to a folder that holds it. While a filter is active, a blue "Filters on n ✕" badge appears next to the count. **If the list is empty, click this badge first to clear the filters.**

"Advanced search" opens a separate window for detailed conditions (several stations or species to include or exclude, time of day, video length, recorded fields). Frequently used conditions can be saved.

The choice of extensions is not cleared by "Filters on n ✕" (like the folder selected in the tree). To change it, use the extensions control again. It can be changed at any time, and no file is removed.

### 5.2 Selecting several videos

Selection works as in a file manager.

| Action | What is selected |
|---|---|
| Ctrl+click | Adds or removes the clicked video. When you start a selection, the video that is open is included |
| Shift+click | From the starting row (the row you last Ctrl+clicked, or the open video) to the clicked row. Shift+clicking another row changes the range to end there |
| Ctrl+Shift+click | Adds a range and keeps the earlier selection |
| Shift+↑ / Shift+↓ | Extends or shrinks the range by one row |
| Ctrl+A | Everything in the current list (all videos matching the filters) |
| Esc, or a plain click on a row | Clears the selection |

- While videos are selected, the right-hand panel acts on all of them. For example, choosing a species and clicking "Confirm and next" gives all selected videos the same judgement.
- The bar that appears above the list lets you mark the selected videos as favourites, delete them, and more. The same actions are available from the right-click menu.

### 5.3 Bulk confirm

"Bulk confirm" marks every unverified judgement in the current filter as verified. For example, if you first filter by "No animal (detector)", you do not have to watch the videos without animals one by one.

- Bulk confirm cannot be undone with Ctrl+Z. Check the filter before you use it.
- If the targets include videos on which detection put no box, you can run a "Spot check": you watch randomly chosen videos among them to estimate how many animals were missed. For example, if none of 100 checked videos shows an animal, the miss rate is at most about 3 % (95 % upper bound). The result is recorded in the project.

---

## 6. Recording more information

### 6.1 Adding fields such as group size or behaviour

You can add your own fields for anything you want to record besides the species (group size, sex, behaviour and so on).

- Click "+ Field" in the right-hand panel to add a field on the spot. The new field appears in the panel immediately and becomes a column of the CSV.
- The only thing you must enter is a name (Japanese or English). If the type is "Select" or "Multi-select", the options are needed too. Required boxes are marked "required", and anything still missing is listed next to the "Add" button.
- A field is recorded either per species (group size, for example) or per video. Its type can be free text, a number, a choice, a checkbox, a time and more.
- The key (the CSV column name) is assigned automatically. It cannot be the same as that of another field or of a built-in CSV column (such as Species).
- For fields that may need several records per video, such as behaviour, tick 'Any number of records per video with "+" (like behaviour)'.
- To reorder, delete or fine-tune fields, use "Settings" → "Edit extra fields…".

### 6.2 When a species is not in the list

- "Other…" lets you choose species that are in the species list but not marked "Use".
- "+ Add" registers new species. Choose how to register (enter one species, from a CSV, or from the SpeciesNet list; see [4.4](#44-registering-species)). When you enter one species, it is selected for the video that is open.

### 6.3 Notes and favourites

- Write anything you notice in the "Note" box. It goes to the Note column of the CSV.
- ☆ (or the F key) marks a video as a favourite. Use it to find well-shot videos or unusual behaviour later.

### 6.4 Correcting the camera clock

1. Open a video whose correct time you know and click 🕓 at the top of the right-hand panel.
2. Enter the correct date and time for that video. This sets the size of the offset.
3. Choose where to apply the same offset ("This item only", "This folder", "This station", "Current filter").
   In a project with two or more survey rounds, "This station" applies to the videos of every survey round of that station. To correct only one survey round, choose "This folder", or filter by station and survey round first and then choose "Current filter".

The original time is kept. The CSV has both the original time (DateTime) and the corrected time (DateTimeCorrected).

### 6.5 Drawing the effective area and measuring staying time (for the REST model)

For density estimation with the REST model you can record, by hand, the effective area (a fixed area in front of the camera), the time an animal spends inside it (staying time) and how many times an animal entered it (number of entries). Click "Staying time" on the toolbar to show the box "Effective area and staying time" below the species on the right. Click again to hide it. While it is hidden, neither the screen nor the keys change.

Automatic detection of the effective area and automatic measurement of staying time are not included.

**The workflow**

Draw the effective area first → select the species → Enter (confirm the species and start timing) → Enter (entry time) → Enter (exit time) → Enter (to "Censored"; change it with ↑ ↓) → Enter (to the number of entries) → Enter (next video). For a video in which no animal entered the area, select the species and press Shift+Enter.

**Drawing the effective area**

1. Open a video of the station (one that shows the rope or the markers) and pause on a frame where the area is clearly visible. A still image works as well.
2. Click "Draw area" and click the corners of the area in order. Right-click removes the last point.
3. Click the first point, or double-click, to close the polygon. **It is saved the moment it is closed**, and drawing ends there (there is no save button).

There is **one effective area per station (folder)**. Until you delete it, it is shown as an outline on every video of that station you open. The outline is magenta at first; if it is hard to see against the background, change it with "Colour" in the box. When you move to a video of another station, the outline changes to the area of that station (nothing is shown if none has been drawn yet).

- **Editing**: click "Edit area" to drag the vertices. Click a ○ on an edge, or the edge itself, to add a vertex; right-click a vertex to delete it. Where the rope looks curved, add vertices and trace it. Every change is saved. Ctrl+Z undoes. Press Esc or "Done" to finish (editing also ends when you start playback or move to another video). You can edit from any video of the station.
- **Redrawing**: click "Edit area" and then press D ("Redraw") to draw from scratch. The new area replaces the old one when it is closed (until then the old one stays). If the camera moved during the deployment, redraw on a video filmed after it moved.
- **Deleting**: "Delete area" deletes the effective area of the station.
- Items with a drawn area are marked "▱ area" in the list. To find videos of stations that have none yet, choose "Videos of stations without an effective area" in the "Detection" filter above the list.
- When the folder of a station is divided into subfolders, the area of the same station and season is used. When a station has two or more areas (for example after collecting judgements, [10.1](#101-collect-judgements)), the one closest in capture time is used.

**Recording staying time and the number of entries**

On a video with an animal selected while "Staying time" is shown, each press of Enter takes the next step:

1. **Select the species** (key or click).
2. Press **Enter**. The species is confirmed and timing starts (the box gets a coloured border and shows "timing"). This Enter enters no time, and it does not move to the next video.
3. Press **Enter** the moment the animal enters the effective area. The playback time at that moment is entered as the entry time, in seconds. If you paused the video and stepped to the entry frame before pressing, playback starts as you press.
4. Press **Enter** again the moment the animal leaves the area. The exit time is entered. If the animal is still inside the area at the end of the video, so that the exit time is unknown, press it at the end of the video.
5. Press **Enter** to go to "Censored" (0 by default). For a pass whose exit time is unknown, press **↑** to make it 1 (**↓** for 0).
6. Press **Enter** to confirm "Censored" and go to "Number of entries" below the table. It was filled with the number of passes (1 for one pass) when the entry was recorded; if that is not right, step it with **↑ ↓** (pressing ↑ twice turns 1 into 3) or just type the number (after that it is no longer changed automatically).
7. Press **Enter** to go to the next video.

The field that Enter has just filled or moved to is highlighted, so that you can see where you are.

**For a video in which no animal entered the area**, select the species and press **Shift+Enter** (before or after timing has started). It records 0 entries, confirms the species and goes to the next video. If you pressed Enter by mistake and an entry time was entered, Shift+Enter does the same (the time is removed). TrapNote asks before removing only when a pass has both its entry and its exit.

- To time a second pass as well (another animal, or the same animal entering again), add a row with "+ Row". While a row is empty, Enter goes through its entry, exit and "Censored" before going to the number of entries. You can also leave it untimed and simply change the number of entries to 2.
- Records are saved automatically. The time is the time within the video, so the frame's time is entered whether you play fast (2×, 4×) or pause and step frames before pressing the key. A pass recorded by mistake can be removed with the × of its row.
- **Entering an entry or exit time again**: click the cell and then press Enter; the playback time at that moment goes into that cell (Space still plays and pauses after you clicked). If you type a number and press Enter, the typed number is used.
- Holding Enter down advances only one step.
- To go to the next video without measuring, press → or click "Confirm and next" (both confirm the species).
- You can also enter only the number of entries, without measuring times.
- **When two or more species are selected for one video**, each pass has a species pulldown and there is one number-of-entries field per species (Enter moves through them in order). A pass recorded with Enter gets the first species, so change it when it belongs to the other one.
- On a video with only "Empty", "Human", "Vehicle" or "Area" selected, and on a video with no species selected, Enter and Shift+Enter work as usual (confirm and next).
- "Clear" removes the measurements of the video (back to not measured).

| Key (on a video with an animal selected, while "Staying time" is shown) | Action |
|---|---|
| Enter | Next step: confirm the species and start timing → record the entry time (playback starts if paused) → record the exit time → go to "Censored" → go to the number of entries → go to the next video |
| ↑ / ↓ (while "Censored" is highlighted) | Set "Censored" to 1 / 0 |
| ↑ / ↓ (while "Number of entries" is highlighted) | Raise / lower the number of entries by one (each press counts) |
| Click an entry or exit cell, then Enter | Enter the playback time of that moment into that cell again |
| Shift+Enter | No entry, next video (recorded times are removed, 0 entries; the species is confirmed) |
| → | Confirm and go to the next video without measuring (as always) |

All other keys keep their usual meaning (↑ ↓ act as above only while "Censored" or "Number of entries" is highlighted). Only while you draw or edit an effective area, D (redraw), Delete (delete a vertex), Ctrl+Z (undo), Ctrl+Y (redo) and Esc (done) apply to the area.

Measured videos show "stay 12.3 s" or "no entry" in the list (a video with only a number of entries shows "entries recorded"). Use "Staying time: videos not measured", "Staying time: measured" and "Staying time: no entry" in the "Detection" filter to narrow the list. The blue band below the progress bar shows the recorded passes.

**Exporting**

Staying time is written into the last five columns of **the ordinary CSV export** ([4.7](#47-exporting-to-csv)). Each species row carries the values of that species.

| Column | Contents |
|---|---|
| StayIn_s | Entry time in seconds |
| StayOut_s | Exit time in seconds (empty if not entered) |
| StayCensored | Censored (0 / 1) |
| Stay_s | Staying time in seconds (exit − entry; empty if either is empty) |
| StayEntries | Number of entries (empty if not entered; 0 for a video with no entry) |

- For a video that was not measured, all five columns are empty. For a video with no entry, StayEntries is 0 and the others are empty.
- When a species has two or more passes, the values are joined with `;` in the order of the passes (for example `1.00;4.00`). If you need one row per pass, use `staytime_passes.csv` below.
- The five columns are written for a project with at least one measured video, and whenever "Staying time" is shown when you export. The CSV of a project that does not use the feature keeps its columns as before.

To export the effective areas and the tables per pass and per video, click "Export data", open the card "Staying time and effective areas", choose a folder and export. The file names start with the name of the season (for example `Site_2026_staytime_passes.csv`).

| File | Contents |
|---|---|
| `<season>_staytime_passes.csv` | One row per pass (entry time `start_sec`, exit time `end_sec`, `censored`, length `duration_sec`). A video that no animal entered has one row with pass 0 |
| `<season>_staytime_videos.csv` | One row per video (number of entries `n_entries`, number of timed passes `manual_passes`, total staying time, length without overlap, number of censored passes, the effective area used). `n_entries` is empty when no number was entered. A video with two or more species has one row per species |
| `<season>_areas.csv` and the folder `areas` | The list of effective areas (with the vertex coordinates), and for each one a JSON file and a still image of the frame it was drawn on |

Every file carries the columns Season, Station, File, DateTime and Species, as in the CSV export. Effective areas and staying times also travel in the file of "Collect judgements" ([10.1](#101-collect-judgements)).

---

## 7. Adapting the AI to your study site

At first, the species suggested by Auto ID come from a global model (SpeciesNet). Once you have verified enough videos, "Retrain" adapts the species identification to your own study site and cameras.

### 7.1 Methods

| Method | What it does | When to use it |
|---|---|---|
| Method A (light classifier) | Trains a light classifier on the features saved during Auto ID. Takes a few minutes, even on a CPU | Start with this one |
| Method B (retraining the model) | Retrains part of SpeciesNet itself. Needs a GPU and time | When method A is not enough |

### 7.2 Steps

1. **Run Auto ID** ([4.5](#45-running-auto-id)). Retraining uses information saved at that time.
2. **Verify and confirm videos** ([4.6](#46-watching-and-confirming-videos)). Verified videos are the training material. Species with only a few verified videos (fewer than 5 boxes usable for training) are left out of the training.
3. **Click "Retrain"**. The top of the window shows how many videos can be used for training. Choose a method, give the model a name and click "Start training".
4. **Look at the results**. Some of the stations (20 % by default) are set aside as held-out stations; the agreement before and after training is compared on the videos of those stations, which were not used for training. This evaluation needs at least 3 stations.
5. **Re-judge the videos**. Clicking "Re-judge" in the "Trained models" table replaces the AI judgements with those of the trained model. Verified judgements do not change. From then on, Auto ID also uses that model. You can switch back to the original SpeciesNet at any time.
6. As you verify more videos and the material grows, repeat steps 3–5.

### 7.3 Better training material

- **Videos where the AI got the species wrong**: just confirm them with the correct species.
- **Videos with a box on nothing**: do not delete the box; confirm the video as "Empty". The box is then used for training as an example of a false detection.
- **Choosing the box used for training**: training uses one box per video (the training frame). Open "Training boxes" in the right-hand panel to see the candidate boxes. Clicking a box stops the video at that frame, and confirming the video in that state makes that box the training frame. If you choose none, the box with the highest confidence is used automatically. Extra boxes on rocks or fallen logs can be excluded from training with the ✕ at the box's top right.
- **Videos that are not suitable for training**: videos that even a person can barely identify can be excluded from training with 🚫 at the top of the right-hand panel (they are still used for evaluation).

### 7.4 Checking how accurate the AI is

Click "Agreement" on the toolbar to see how well the human judgements and the AI judgements agree, overall and per species. A table also shows which species were mistaken for which. "Export CSV" saves the results.

To review only the videos where the two disagree, choose "Disagrees with AI" in the "Detection" filter of the list.

### 7.5 Using a trained model in other projects

- Clicking "Copy to shared" in the "Trained models" table makes the model available in the "Auto ID" window of other projects.
- With "Add other projects as material" in the retraining window, you can include the verified videos of other projects in the training.

---

## 8. Importing existing records

### 8.1 Read CSV

You can import the species names of CSV files you made before as judgements.

1. With a project open, click "Read CSV" on the toolbar.
2. Choose the CSV file and check the species column and the other settings. Where a species name in the CSV is not matched to a TrapNote species automatically, choose the species in the table.
3. Import the file.

- Videos are matched by the Season, Station and File columns. Rows that do not belong to this project are skipped.
- Imported judgements come in as unverified (the list tag reads "Imported"). If the CSV holds visual identifications you trust, choose "Import as verified (trust the existing visual IDs)".
- Videos that are already verified are not changed.

**Reading the count and extra fields**

If the CSV has columns such as a count, sex or weather, they can be imported too. In the table "Columns of fields (count, extra fields)" of the window, choose the CSV column for each field. A column whose name equals the name or the key (CSV column name) of a field is chosen from the start (for the count, also a column named "個体数" or "頭数"). If a field you want to read does not exist yet, add it first under "Settings" → "Edit extra fields…".

- A field recorded per species, such as the count or the sex, goes to the species of its row (a video with two species gets a separate value on each row). A field recorded per video or image, such as the weather, takes the value of the first row of that video that has one.
- Where a cell of the CSV is empty, the present value is not changed.
- A value that is not a number in a number field, or not among the choices of a choice field, is not imported and is listed in the result of the import. Add the choice and read the CSV again to import it.
- For fields that can be added with "+" (behaviour, for example), values separated by `;` are entered in order. For tick boxes, `1`, `TRUE`, `○` and the like are read as ticked.
- A CSV exported by TrapNote can be read back as it is (the names of its columns are the keys of the fields).

With "Fields only" under "What to import", only the values of fields are imported; species, verification and date/time are left as they are. Use it to add counts later to a project whose species were imported and verified first. In this case verified videos are included. A field recorded per species is imported only when the video has a judgement of the same species; the others are counted in the result, with examples.

### 8.2 Read Timelapse

You can import a Timelapse2 template (.tdb) and its results (.ddb). "Read Timelapse" opens a window with four steps (choose the files, check what was read, decide how to import, import). In the table of step 2, choose which TrapNote species each Timelapse species code stands for.

---

## 9. Exporting in other formats

Besides CSV, you can export in formats used by other software. "Export data" on the toolbar opens a window with one card per format. Click the card of the format you need to open it (only one card is open at a time, and the window remembers the card you opened last). The "Range" at the top of the window (All, Current filter, Verified only) applies to every format.

| Format | Use |
|---|---|
| Camtrap DP | Publishing and sharing data, analysis in R ([9.1](#91-camtrap-dp-format)) |
| YOLO | Training data for object-detection models ([9.2](#92-yolo-format-images-and-labels)) |
| Timelapse2 and others | Continuing the work in other software ([9.3](#93-other-formats)) |
| Reproducibility script | Re-running the automated steps with the same settings ([9.4](#94-reproducibility-script)) |

### 9.1 Camtrap DP format

[Camtrap DP](https://camtrap-dp.tdwg.org/) (Camera Trap Data Package) is the standard format for exchanging camera-trap data. Use it to publish and share data or to analyse them with R packages such as camtrapdp. TrapNote writes version 1.0.2 as four files in one folder.

| File | Contents |
|---|---|
| `datapackage.json` | Description of the data (title, contributor, period, area, list of taxa) |
| `deployments.csv` | Camera deployments. One row per station (latitude, longitude, start and end time) |
| `media.csv` | Videos and still images. One row each (recording time, file location) |
| `observations.csv` | Observations. One row per video and species (scientific name, count, who verified it and so on) |

Steps:

1. Click "Export data" and choose the "Range".
2. Open the "Camtrap DP format" card and fill in the fields. Fields marked "required" must be filled in before you can export. What you enter is kept in the project.
   - **Title** and **Contributor** (the name is required; organization and email are optional)
   - **Sampling design** (required): how the camera stations were chosen
   - **Capture method** and the **UTC offset of the camera clock** (`+09:00` for Japan)
   - **Description** and **License** (optional): a description of the data, and licenses for the data and for the videos and still images. Needed when you publish to GBIF
3. Load the station coordinates (only the first time).
   - "Write a template CSV…" creates a CSV listing the stations. Open it in a spreadsheet and enter the latitude and longitude in decimal degrees (for example `35.1203` and `140.0511`). If you know when the cameras were set up and retrieved, enter the times under Start and End.
   - Click "Read a station CSV…" and choose the CSV you filled in.
   - In a project with two or more survey rounds, the template has one row per survey round and station. A row with an empty Season applies to every survey round of that station, so if the coordinates do not change between rounds you can keep one row per station.
4. Look at the "required items" list near the top of the card. A missing item is marked ✗, with the name of the item and of the stations concerned (for example "Latitude and longitude of the stations: Missing for 2 station(s): St03, St07"). When every item is marked ✓, you can export.
5. Click "Export Camtrap DP".

If any required item is missing, no file is written (an earlier export in the same folder is left as it is). The written files are checked against the Camtrap DP definitions before they are put in place, so a package that does not follow the definitions is never produced. In R, read it like this:

```r
library(camtrapdp)
x <- read_camtrapdp("D:/Site_2026/TrapNote/exports/camtrap-dp/datapackage.json")
```

Good to know:

- The items Camtrap DP requires are the contributor name, the sampling design, the capture method, the latitude and longitude of every station in the exported range, and the capture time. If even one station lacks its latitude and longitude, you cannot export. To export only the stations whose coordinates you know, filter the list to those stations first and choose "Current filter" as the "Range".
- Videos and images without a capture time are not exported (their number and some examples are listed with "!"). Stations with videos outside the setup–retrieval period in the station table are also listed with "!" (you can still export). Check the camera clock and the dates in the station table.
- For stations without setup and retrieval times, the first and last video of the station are used as start and end. This is shorter than the time the camera was actually running, so enter the setup and retrieval times before calculating capture rates and the like.
- Each video is written as one "event". Judgements are written as follows:

| Judgement in TrapNote | observationType |
|---|---|
| A species | animal (scientificName comes from the species list) |
| Empty | blank |
| Human, Vehicle | human, vehicle |
| Unknown | unknown |
| Poor visibility | unknown (with visibility:poor in observationTags) |
| Area | human (with cameraSetupType calibration) |
| No judgement | unclassified (unknown for "Check" videos, where the AI did not suggest a species) |

- Verified judgements get classificationMethod human; videos that still carry only the AI judgement get machine.
- The count, sex and behaviour fields go to the count, sex and behavior columns. Of the fields you added yourself, a field named "Life stage" (or "Age") goes to lifeStage (adult, subadult, juvenile) and a field named "Individual" (or "Individual ID") goes to individualID. Other fields go to observationTags.
- A video showing two species gives two rows in observations (observationID is `<file>#<species>`, different for each row). If you recorded the count or sex several times with "+", each record gets its own row (`<file>#<species>#1`, `#2`, …).
- Line breaks inside notes are replaced with a space (so that line-based tools and spreadsheets do not break the rows).
- The videos themselves are not exported. filePath in `media.csv` is the path relative to the video folder. Detection boxes are not exported either (use the YOLO format below for boxes).
- Species without a scientific name in the species list get an empty scientificName. Add the scientific names with "Register species" on the toolbar.
- Reading (`read_camtrapdp()`), conversion to Darwin Core (`write_dwc()`) and writing the metadata file for GBIF (`write_eml()`) were checked with the R package camtrapdp (0.6.1). `write_eml()` stops unless a description and a data license have been entered.

### 9.2 YOLO format (images and labels)

You can export your verified results as training data for object-detection models such as YOLO. Frames with boxes are extracted from the videos as images and written together with label files of the same name (text files holding the box positions).

```
yolo/
  Boar/                                    ← one folder per species
    images/St01_IMG_0001_t0001000.jpg      ← frame extracted from a video
    labels/St01_IMG_0001_t0001000.txt      ← boxes (class cx cy w h, 0–1)
  Deer/
  classes.txt                              ← class ids and names
```

1. Click "Export data" and choose "Verified only" as the "Range" (so that only videos checked by a person become training data).
2. Open the "YOLO format (images and labels)" card and choose the destination folder and the following options.

| Option | Choices |
|---|---|
| Frames from videos | **Training frames only** (one per video: the frame of the box used for retraining, see [7.3](#73-better-training-material)) or **Every frame with boxes** |
| Class id | **0 = animal** (animal boxes only) or **One id per species** (boxes of people and vehicles are written too) |
| One folder per species | When off, everything goes into two folders, `images` and `labels` |
| Write images too | When off, only the labels are written |

3. Click "Export YOLO". Progress is shown under "Background jobs" at the top right.

Good to know:

- An image is named after its folders and file name, followed by the time of the frame in milliseconds. Videos with the same file name at different stations do not collide.
- Only boxes at or above the judgement thresholds are written. Boxes you excluded from training with ✕ in "Training boxes" are left out.
- If a video confirmed as "Empty" has boxes, its frame is written as an image without boxes (background). This helps a model learn to avoid false detections. Videos without any box are not written.
- Still images are copied as they are.
- "Every frame with boxes" can produce dozens of images per video. Check the free disk space first.

### 9.3 Other formats

| Format | Contents |
|---|---|
| Judgement index (`TrapNote/judgements.csv`) | The judgements of all videos, always written to the same place. Useful for reading into R and similar tools |
| Detection boxes (MegaDetector JSON) | The detection boxes in MegaDetector's standard JSON, readable by Timelapse2 and other tools |
| Staying time and effective areas | Staying times measured by hand (CSV per pass and per video) and the drawn effective areas (list, JSON, still images) ([6.5](#65-drawing-the-effective-area-and-measuring-staying-time-for-the-rest-model)) |
| Timelapse2 (.tdb and .ddb) | A Timelapse2 template and data file, so that the work can continue in Timelapse2. The count is 0 for videos judged Empty or Area and for videos without a judgement |

### 9.4 Reproducibility script

Work done by clicking in a window leaves no record that someone else can run again. TrapNote can therefore write a Python script that repeats the automated steps with exactly the settings that were used. The script runs from one command, without opening the interface.

| Script | Where to write it | What it re-runs |
|---|---|---|
| Classification | "Export data" → the "Reproducibility script (Python)" card → "Write the script" | Detection and species classification of the videos that have not been processed yet, with the current settings |
| Retrained model | "Retrain" → the "Script" button in the row of the model | The step above, then the training of that model with the recorded settings and the same videos. The result is compared with the record |

To run a script:

1. Write the script. It is saved in `TrapNote/exports/scripts/` in the project, and the window shows the command that runs it.
2. Quit TrapNote.
3. Paste the command into the Command Prompt (Windows) or a terminal (macOS) and press Enter.

What to know:

- Manual verification cannot be scripted. The script reads the verified judgements stored in the project.
- A model script uses only the videos that were used when the model was trained (the list `models/<name>/train_items.csv`), so videos verified later do not change the result. If judgements of those videos have been changed since then, the script reports how many.
- The re-trained model is saved under a new name (`<name>_repro`). The original model is not touched.
- With the lightweight classifier (method A), the result is identical to the record. Fine-tuning (method B) is not deterministic, so small differences are expected.
- If detection or classification was run again after the model was trained, the results stored in the project are no longer those used for training, and the record cannot be reproduced exactly. The comparison then marks the rows that do not depend on the training run (the number of training videos, the agreement before training and so on) with `(input)`.
- Settings on "auto" (the MegaDetector model and the frame interval) are written with the values used on your PC, so that the script behaves in the same way on another computer.
- The videos themselves are needed only for detection and for method B. Method A can be re-run from the `TrapNote` folder alone, as long as its `cache/features` folder is included.

Options (add them after the command):

| Option | Meaning |
|---|---|
| `--project DIR`, `--app DIR` | The project folder and the TrapNote application folder, if they have moved |
| `--device X` | `auto`, `cuda`, `mps` or `cpu` |
| `--skip-detect` | Skip detection and use the stored results as they are |
| `--csv FILE` | Also write the results of the project to a CSV file |
| `--name NAME` | Model scripts: the name of the re-trained model |
| `--source NAME=DIR` | Model scripts: the folder of a project that was added as training material, if it has moved |
| `--strict` | Model scripts: exit with status 2 when the result differs from the record |

---

## 10. Sharing the work among people and PCs

> **Do not open the same project from two PCs at the same time.** Judgements may not be saved correctly. To share the work, use "Collect judgements" as described below.

### 10.1 Collect judgements

1. Prepare the same video folder on each PC and do the work there.
2. When the work is done, click "Collect judgements" → "Export judgements" on each PC. The judgements are written to a single file (JSON).
3. On the coordinating PC, click "Collect judgements" → "Import judgements…" and choose those files.

The import rule is "verified > Auto ID > unprocessed". Videos that are verified on both sides with different contents are kept as conflicts, and you choose on the screen which one to keep.

Effective areas and staying times ([6.5](#65-drawing-the-effective-area-and-measuring-staying-time-for-the-rest-model)) travel in the same file. Those you do not have are taken in; where both sides have one, the more recently saved one is kept.

### 10.2 Marking who does what

- Enter your name in "Your name (recorded as verifier)" in "Settings" to record who confirmed each judgement (the VerifiedBy column of the CSV).
- "Assignee" above the list gives the videos in the current filter the name of the person in charge.

### 10.3 Handing over videos

Select videos in the list, right-click, choose "Export videos… (selected videos)" and pick "Openable in TrapNote". This creates a folder that holds the videos together with their judgements. The recipient can open it with "Open project" ([12.1](#121-exporting-videos)).

---

## 11. Merging several survey rounds

After working on each survey round in its own project, you can merge the results into one CSV. No videos are copied.

1. Click "Open project", give the folder for the merged results in the card "Merge survey rounds" on the right, and click "Create and open".
   A drive root, the app folder and the parent folder of the videos cannot be used.
2. Click "Merge steps" on the toolbar and follow the steps in the window.

| Step | What to do |
|---|---|
| 1. Register sources | Register the projects of the survey rounds to merge (or a parent folder that holds the folders of the survey rounds) |
| 2. Species name mapping | If species names are written differently in different survey rounds, decide which name stands for which species |
| 3. Build the list of all videos | Make a list of every video in the registered survey rounds |
| 4. Export merged CSV | Write one CSV with a survey-round column |

- A parent folder is read correctly only when it is laid out as parent folder / survey round / station / video. If the station folders contain the survey-round folders (the second example in [4.1](#41-preparing-the-video-folder)) and you register that folder as it is, stations and survey rounds are swapped. Open such a folder as a project, choose the station and survey-round folders ([4.3](#43-choosing-the-station-folders)), and then register that project.

---

## 12. Managing videos

### 12.1 Exporting videos

Select videos in the list, right-click and choose "Export videos… (selected videos)" to export the selected videos to another folder.

| Export as | What you get |
|---|---|
| Video files only | The videos and a list in CSV (`video_list.csv`) |
| Openable in TrapNote | The videos and a `TrapNote` folder (judgements, boxes, notes and so on). The exported folder can be opened with "Open project" |

AVI and similar files can be converted to MP4 while exporting. If you export to the same destination again, files that are already there are skipped and the export continues from where it stopped.

### 12.2 Deleting

Select videos in the list and delete them with "Delete (to recycle bin)" in the right-click menu or with the Delete key.

> **This moves the video files themselves to the Recycle Bin.** Their judgements are deleted too and cannot be restored in the app. If the files cannot be moved to the Recycle Bin (on a network drive, for example), they are deleted permanently.

---

## 13. Where the data is kept and how to move it

### 13.1 Project data

The results are in the `TrapNote` folder inside the video folder you opened.

| File or folder | Contents |
|---|---|
| `data.sqlite` | Judgements, field values and history. This is the most important file |
| `project.json` | Project settings |
| `species.csv`, `fields.json` | Species list and extra fields |
| `stations.csv` | Station coordinates and related details (loaded for the Camtrap DP export, see [9.1](#91-camtrap-dp-format)) |
| `exports/` | Exported CSV files and other exports |
| `models/` | Models made by retraining |
| `cache/` | Playback videos, thumbnails, information for training and so on. Rebuilt when needed if deleted |

- **Backup**: copy the `TrapNote` folder. You can leave out `cache/video` and `cache/crops`. Keep `cache/features` and `models/`, because they take a long time to rebuild.
- **Moving to another drive or PC**: copy the video folder together with the `TrapNote` folder inside it. At the new location, open the folder once with "Open project".
- **When the disk is full**: playback videos and other caches can be deleted under "Caches" at the bottom of "Settings". Your original videos and judgements are not affected.

### 13.2 App data

The `data` folder inside the install folder (`C:\TrapNote`) holds the app-wide settings, the downloaded AI models and the log (`app.log`).

---

## 14. Keyboard shortcuts

| Key | Action |
|---|---|
| Enter | Confirm and go to the next video (Ctrl+Enter inside the note box) |
| Ctrl+Z | Undo the last confirmation |
| C | Copy the record of the video before into the panel (nothing is saved; when C is the key of a species, use the "Copy previous" button) |
| Digits, letters | Toggle species (as set with "Keys…" in the right-hand panel or in the "Key" column of the species list; see [4.6](#46-watching-and-confirming-videos)) |
| N / H / V / A / U | Empty / Human / Vehicle / Area / Unknown |
| → / ← | Next / previous video (if species are ticked, the judgement is confirmed before moving). PageDown / PageUp do the same |
| Space | Play or pause |
| , / . | Back / forward one frame (< and > for 10 frames) |
| Home / End | Go to the start / end of the video |
| [ / ] | Slower / faster playback |
| L | Loop playback |
| B | Cycle the brightening of dark videos (- and + for weaker and stronger) |
| ↑ / ↓ | Go to the frame of the previous / next box in "Training boxes" |
| F | Favourite |
| Ctrl+A | Select everything in the list |
| Shift+↑ / Shift+↓ | Extend / shrink the selection in the list by one row ([5.2](#52-selecting-several-videos)) |
| Delete | Delete the selected videos (read the warning in [12.2](#122-deleting)) |
| Esc | Close a window or clear the selection |

On a video with an animal selected while "Staying time" is shown, Enter steps through start timing → entry time → exit time → "Censored" → number of entries → next video, and Shift+Enter means "no entry, next video" ([6.5](#65-drawing-the-effective-area-and-measuring-staying-time-for-the-rest-model)).

You can also check the keys on the screen by opening "Keyboard" at the bottom of the right-hand panel.

---

## 15. The three editions

TrapNote comes in three editions that run the same program. They share the same project format and differ only in which features appear on the screen.

| Edition | How to start | Contents |
|---|---|---|
| Public | The "TrapNote" icon, or `python app.py` | Everything in this manual |
| Lite | The "TrapNote Lite" icon, or `python app.py --edition lite` | Detection (MegaDetector) and verification by eye. No species AI, agreement or retraining |
| Research | `python app.py --edition research` | The public edition plus random sampling from large video collections, accuracy measurement with evaluation batches and more. The procedures are in the [technical notes](technical-notes.md) (in Japanese) |

The Lite icon is created when you tick "Also create an icon for TrapNote Lite (detection and manual verification only)" during installation.
The commands are run in the install folder with TrapNote's Python environment (on Windows, usually `miniforge3\envs\trapnote\python.exe` in the install folder; on macOS and Linux, after `conda activate trapnote`). The files `起動.bat`, `起動（Lite）.bat` and `起動（研究用）.bat` in the install folder do the same on a Japanese-language Windows.
If you start one edition while another is running, the running one is stopped and the new one starts, provided no job is running. If a job is running, it is not stopped and TrapNote tells you so.

---

## 16. Troubleshooting

| Problem | What to do |
|---|---|
| Running the installer shows "Windows protected your PC" | Click "More info" and then "Run anyway" (the installer is not signed) |
| Installation fails part way | See `install.log` in the install folder. If an existing Python environment seems to be the cause, tick "Do not reuse an existing Python environment (trapnote); create it in a private Miniforge" in the installer and try again |
| On a Mac, `conda env create` stops with "No matching distribution found for torch" | The Mac has an Intel processor. TrapNote needs an Apple silicon Mac (M1 or later), because current versions of PyTorch are not distributed for Intel Macs |
| The list is empty | Click "Filters on n ✕" next to the count to clear the filters. Also check that a different folder is not selected in the folder tree, and that the extensions control is not limited to extensions you do not have |
| On a Mac, no window appears after clicking "Choose…" | The window for choosing a folder may have opened behind the browser. Click the Python icon in the Dock to bring it to the front. You can also paste the path of the folder into the box and press Enter |
| The screen is small, and the video or the list is cramped | Click the strip "Filters and sorting" to fold the filter boxes. Drag the borders to make the left and right panes narrower. The full-screen mode of the browser (F11 on Windows) and zooming out (Ctrl and −) also help (section 3) |
| A button that was on the toolbar is missing | Buttons that do not fit in the width of the window are under "More ▾". They return to the toolbar when the window is wider |
| Added videos do not appear in the list | Click "Rescan" |
| The "Auto ID" window says "torch / megadetector / speciesnet are not installed" | The parts that run the AI are missing. Run the installer again |
| The models cannot be downloaded | The first Auto ID needs an internet connection (the models come from GitHub and Kaggle). Check that your organisation's network does not block them |
| Auto ID runs on the CPU although there is a GPU | An old NVIDIA driver prevents GPU use. Update the driver to version 570 or later. If TrapNote was installed from the source code on Windows, also run the command for NVIDIA GPUs in [2.6](#26-installing-from-the-source-code-windows-macos-and-linux) |
| The whole PC becomes slow or freezes during Auto ID or retraining | (1) Set "Load on the PC" in the Auto ID window (or in "Settings") to "Light" ([4.5](#45-running-auto-id)). (2) On a laptop, connect the AC adapter and close other apps. (3) On a PC whose NVIDIA GPU has little memory (4–6 GB), the driver spills into the PC's memory when GPU memory runs out, and the whole PC becomes slow. Set "Batch" under "Advanced" in the Auto ID window to 2–4, or set "Device" to CPU. In the NVIDIA Control Panel, under "Manage 3D settings", setting "CUDA - Sysmem Fallback Policy" to "Prefer No Sysmem Fallback" makes the job stop with an error instead of spilling. (4) If it is still slow, send the line starting with "load:" from `data\app.log` (cores used, memory, GPU memory) |
| On a PC without a GPU, Auto ID or Detect only takes tens of seconds per video | (1) Update TrapNote ([2.5](#25-updating-and-uninstalling)). On CPUs that have performance and efficiency cores (Intel 12th generation and later, Core Ultra), versions before 21 November 2026 let Windows run TrapNote's computation on the efficiency cores only. (2) Set "MegaDetector" in the Auto ID window to "auto". redwood and MDv5 are meant for GPUs and take more than 20 times longer on a CPU. (3) Plug in a laptop. (4) Long videos take roughly proportionally longer |
| It takes a while from opening a video until it plays | Videos in formats the browser cannot play directly are converted for playback first. The next few videos are prepared in advance, so you do not wait when watching them in a row |
| The recording time is wrong | Videos marked `(mtime)` in the list use the file's modification time. Correct it with 🕓 ([6.4](#64-correcting-the-camera-clock)) |
| The "Advanced search" window does not open | The browser is blocking pop-ups. Allow them |
| "Retrain" says there are no videos to train on | Run Auto ID first, then verify and confirm videos ([7.2](#72-steps)) |
| The disk is full | Playback videos and other caches can be deleted under "Caches" at the bottom of "Settings" |
| The Camtrap DP export reports "required value missing" | The latitude and longitude of the stations have not been loaded. Enter them in the station CSV and load it ([9.1](#91-camtrap-dp-format)) |
| The YOLO export produces no images | No video with boxes is in the range. Run Auto ID (or Detect only) first. Videos without boxes are not exported ([9.2](#92-yolo-format-images-and-labels)) |
| "Could not restart" is shown | A job is running in another edition. Start TrapNote again after the job has finished |

If the problem persists, report it on GitHub Issues or to the person who gave you TrapNote, and attach `data\app.log` from the install folder (or `install.log` for installation problems).

---

## 17. Glossary

| Term | Meaning |
|---|---|
| Project | One video folder together with its results (the `TrapNote` folder) |
| Survey round | One survey, from setting the cameras to collecting them. Usually one project is one survey round ("Season" in the CSV) |
| Station | A place where a camera was set. Usually one folder per station |
| Judgement | The record of the species and other items for a video. It is made either by the AI or by a person |
| Verified | A judgement confirmed by a person. The CSV and retraining treat it as a correct record |
| Check | The flag for videos on which the AI was not confident enough to suggest a species |
| Detection box | A rectangle showing where the AI found an animal, a person or a vehicle |
| Fixed items | Items that exist in every project besides the species (Empty, Human, Vehicle, Area, Unknown, Poor visibility) |
| Extra fields | Fields you added yourself, such as group size or behaviour |
| Effective area | The fixed area in front of the camera that is used for density estimation (REST model). It is drawn as a polygon on the video. The fixed item "Area" marks the videos that show this area |
| Staying time | The time an animal spends inside the effective area |
| Pass | From entering the effective area to leaving it. The same animal entering again is another pass |
| Censored | Marks a pass in which the animal was still inside the effective area at the end of the video, so that the exit time is unknown |
| Number of entries | How many times an animal entered the effective area (number of passes). Recorded per video (per species when two or more species are selected) |
| Training frame | The one box per video that is used for retraining |
| Held-out stations | Stations set aside during retraining; they are not used for training and serve to measure accuracy |
| Agreement | The share of videos on which the human judgement and the AI judgement agree |
| Camtrap DP | The standard format for exchanging camera-trap data (Camera Trap Data Package) |
| YOLO format | A format for training data of object-detection models: images paired with text files (labels) that hold the box positions |
