# ClipCut ✂

Download only the part of a YouTube video you need, and search its transcript to find the good moments.

## Start it
- **Windows:** double-click `start-windows.bat`
- **Mac / Linux:** run `./start-mac-linux.sh` in a terminal

The first run takes a minute while it installs things. After that, your browser opens at http://127.0.0.1:5050.
You only need **Python 3.10+** installed (on Windows, tick "Add Python to PATH" in the installer).
ffmpeg is installed for you, so you don't need to set it up yourself.

## How to use
1. Paste a YouTube link and click **Load video**.
2. Search the transcript (for example "invest") and use ↑ ↓ to move between matches.
3. Set the clip:
   - Click a line, then **Shift+click** another line to make that range your clip
   - Or hover a line and click **Start** or **End**
   - Or drag the pink handles on the timeline
   - Or press **I** and **O** while the video plays to set start and end at the current moment
4. Pick 1080p / 720p / Best / MP3, then click **Preview clip** to check it.
5. Click **Download clip**. The file is saved in the `clips` folder and also downloaded through your browser.

Shortcuts: `Space` play/pause · `←` `→` skip 5s · `/` search · `I` set start · `O` set end

## If something breaks
- **Downloads suddenly fail:** YouTube changes things often. Just restart the start script, because it updates yt-dlp every time it runs.
- **"Sign in to confirm you're not a bot":** export your YouTube cookies with a "Get cookies.txt" browser extension and save the file as `cookies.txt` next to `app.py`.
- **No transcript:** that video has no captions. You can still scrub the video and download clips.

Use this for videos you have the right to clip, such as your own content, content you have permission to use, or fair-use commentary.

## Deploy online (Render)
The repo includes a `Dockerfile`, so it deploys as one web service:
Render → **New → Web Service** → pick this repo → Language **Docker** → Free → Deploy.
On the server, clips are kept in a temp folder for 30 minutes, then deleted.
If YouTube asks the server to "confirm you're not a bot", paste the contents of your `cookies.txt` into an environment variable named `YT_COOKIES` in Render.
