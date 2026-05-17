# Multilang Audio Analyzer

This project provides utilities for processing audio/video files. It can detect multiple languages spoken within an audio file and also synchronize links from Google Drive to a Google Sheet.

## Features

1. **Multilingual Audio Analysis (`analyze_audio.py`)**: 
   - Uses `faster-whisper` to analyze audio files and detect all languages spoken in them.
   - It works by slicing each audio into ~30s chunks and running Whisper's language detector on each independently.
   - Outputs an `audio_analysis.csv` file with the File Name, Languages (comma-separated), and Duration.

2. **Google Drive to Sheets Linker (`drive_to_sheet.py`)**:
   - Lists all audio/video files in a specified Google Drive folder.
   - Updates the folder sharing settings to "Anyone with the link can view".
   - Automatically populates a specified Google Sheet tab with the file names and their direct view links.

## Prerequisites

- Python 3.8+
- [FFmpeg](https://ffmpeg.org/download.html) (needed for faster-whisper to extract audio from video/audio formats)
- Required Python libraries listed in `requirements.txt`

## Installation

1. Clone the repository or download the project files.
2. Install the required Python packages:

   ```bash
   pip install -r requirements.txt
   ```

## Usage

### 1. Analyze Audio Files

Place your audio or video files into the `BFL Audio File/` directory (create it if it doesn't exist).

Run the script:

```bash
python analyze_audio.py
```

The script will process each file and generate an `audio_analysis.csv` with the detected languages.

### 2. Export Drive Links to Sheets

**First-Time Setup**:
1. Go to Google Cloud Console.
2. Create a project and enable **Google Drive API** and **Google Sheets API**.
3. Create OAuth 2.0 Client ID credentials (Desktop app) and download the JSON file.
4. Rename the downloaded file to `credentials.json` and place it in the same directory as the script.

**Run the Script**:
You can run it via command line arguments:

```bash
python drive_to_sheet.py --folder "<drive folder id or full URL>" --sheet "<sheet id or full URL>" --tab "<tab/sheet name in the spreadsheet>"
```

If you do not provide the arguments, the script will prompt you for them. On the first run, it will open your web browser to authenticate with Google.

## License
MIT
